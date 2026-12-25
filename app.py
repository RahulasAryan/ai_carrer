import os
import re
import hmac
import time
import ssl
import smtplib
import sqlite3
import hashlib
import json
import secrets
import urllib.parse
import urllib.request
import urllib.error
from email.message import EmailMessage
from datetime import timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, abort
from werkzeug.middleware.proxy_fix import ProxyFix

from engine.career_engine import generate_report, FIELD_SKILLS, EDU_LEVELS, FIELD_DEGREES, FIELD_LABELS
from engine.mentor import mentor_reply

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _load_env_file(path):
    """Load simple KEY=VALUE pairs from a local .env file without extra packages."""
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


_load_env_file(ENV_PATH)

def _env_bool(name, default=False):
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


DATA_DIR = os.environ.get("DATA_DIR", "").strip() or os.path.join(BASE_DIR, "data")
DB_PATH = os.environ.get("DB_PATH", "").strip() or os.path.join(DATA_DIR, "users.db")
SECRET_KEY_PATH = os.path.join(DATA_DIR, ".secret_key")

APP_ENV = (os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "").strip().lower()
IS_PROD = (
    APP_ENV == "production"
    or bool(os.environ.get("RENDER"))
    or bool(os.environ.get("RAILWAY_ENVIRONMENT"))
    or bool(os.environ.get("PYTHONANYWHERE_DOMAIN"))
)


def _get_secret_key():
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.isfile(SECRET_KEY_PATH):
        try:
            with open(SECRET_KEY_PATH, "r", encoding="utf-8") as f:
                stored = f.read().strip()
                if stored:
                    return stored
        except OSError:
            pass
    key = secrets.token_hex(32)
    try:
        with open(SECRET_KEY_PATH, "w", encoding="utf-8") as f:
            f.write(key)
    except OSError:
        pass
    return key


app = Flask(__name__)
app.secret_key = _get_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = _env_bool("SESSION_COOKIE_SECURE", default=IS_PROD)
app.config["PREFERRED_URL_SCHEME"] = "https" if IS_PROD else "http"
app.permanent_session_lifetime = timedelta(days=30)

# Trust reverse-proxy headers (X-Forwarded-Proto, X-Forwarded-Host) on live hosts
if IS_PROD or _env_bool("TRUST_PROXY", default=False):
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)


@app.after_request
def _add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def google_oauth_configured():
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    return bool(client_id and client_secret)


def google_demo_enabled():
    if google_oauth_configured():
        return False
    if not IS_PROD:
        return True
    return _env_bool("ALLOW_DEMO_GOOGLE_LOGIN", default=False)


def smtp_configured():
    return bool(os.environ.get("SMTP_HOST", "").strip() and os.environ.get("SMTP_FROM", "").strip())


def send_reset_email(to_email, reset_link):
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "587").strip() or "587")
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    sender = os.environ.get("SMTP_FROM", "").strip()

    msg = EmailMessage()
    msg["Subject"] = "Reset your AI Career password"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        f"Hello,\n\n"
        f"We received a request to reset your AI Career password.\n"
        f"Open this link within 1 hour to set a new password:\n\n"
        f"{reset_link}\n\n"
        f"If you didn't request this, you can safely ignore this email.\n"
    )

    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=15) as server:
            if user and password:
                server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls(context=context)
            if user and password:
                server.login(user, password)
            server.send_message(msg)


def get_google_redirect_uri():
    custom = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
    if custom:
        return custom
    return url_for("google_callback", _external=True)


def get_db():
    db_dir = os.path.dirname(os.path.abspath(DB_PATH))
    os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL DEFAULT '',
            is_pro INTEGER NOT NULL DEFAULT 0,
            auth_provider TEXT NOT NULL DEFAULT 'local',
            google_sub TEXT,
            avatar_url TEXT
        )"""
    )
    cols = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
    if "is_pro" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN is_pro INTEGER NOT NULL DEFAULT 0")
    if "auth_provider" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN auth_provider TEXT NOT NULL DEFAULT 'local'")
    if "google_sub" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
    if "avatar_url" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN avatar_url TEXT")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            report_json TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS password_resets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token TEXT UNIQUE NOT NULL,
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        )"""
    )
    conn.commit()
    conn.close()


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return f"{salt}${digest}"


def verify_password(password, stored):
    if not stored or "$" not in stored:
        return False
    parts = stored.split("$", 1)
    if len(parts) != 2:
        return False
    salt, digest = parts
    candidate = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return hmac.compare_digest(candidate, digest)


def is_valid_email(email):
    return bool(email and EMAIL_RE.match(email))


