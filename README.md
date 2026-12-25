# Pathwise AI Career

A Flask web application that helps students plan their career path with personalised roadmaps, resources, colleges, scholarships, and a Pro Studio mentor chat.

## Project Structure

```
.
├── app.py                 # Flask application & routes
├── wsgi.py                # WSGI entrypoint (PythonAnywhere, etc.)
├── build_data.py          # Script used to build career dataset
├── requirements.txt       # Python dependencies (Flask, gunicorn)
├── Procfile               # Start command for Railway / Heroku-style hosts
├── render.yaml            # Render blueprint configuration
├── .env.example           # Example environment variables
├── .gitignore             # Excludes local DB, secret key, .env, __pycache__
├── DEPLOY.md              # Live deployment guide (PythonAnywhere, Render, Railway)
├── data/
│   └── career_data.json   # Career dataset (users.db & .secret_key are auto-created)
├── engine/
│   ├── career_engine.py   # Career assessment & roadmap generator
│   └── mentor.py          # Pro Studio mentor chat logic
├── static/
│   ├── css/style.css
│   └── js/                # main.js, pro.js, spline.js
└── templates/             # Jinja2 HTML templates
```

## Local Setup

1. Create and activate a virtual environment:

   **Windows (PowerShell):**
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

   **macOS / Linux:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. *(Optional)* Copy `.env.example` to `.env` and fill in `SECRET_KEY`, Google OAuth credentials, or SMTP settings. Leaving Google OAuth blank locally enables the built-in demo account picker.

4. Run the app:
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:5000` (health check: `http://127.0.0.1:5000/health`).

## Key Routes

- `/` — Login / Sign In
- `/signup` — Create an account
- `/auth/google` — Google Sign-In (demo mode locally if OAuth vars are unset)
- `/forgot-password`, `/reset-password/<token>` — Password reset flow
- `/about` — Platform overview
- `/assessment` — Career assessment form
- `/result/<id>` — Generated career roadmap report
- `/upgrade`, `/pro`, `/pro/chat` — Pro Studio & mentor chat
- `/health` — JSON health check endpoint

## Deployment

See [DEPLOY.md](DEPLOY.md) for deployment instructions on **PythonAnywhere**, **Render**, and **Railway**.

> **Note:** In this flattened repository layout, the Flask app files live directly at the repository root (`.`), so set **Root Directory** to `.` (or leave it blank) on Render/Railway.
