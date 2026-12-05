# HUKUM DASHBOARD

A responsive Flask control panel for official Discord bot accounts.

## Features
- Owner admin login and admin account panel: create reseller/user accounts, set per-account bot limits (up to 100), enable announcement access, hold/unhold and delete accounts.
- Resellers can create user accounts within their assigned bot quota.
- Each account can add/manage its own official Discord bot tokens. Tokens are encrypted with Fernet and are never returned to the browser.
- Start/stop/delete bots; display connected servers; load voice/text channels; join/leave voice channels.
- Voice playback from YouTube watch URLs, HTTPS audio URLs or uploaded audio files, with a 1–20000 volume control (10000 = normal; capped to 2x gain) and FFmpeg filters: clear, loudspeaker, loud, blast, pungi, siren.
- Website announcement composer with message count (1-20) and delay (minimum 5 seconds).

## Install (PC)
1. Install Python 3.10+ and FFmpeg. Ensure `ffmpeg` is on PATH.
2. Extract ZIP; in terminal:
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate
   # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env`. Change `ADMIN_PASSWORD` and `FLASK_SECRET_KEY`.
4. Run `python app.py`; open `http://127.0.0.1:2000`.

Default first login: `admin` / `ChangeMe123!`. Change it in `.env` before first launch. If already launched, update the admin password in `instance/accounts.json` using a generated Werkzeug password hash or delete accounts.json to reinitialize (deleting it resets accounts; do not delete token.key when bots.json exists).

## Android / Pydroid 3
- Install Pydroid 3 and required package support, extract ZIP, install requirements, set `.env`, run `app.py`, open `http://127.0.0.1:2000`.
- Discord voice support requires compatible PyNaCl and FFmpeg binaries. On Android, FFmpeg/PyNaCl may not install or work on every device. The dashboard/login may run while voice features fail; use a PC/VPS with FFmpeg for reliable voice playback.

## Discord setup
Create an application in Discord Developer Portal, add a Bot user, invite it to your server with bot scope and permissions needed: View Channels, Connect, Speak, and Send Messages for announcements. Use bot tokens only; never paste personal/user account tokens (self-bots are unsupported).

## Important limits and security
- 100 bots is the configured maximum per account, not a promise that a phone or free host can run 100 simultaneously. Discord gateway limits, RAM, CPU, hosting quotas, and network stability apply. Start only what your server can support.
- Announcement count is capped at 20 and minimum delay is 5 seconds to discourage flooding. Only send to channels where the bot has permission and where announcements are welcome.
- Music URL playback supports direct HTTPS audio streams/files, through yt-dlp where permitted; availability depends on YouTube changes and applicable terms. Direct HTTPS streams and uploaded audio are also supported.
- Filters are FFmpeg audio effects, not guaranteed hardware loudness. Avoid excessive volume that distorts or harms listeners.
- Keep `.env`, `instance/`, and `uploads/` private. Do not expose Flask's development server directly to the public internet. For public hosting use HTTPS, production WSGI, firewalling, backups, and additional hardening.
- Never share bot tokens. If a token leaks, reset it in Discord Developer Portal.