def _set_user_session(user, remember=False):
    session.clear()
    session.permanent = bool(remember)
    session["user_id"] = user["id"]
    session["name"] = user["name"]
    session["email"] = user["email"]
    session["is_pro"] = bool(user["is_pro"])
    session["auth_provider"] = user["auth_provider"] or "local"
    session["avatar_url"] = user["avatar_url"] or ""


def _login_or_create_google_user(email, name, google_sub=None, avatar_url=None, remember=True):
    email = (email or "").strip().lower()
    name = (name or "").strip() or email.split("@")[0].replace(".", " ").title()
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if user:
        new_sub = user["google_sub"] or google_sub
        new_avatar = avatar_url or user["avatar_url"]
        if not user["google_sub"] or (avatar_url and avatar_url != user["avatar_url"]):
            conn.execute(
                "UPDATE users SET google_sub = ?, avatar_url = ? WHERE id = ?",
                (new_sub, new_avatar, user["id"]),
            )
            conn.commit()
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        is_new = False
    else:
        conn.execute(
            """INSERT INTO users (name, email, password_hash, auth_provider, google_sub, avatar_url)
               VALUES (?, ?, '', 'google', ?, ?)""",
            (name, email, google_sub, avatar_url),
        )
        conn.commit()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        is_new = True
    conn.close()
    _set_user_session(user, remember=remember)
    return user, is_new


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "error")
            return redirect(url_for("index"))
        return view(*args, **kwargs)
    return wrapped


def pro_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "error")
            return redirect(url_for("index"))
        if not session.get("is_pro"):
            flash("The PRO Studio is for PRO members only. Unlock it below.", "error")
            return redirect(url_for("about"))
        return view(*args, **kwargs)
    return wrapped


init_db()


@app.route("/health")
def health():
    return jsonify(status="ok"), 200


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "GET" and "user_id" in session:
        return redirect(url_for("about"))

    login_email = ""
    if request.method == "POST":
        login_email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        remember = bool(request.form.get("remember"))

        if not login_email or not password:
            flash("Please enter both your email and password.", "error")
        else:
            conn = get_db()
            user = conn.execute("SELECT * FROM users WHERE email = ?", (login_email,)).fetchone()
            conn.close()

            if user and not user["password_hash"] and user["auth_provider"] == "google":
                flash("This account uses Google Sign-In. Please click 'Continue with Google' or use Forgot password to set one.", "error")
            elif user and verify_password(password, user["password_hash"]):
                _set_user_session(user, remember=remember)
                flash(f"Welcome back, {user['name']}!", "success")
                return redirect(url_for("about"))
            else:
                flash("Invalid email or password.", "error")
    return render_template(
        "login.html",
        auth_page=True,
        login_email=login_email,
        google_oauth_enabled=google_oauth_configured(),
        google_demo_enabled=google_demo_enabled(),
    )


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "GET" and "user_id" in session:
        return redirect(url_for("about"))

    signup_name = ""
    signup_email = ""
    if request.method == "POST":
        signup_name = request.form.get("name", "").strip()
        signup_email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")

        if not signup_name or not signup_email or not password:
            flash("All fields are required.", "error")
        elif not is_valid_email(signup_email):
            flash("Please enter a valid email address.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
        elif password != confirm:
            flash("Passwords do not match.", "error")
        else:
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (name, email, password_hash, auth_provider) VALUES (?, ?, ?, 'local')",
                    (signup_name, signup_email, hash_password(password)),
                )
                conn.commit()
                user = conn.execute("SELECT * FROM users WHERE email = ?", (signup_email,)).fetchone()
                conn.close()
                _set_user_session(user, remember=False)
                flash(f"Account created. Welcome, {user['name']}!", "success")
                return redirect(url_for("about"))
            except sqlite3.IntegrityError:
                existing = conn.execute("SELECT auth_provider FROM users WHERE email = ?", (signup_email,)).fetchone()
                conn.close()
                if existing and existing["auth_provider"] == "google":
                    flash("This email is already registered with Google. Please click 'Continue with Google'.", "error")
                else:
                    flash("An account with this email already exists. Please sign in instead.", "error")
    return render_template(
        "login.html",
        signup_active=True,
        auth_page=True,
        signup_name=signup_name,
        signup_email=signup_email,
        google_oauth_enabled=google_oauth_configured(),
        google_demo_enabled=google_demo_enabled(),
    )


