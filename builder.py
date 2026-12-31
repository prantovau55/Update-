import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from xml.sax.saxutils import escape

class BuildError(Exception):
    pass

BLOCKED_SUFFIXES = {".php", ".phtml", ".phar", ".sh", ".bat", ".cmd", ".exe", ".dll", ".so", ".apk", ".aab", ".jar", ".class", ".gradle", ".properties", ".py", ".rb", ".pl", ".cgi"}
MAX_FILES = 500
MAX_UNPACKED = 50 * 1024 * 1024

def safe_extract_zip(zip_path: Path, destination: Path):
    total = count = 0
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for info in zf.infolist():
                raw = info.filename.replace("\\\\", "/")
                p = PurePosixPath(raw)
                if p.is_absolute() or ".." in p.parts or not p.parts:
                    raise BuildError("ZIP-এ অনিরাপদ path পাওয়া গেছে।")
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise BuildError("ZIP symlink গ্রহণ করা হয় না।")
                if info.is_dir():
                    continue
                count += 1
                total += info.file_size
                if count > MAX_FILES or total > MAX_UNPACKED:
                    raise BuildError("ZIP-এর ফাইল সংখ্যা বা unpacked size সীমা ছাড়িয়েছে।")
                suffix = Path(p.name).suffix.lower()
                if suffix in BLOCKED_SUFFIXES:
                    raise BuildError(f"ZIP-এ নিষিদ্ধ ফাইল আছে: {suffix}")
                target = destination.joinpath(*p.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    except zipfile.BadZipFile:
        raise BuildError("ZIP ফাইলটি সঠিক নয়।")
    indexes = list(destination.rglob("index.html"))
    if not indexes:
        raise BuildError("ZIP-এর মধ্যে index.html পাওয়া যায়নি।")
    indexes.sort(key=lambda p: len(p.relative_to(destination).parts))
    chosen = indexes[0].parent
    if chosen != destination:
        temp = destination.parent / "site_root"
        if temp.exists():
            shutil.rmtree(temp)
        shutil.move(str(chosen), str(temp))
        shutil.rmtree(destination)
        temp.rename(destination)

def run(cmd, cwd, timeout=900):
    env = os.environ.copy()
    env["ANDROID_HOME"] = env.get("ANDROID_SDK_ROOT", "/opt/android-sdk")
    env["ANDROID_SDK_ROOT"] = env["ANDROID_HOME"]
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise BuildError("Build timeout হয়েছে।")
    if p.returncode != 0:
        tail = "\\n".join(p.stdout.splitlines()[-18:])
        raise BuildError("Gradle error:\\n" + tail[-2500:])

def build_apk(site_dir: Path, app_name: str, package: str, source_url: str | None,
              icon_path=None, splash_path=None, version_name="1.0", version_code=1):
    site_dir = Path(site_dir)
    with tempfile.TemporaryDirectory(prefix="pranto_android_") as td:
        project = Path(td)
        app = project / "app"
        java_dir = app / "src/main/java" / Path(*package.split("."))
        assets = app / "src/main/assets/site"
        java_dir.mkdir(parents=True)
        assets.mkdir(parents=True)
        if source_url:
            start_page = source_url
        else:
            if not (site_dir / "index.html").exists():
                raise BuildError("index.html পাওয়া যায়নি।")
            shutil.copytree(site_dir, assets, dirs_exist_ok=True)
            start_page = "file:///android_asset/site/index.html"

        (project / "settings.gradle").write_text(
            "pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }\\n"
            "dependencyResolutionManagement { repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS); repositories { google(); mavenCentral() } }\\n"
            "rootProject.name = 'PrantoWebApp'\\ninclude ':app'\\n", encoding="utf-8")
        (project / "build.gradle").write_text(
            "plugins { id 'com.android.application' version '8.7.3' apply false }\\n", encoding="utf-8")
        (app / "build.gradle").write_text(f"""
plugins {{ id 'com.android.application' }}
android {{
    namespace '{package}'
    compileSdk 35
    defaultConfig {{
        applicationId '{package}'
        minSdk 23
        targetSdk 28
        versionCode {int(version_code)}
        versionName '{version_name}'
    }}
}}
""", encoding="utf-8")
        (project / "gradle.properties").write_text(
            "org.gradle.jvmargs=-Xmx1536m -Dfile.encoding=UTF-8\\norg.gradle.parallel=false\\nandroid.useAndroidX=true\\n", encoding="utf-8")

        icon_attr = ""
        if icon_path and Path(icon_path).is_file():
            icon_dir = app / "src/main/res/mipmap-hdpi"
            icon_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(icon_path, icon_dir / "ic_launcher.png")
            icon_attr = ' android:icon="@mipmap/ic_launcher"'

        splash_java = ""
        if splash_path and Path(splash_path).is_file():
            splash_dir = app / "src/main/res/drawable-nodpi"
            splash_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(splash_path, splash_dir / "pranto_splash.png")
            splash_java = 'splash = new ImageView(this);\\n        splash.setImageResource(R.drawable.pranto_splash);\\n        splash.setScaleType(ImageView.ScaleType.CENTER_CROP);\\n        frame.addView(splash, new FrameLayout.LayoutParams(-1, -1));'

        manifest = f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.INTERNET" />
    <application android:theme="@android:style/Theme.Material.Light.NoActionBar"
        android:label="{escape(app_name)}"{icon_attr} android:usesCleartextTraffic="false"
        android:allowBackup="false" android:supportsRtl="true">
        <activity android:name=".MainActivity" android:exported="true"
            android:configChanges="orientation|screenSize|keyboardHidden">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>'''
        (app / "src/main/AndroidManifest.xml").write_text(manifest, encoding="utf-8")

        java = f'''package {package};
import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.widget.FrameLayout;
import android.widget.ImageView;
public class MainActivity extends Activity {{
    private WebView web;
    private ImageView splash;
    private FrameLayout frame;
    @Override public void onCreate(Bundle savedInstanceState) {{
        super.onCreate(savedInstanceState);
        frame = new FrameLayout(this);
        web = new WebView(this);
        frame.addView(web, new FrameLayout.LayoutParams(-1, -1));
        setContentView(frame);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        web.setWebViewClient(new WebViewClient() {{
            @Override public void onPageFinished(WebView view, String url) {{
                super.onPageFinished(view, url);
                if (splash != null) {{
                    frame.removeView(splash);
                    splash = null;
                }}
            }}
        }});
        web.setWebChromeClient(new WebChromeClient());
        {splash_java}
        web.loadUrl("{start_page}");
    }}
    @Override public void onBackPressed() {{
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }}
}}
'''
        (java_dir / "MainActivity.java").write_text(java, encoding="utf-8")
        run(["gradle", "--no-daemon", "assembleDebug"], project)
        apk = project / "app/build/outputs/apk/debug/app-debug.apk"
        if not apk.exists():
            raise BuildError("APK output তৈরি হয়নি।")
        out_dir = Path("/app/output")
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", app_name)[:35] or "app"
        out = out_dir / f"{safe_name}_{os.getpid()}.apk"
        shutil.copy2(apk, out)
        return str(out)
