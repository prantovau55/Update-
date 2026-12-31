import asyncio, logging, os, re, tempfile, time
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
import uvicorn
from builder import build_apk, safe_extract_zip, BuildError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("pranto")
TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is required")
MAX_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))
COOLDOWN = int(os.getenv("USER_COOLDOWN_SECONDS", "60"))
ADMIN_ONLY = os.getenv("ADMIN_ONLY", "0") == "1"
ADMINS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
ASSET_ROOT = Path("/app/user_assets")
ASSET_ROOT.mkdir(parents=True, exist_ok=True)
last_build = {}
semaphore = asyncio.Semaphore(max(1, int(os.getenv("MAX_CONCURRENT_BUILDS", "1"))))
api = FastAPI(title="PRANTO APK BUILDER")

@api.get("/health")
async def health():
    return {"ok": True, "service": "PRANTO APK BUILDER"}

def allowed(uid):
    return not ADMIN_ONLY or uid in ADMINS

def appname(s):
    return re.sub(r"[\r\n\t]", " ", s or "").strip()[:40] or "PRANTO Web App"

def package_name(s, uid):
    s = re.sub(r"[^A-Za-z0-9_.]", "", s or "")
    if len(s.split(".")) < 2 or any(not x or not x[0].isalpha() for x in s.split(".")):
        return f"com.pranto.user{uid}"
    return s[:180]

async def start(u, c):
    await u.message.reply_text(
        "👋 PRANTO APK BUILDER-এ স্বাগতম!\n\n"
        "HTML অথবা static website ZIP পাঠান—APK তৈরি হবে।\n\n"
        "/name My App — App name\n"
        "/package com.example.app — Package ID\n"
        "/version 1.0.1 — Version name/code\n"
        "/icon — এরপর PNG app icon পাঠান\n"
        "/splash — এরপর PNG splash image পাঠান\n"
        "/buildurl https://example.com — Hosted PHP/website থেকে WebView APK\n"
        "/help — নির্দেশনা\n\n"
        "PHP source সরাসরি APK-তে চলে না; আগে PHP hosting-এ deploy করতে হবে।"
    )

async def help_cmd(u, c):
    await u.message.reply_text(
        f"HTML: .html/.htm ফাইল পাঠান।\n"
        f"ZIP: index.html-সহ static website ZIP পাঠান।\n"
        f"PHP: আগে PHP hosting-এ deploy করে /buildurl https://your-domain.com দিন।\n\n"
        f"/name My App\n/package com.example.myapp\n/version 1.2.0\n"
        f"/icon লিখে PNG icon পাঠান (512x512 recommended)\n"
        f"/splash লিখে PNG splash image পাঠান (1080x1920 recommended)\n\n"
        f"সর্বোচ্চ upload: {MAX_MB} MB."
    )

async def name_cmd(u, c):
    if not c.args:
        return await u.message.reply_text("ব্যবহার: /name My App")
    c.user_data["name"] = appname(" ".join(c.args))
    await u.message.reply_text("✅ App name: " + c.user_data["name"])

async def package_cmd(u, c):
    if not c.args:
        return await u.message.reply_text("ব্যবহার: /package com.example.myapp")
    c.user_data["package"] = package_name(c.args[0], u.effective_user.id)
    await u.message.reply_text("✅ Package: " + c.user_data["package"])

async def version_cmd(u, c):
    if not c.args or not re.fullmatch(r"[0-9A-Za-z._-]{1,20}", c.args[0]):
        return await u.message.reply_text("ব্যবহার: /version 1.0.1")
    v = c.args[0]
    nums = [int(x) for x in re.findall(r"\d+", v)]
    code = nums[0] * 10000 + (nums[1] if len(nums) > 1 else 0) * 100 + (nums[2] if len(nums) > 2 else 0) if nums else 1
    c.user_data["version_name"] = v
    c.user_data["version_code"] = max(1, min(code, 2100000000))
    await u.message.reply_text(f"✅ Version: {v} (code {c.user_data['version_code']})")

async def asset_mode_cmd(u, c, mode):
    c.user_data["asset_mode"] = mode
    await u.message.reply_text(f"এখন {mode} হিসেবে PNG ছবি Document আকারে পাঠান।")

async def icon_cmd(u, c):
    await asset_mode_cmd(u, c, "icon")

async def splash_cmd(u, c):
    await asset_mode_cmd(u, c, "splash")

async def send_build(u, c, site, url=None, status=None):
    uid = u.effective_user.id
    remain = COOLDOWN - (time.time() - last_build.get(uid, 0))
    if remain > 0:
        await status.edit_text(f"⏳ আবার Build করতে {int(remain)} সেকেন্ড অপেক্ষা করুন।")
        return
    async with semaphore:
        last_build[uid] = time.time()
        await status.edit_text("🛠️ Android SDK ও Gradle দিয়ে APK build হচ্ছে…")
        try:
            user_assets = ASSET_ROOT / str(uid)
            icon = user_assets / "icon.png"
            splash = user_assets / "splash.png"
            apk = await asyncio.to_thread(
                build_apk, site, appname(c.user_data.get("name")),
                package_name(c.user_data.get("package", ""), uid), url,
                str(icon) if icon.exists() else None,
                str(splash) if splash.exists() else None,
                c.user_data.get("version_name", "1.0"),
                c.user_data.get("version_code", 1)
            )
            with open(apk, "rb") as f:
                await u.effective_chat.send_document(
                    document=f, filename="PRANTO_APP.apk",
                    caption="✅ APK তৈরি হয়েছে! — PRANTO APK BUILDER"
                )
            await status.edit_text("✅ Build সম্পন্ন। APK পাঠানো হয়েছে।")
        except BuildError as e:
            await status.edit_text("❌ Build ব্যর্থ:\n" + str(e)[:3000])
        except Exception:
            log.exception("build failed")
            await status.edit_text("❌ Build ব্যর্থ হয়েছে। Server log দেখুন।")