@app.route("/auth/google")
def google_login():
    if "user_id" in session:
        return redirect(url_for("about"))

    if google_oauth_configured():
        state = secrets.token_urlsafe(24)
        session["google_oauth_state"] = state
        params = {
            "client_id": os.environ["GOOGLE_CLIENT_ID"].strip(),
            "redirect_uri": get_google_redirect_uri(),
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "online",
            "prompt": "select_account",
            "state": state,
        }
        return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params))

    if not google_demo_enabled():
        flash("Google Sign-In is not configured on this server yet. Please sign in with email and password.", "error")
        return redirect(url_for("index"))

    # Demo / local Google Account Picker fallback when OAuth keys are not configured
    conn = get_db()
    google_users = conn.execute(
        "SELECT name, email FROM users WHERE auth_provider = 'google' ORDER BY id DESC LIMIT 6"
    ).fetchall()
    conn.close()
    return render_template(
        "google_auth.html",
        auth_page=True,
        google_users=google_users,
        callback_url=get_google_redirect_uri(),
    )


@app.route("/auth/google/demo", methods=["POST"])
def google_demo_login():
    if not google_demo_enabled():
        abort(404)

    email = request.form.get("email", "").strip().lower()
    name = request.form.get("name", "").strip()
    if not is_valid_email(email):
        flash("Please enter a valid Google email address.", "error")
        return redirect(url_for("google_login"))

    if not name:
        name = email.split("@")[0].replace(".", " ").replace("_", " ").title()

    user, is_new = _login_or_create_google_user(email, name, google_sub=f"demo:{email}", remember=True)
    if is_new:
        flash(f"Signed up with Google as {user['name']}. Welcome!", "success")
    else:
        flash(f"Signed in with Google as {user['name']}!", "success")
    return redirect(url_for("about"))


@app.route("/auth/google/callback")
def google_callback():
    if not google_oauth_configured():
        flash("Google OAuth is not configured on this server.", "error")
        return redirect(url_for("google_login" if google_demo_enabled() else "index"))

    error = request.args.get("error")
    if error:
        flash("Google sign-in was cancelled or denied.", "error")
        return redirect(url_for("index"))

    state = request.args.get("state", "")
    expected_state = session.pop("google_oauth_state", None)
    if not expected_state or not hmac.compare_digest(state, expected_state):
        flash("Invalid Google sign-in state. Please try again.", "error")
        return redirect(url_for("index"))

    code = request.args.get("code", "")
    if not code:
        flash("Missing authorization code from Google.", "error")
        return redirect(url_for("index"))

    token_data = urllib.parse.urlencode({
        "code": code,
        "client_id": os.environ["GOOGLE_CLIENT_ID"].strip(),
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"].strip(),
        "redirect_uri": get_google_redirect_uri(),
        "grant_type": "authorization_code",
    }).encode("utf-8")

    try:
        token_req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=token_data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(token_req, timeout=15) as resp:
            tokens = json.loads(resp.read().decode("utf-8"))
        access_token = tokens.get("access_token")
        if not access_token:
            raise ValueError("No access token returned by Google.")

        info_req = urllib.request.Request(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        with urllib.request.urlopen(info_req, timeout=15) as resp:
            profile = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, json.JSONDecodeError):
        flash("Could not complete Google sign-in. Please verify your OAuth credentials and try again.", "error")
        return redirect(url_for("index"))

    email = (profile.get("email") or "").strip().lower()
    if not email:
        flash("Google did not return an email address for your account.", "error")
        return redirect(url_for("index"))
    if profile.get("email_verified") is False:
        flash("Your Google email address is not verified.", "error")
        return redirect(url_for("index"))

    user, is_new = _login_or_create_google_user(
        email=email,
        name=profile.get("name") or profile.get("given_name") or "",
        google_sub=profile.get("sub"),
        avatar_url=profile.get("picture"),
        remember=True,
    )
    if is_new:
        flash(f"Account created with Google. Welcome, {user['name']}!", "success")
    else:
        flash(f"Welcome back, {user['name']}!", "success")
    return redirect(url_for("about"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    reset_link = None
    submitted_email = ""
    if request.method == "POST":
        submitted_email = request.form.get("email", "").strip().lower()
        if not is_valid_email(submitted_email):
            flash("Please enter a valid email address.", "error")
        else:
            has_smtp = smtp_configured()
            if IS_PROD and not has_smtp:
                app.logger.warning("Password reset requested in production without SMTP configured.")
                flash("Password reset emails are not configured on this server yet. Please contact the site administrator.", "error")
            else:
                conn = get_db()
                user = conn.execute("SELECT id, email FROM users WHERE email = ?", (submitted_email,)).fetchone()
                if user:
                    token = secrets.token_urlsafe(32)
                    expires_at = int(time.time()) + 3600
                    conn.execute("UPDATE password_resets SET used = 1 WHERE user_id = ? AND used = 0", (user["id"],))
                    conn.execute(
                        "INSERT INTO password_resets (user_id, token, expires_at, used) VALUES (?, ?, ?, 0)",
                        (user["id"], token, expires_at),
                    )
                    conn.commit()
                    link = url_for("reset_password", token=token, _external=True)
                    if has_smtp:
                        try:
                            send_reset_email(user["email"], link)
                        except Exception as exc:
                            app.logger.error("Failed to send password reset email: %s", exc)
                            flash("Could not send the reset email right now. Please try again later.", "error")
                            conn.close()
                            return render_template(
                                "forgot_password.html",
                                auth_page=True,
                                reset_link=None,
                                submitted_email=submitted_email,
                                is_prod=IS_PROD,
                            )
                        flash("If an account exists for that email, a password reset link has been sent.", "success")
                    else:
                        reset_link = link
                        flash("Password reset link generated below (local dev mode, valid for 1 hour).", "success")
                elif has_smtp:
                    flash("If an account exists for that email, a password reset link has been sent.", "success")
                else:
                    flash("No account found with that email address.", "error")
                conn.close()
    return render_template(
        "forgot_password.html",
        auth_page=True,
        reset_link=reset_link,
        submitted_email=submitted_email,
        is_prod=IS_PROD,
    )


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM password_resets WHERE token = ? AND used = 0",
        (token,),
    ).fetchone()
    if not row or row["expires_at"] < int(time.time()):
        conn.close()
        flash("This password reset link is invalid or has expired.", "error")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
        elif password != confirm:
            flash("Passwords do not match.", "error")
        else:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(password), row["user_id"]),
            )
            conn.execute("UPDATE password_resets SET used = 1 WHERE id = ?", (row["id"],))
            conn.commit()
            conn.close()
            flash("Your password has been updated. Please sign in.", "success")
            return redirect(url_for("index"))
    conn.close()
    return render_template("reset_password.html", auth_page=True, token=token)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/about")
