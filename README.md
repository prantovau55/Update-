# PRANTO APK BUILDER — Railway Edition

Public Telegram bot for building Android WebView APKs from static HTML or a static website ZIP.

## Features
- HTML / static ZIP to APK
- Hosted HTTPS website (including a PHP website already deployed on PHP hosting) to WebView APK
- Custom app name and package ID
- Custom PNG launcher icon via `/icon`
- Custom PNG splash image via `/splash`
- Version name and Android versionCode via `/version`
- ZIP path-traversal and symlink checks; blocks server-side and executable file types

## Deploy on Railway
1. Create a bot with Telegram `@BotFather` and copy its token.
2. Push this project to a GitHub repository.
3. Railway → New Project → Deploy from GitHub.
4. Add Railway variable `BOT_TOKEN` with your bot token.
5. Optional variables: `MAX_UPLOAD_MB=15`, `USER_COOLDOWN_SECONDS=60`, `MAX_CONCURRENT_BUILDS=1`, `ADMIN_ONLY=0`.
6. Deploy. Railway uses the included Dockerfile. `/health` is the health endpoint.

## Bot usage
- `/start`, `/help`
- `/name My App`
- `/package com.example.myapp`
- `/version 1.2.0`
- `/icon` then send a PNG file as a Telegram Document (recommended 512×512)
- `/splash` then send a PNG file as a Telegram Document (recommended 1080×1920)
- Send `.html` or `.zip` (ZIP must contain `index.html`)
- `/buildurl https://your-domain.com`

## PHP note
PHP is server-side code and cannot run inside a standalone APK. Deploy the PHP project to a PHP-capable HTTPS host first, then use `/buildurl` to make a WebView APK that opens that website.

## Security and production notes
- Public use needs stronger abuse protection, quotas, malware scanning, monitoring, and a persistent build queue before high traffic.
- Uploaded HTML/JavaScript is untrusted. This starter app does not execute uploaded server-side scripts.
- APK output is a debug-signed APK for testing. For Play Store or production distribution, configure secure release signing and a release build.
- Uploaded PNG icon/splash assets are kept under `/app/user_assets`; Railway ephemeral storage may be cleared on redeploy/restart.
- Never commit BOT_TOKEN or signing keys to GitHub.