async def buildurl(u, c):
    if not allowed(u.effective_user.id):
        return await u.message.reply_text("এই Bot ব্যবহারের অনুমতি নেই।")
    if not c.args:
        return await u.message.reply_text("ব্যবহার: /buildurl https://your-domain.com")
    url = c.args[0]
    p = urlparse(url)
    if p.scheme != "https" or not p.netloc or p.username or p.password:
        return await u.message.reply_text("একটি বৈধ HTTPS URL দিন।")
    st = await u.message.reply_text("🌐 Website URL গ্রহণ করা হয়েছে…")
    with tempfile.TemporaryDirectory() as td:
        await send_build(u, c, Path(td), url, st)

async def document(u, c):
    if not allowed(u.effective_user.id):
        return await u.message.reply_text("এই Bot ব্যবহারের অনুমতি নেই।")
    d = u.message.document
    filename = (d.file_name or "file").lower()
    mode = c.user_data.get("asset_mode")
    if mode in ("icon", "splash"):
        if not filename.endswith(".png"):
            return await u.message.reply_text("PNG ফাইল Document হিসেবে পাঠান।")
        if d.file_size and d.file_size > 5 * 1024 * 1024:
            return await u.message.reply_text("PNG ফাইল 5 MB-এর কম হতে হবে।")
        user_dir = ASSET_ROOT / str(u.effective_user.id)
        user_dir.mkdir(parents=True, exist_ok=True)
        target = user_dir / f"{mode}.png"
        tf = await c.bot.get_file(d.file_id)
        await tf.download_to_drive(str(target))
        c.user_data.pop("asset_mode", None)
        await u.message.reply_text(f"✅ {mode.title()} PNG সংরক্ষণ হয়েছে। পরবর্তী Build-এ যোগ হবে।")
        return
    if not filename.endswith((".html", ".htm", ".zip", ".php")):
        return await u.message.reply_text("HTML, ZIP, PHP অথবা /icon,/splash দিয়ে PNG পাঠান।")
    if d.file_size and d.file_size > MAX_MB * 1024 * 1024:
        return await u.message.reply_text(f"ফাইল {MAX_MB} MB-এর বেশি।")
    if filename.endswith(".php"):
        return await u.message.reply_text("PHP source সরাসরি APK-তে চলে না। PHP hosting-এ deploy করে /buildurl https://your-domain.com ব্যবহার করুন।")
    st = await u.message.reply_text("📥 ফাইল পাওয়া গেছে। Build প্রস্তুত করছি…")
    try:
        with tempfile.TemporaryDirectory(prefix="pranto_") as td:
            path = Path(td) / Path(d.file_name or "upload").name
            tf = await c.bot.get_file(d.file_id)
            await tf.download_to_drive(str(path))
            if path.stat().st_size > MAX_MB * 1024 * 1024:
                raise BuildError("Upload size limit ছাড়িয়েছে।")
            site = Path(td) / "site"
            site.mkdir()
            if filename.endswith(".zip"):
                safe_extract_zip(path, site)
            else:
                (site / "index.html").write_bytes(path.read_bytes())
            await send_build(u, c, site, status=st)
    except BuildError as e:
        await st.edit_text("❌ " + str(e))
    except Exception:
        log.exception("upload failed")
        await st.edit_text("❌ ফাইল প্রসেস করা যায়নি।")

async def main():
    bot = Application.builder().token(TOKEN).build()
    bot.add_handler(CommandHandler("start", start))
    bot.add_handler(CommandHandler("help", help_cmd))
    bot.add_handler(CommandHandler("name", name_cmd))
    bot.add_handler(CommandHandler("package", package_cmd))
    bot.add_handler(CommandHandler("version", version_cmd))
    bot.add_handler(CommandHandler("icon", icon_cmd))
    bot.add_handler(CommandHandler("splash", splash_cmd))
    bot.add_handler(CommandHandler("buildurl", buildurl))
    bot.add_handler(MessageHandler(filters.Document.ALL, document))
    await bot.initialize()
    await bot.start()
    await bot.updater.start_polling(drop_pending_updates=True)
    config = uvicorn.Config(api, host="0.0.0.0", port=int(os.getenv("PORT", "8080")), log_level="info")
    server = uvicorn.Server(config)
    try:
        await server.serve()
    finally:
        await bot.updater.stop()
        await bot.stop()
        await bot.shutdown()

if __name__ == "__main__":
    asyncio.run(main())
