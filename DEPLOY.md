# Deploying Pathwise AI Career Live

This app is ready to deploy on **Render**, **Railway**, or **PythonAnywhere**.
Your Flask app root folder is:

```
Pathwise-AI--master/ai-career-master
```

> Use that folder as the **Root Directory** (or working directory) on your hosting platform.

---

## Option 1: Deploy on PythonAnywhere (Free + Persistent SQLite)

1. Push your project to GitHub (or upload `ai-career-master` via Files).
2. Open a Bash console on PythonAnywhere and run:
   ```bash
   cd ~/Pathwise-AI--master/Pathwise-AI--master/ai-career-master
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Go to the **Web** tab → **Add a new web app** → **Manual configuration** → **Python 3.12**.
4. Set:
   - **Source code:** `/home/<your-username>/Pathwise-AI--master/Pathwise-AI--master/ai-career-master`
   - **Virtualenv:** `/home/<your-username>/Pathwise-AI--master/Pathwise-AI--master/ai-career-master/.venv`
5. Edit the **WSGI configuration file** to import `wsgi.py` (or directly):
   ```python
   import os, sys
   path = '/home/<your-username>/Pathwise-AI--master/Pathwise-AI--master/ai-career-master'
   if path not in sys.path:
       sys.path.insert(0, path)

   os.environ['APP_ENV'] = 'production'
   os.environ['SECRET_KEY'] = 'replace-with-a-long-random-hex-string'
   # Add GOOGLE_* and SMTP_* env vars here (or inside a .env file in `path`)

   from wsgi import application
   ```
6. Click **Reload**. Visit `https://<your-username>.pythonanywhere.com/health` → should return `{"status":"ok"}`.

---

## Option 2: Deploy on Render

1. Push your repo to GitHub.
2. In Render, click **New +** → **Web Service** and select your repo.
3. Configure:
   - **Root Directory:** `Pathwise-AI--master/ai-career-master`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 120`
   - **Health Check Path:** `/health`
4. Add Environment Variables:
   - `APP_ENV` = `production`
   - `SECRET_KEY` = click **Generate**
   - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` (see Google OAuth below)
   - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` (optional, for Forgot Password emails)
5. **SQLite persistence note:** Render's free tier resets local disk on redeploy. To keep user accounts/reports permanently, attach a **Persistent Disk** mounted at `/var/data` (paid plan) and set `DATA_DIR=/var/data`.

---

## Option 3: Deploy on Railway

1. Push your repo to GitHub.
2. Create a new project in Railway → **Deploy from GitHub repo**.
3. Set **Root Directory** to `Pathwise-AI--master/ai-career-master` (Railway auto-detects `Procfile` and `requirements.txt`).
4. Add the same environment variables (`APP_ENV=production`, `SECRET_KEY`, `GOOGLE_*`, `SMTP_*`).
5. Attach a Volume mounted at `/var/data` and set `DATA_DIR=/var/data` so `users.db` persists across redeploys.

---

## Enabling Live Google Sign-In

1. Go to [Google Cloud Console](https://console.cloud.google.com/) → **APIs & Services** → **Credentials**.
2. Configure the **OAuth consent screen** (External → add your app name and email).
3. Click **Create Credentials** → **OAuth client ID** → **Web application**.
4. Add **Authorized redirect URIs**:
   - Local: `http://localhost:5000/auth/google/callback`
   - Live: `https://YOUR-DOMAIN/auth/google/callback`
5. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI` in your host's environment variables (or local `.env`).
6. Once set, the app automatically switches from Demo Mode to live Google OAuth 2.0.

> **Security defaults in production (`APP_ENV=production`):**
> - Demo Google Sign-In is automatically **disabled** (prevents unauthorized account creation/takeover).
> - On-page password reset links are automatically **disabled** (requires `SMTP_*` env vars to email links).
> - Secure HTTPS cookies, `ProxyFix`, and security headers (`nosniff`, `SAMEORIGIN`, `Referrer-Policy`) are automatically enabled.
> - Debug mode is forced **off**.