@login_required
def about():
    return render_template("about.html", name=session.get("name"))


@app.route("/assessment", methods=["GET", "POST"])
@login_required
def assessment():
    if request.method == "POST":
        profile = {
            "age": request.form.get("age"),
            "edu_level": request.form.get("edu_level"),
            "field": request.form.get("field"),
            "interests": request.form.get("interests"),
            "goal": request.form.get("goal"),
            "annual_budget": request.form.get("annual_budget"),
            "hours_per_day": request.form.get("hours_per_day"),
            "skills": request.form.getlist("skills"),
        }
        report = generate_report(profile)
        if report.get("field") == "unclear":
            flash("We could not detect a clear career goal from your answers. Please enter a specific goal (e.g. Doctor, Lawyer, Pilot, IAS Officer, CA, Teacher, Fashion Designer, Psychologist) or pick a field manually.", "error")
            if request.headers.get("X-Requested-With") == "fetch":
                return jsonify(redirect=url_for("assessment"))
            return redirect(url_for("assessment"))
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO reports (user_id, report_json) VALUES (?, ?)",
            (session["user_id"], json.dumps(report)),
        )
        report_id = cur.lastrowid
        conn.commit()
        conn.close()
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(redirect=url_for("result", report_id=report_id))
        return redirect(url_for("result", report_id=report_id))
    return render_template(
        "assessment.html",
        name=session.get("name"),
        skill_options=FIELD_SKILLS,
        unique_skills=sorted({s for skills in FIELD_SKILLS.values() for s in skills}),
        edu_levels=EDU_LEVELS,
        field_degrees=FIELD_DEGREES,
        field_labels=FIELD_LABELS,
    )


@app.route("/result/<int:report_id>")
@login_required
def result(report_id):
    conn = get_db()
    row = conn.execute(
        "SELECT report_json FROM reports WHERE id = ? AND user_id = ?",
        (report_id, session["user_id"]),
    ).fetchone()
    conn.close()
    if not row:
        abort(404)
    return render_template(
        "result.html",
        report=json.loads(row["report_json"]),
        name=session.get("name"),
    )


@app.route("/upgrade", methods=["POST"])
@login_required
def upgrade():
    conn = get_db()
    conn.execute("UPDATE users SET is_pro = 1 WHERE id = ?", (session["user_id"],))
    conn.commit()
    conn.close()
    session["is_pro"] = True
    flash("You are now a PRO member. Welcome to the Studio.", "success")
    return redirect(url_for("pro"))


@app.route("/pro")
@login_required
@pro_required
def pro():
    return render_template("pro.html", name=session.get("name"))


@app.route("/pro/chat", methods=["POST"])
@login_required
@pro_required
def pro_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify(reply="Say something — I'm listening."), 400
    return jsonify(reply=mentor_reply(message))


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", "5000"))
    debug = _env_bool("FLASK_DEBUG", default=not IS_PROD)
    host = os.environ.get("HOST", "0.0.0.0" if IS_PROD else "127.0.0.1")
    app.run(debug=debug, host=host, port=port)
