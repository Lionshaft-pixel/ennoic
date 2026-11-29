"""Local dashboard review with real handlers and disposable, seeded account data.

Run: python scripts/preview_dashboard.py
Reads only GROQ_API_KEY/GROQ_MODEL from .env; no production DB, email, billing,
OAuth or notification credentials. Data persists in instance/dashboard-preview.
"""
import os
from pathlib import Path
import secrets
import subprocess
import sys
from datetime import date, timedelta
from collections import deque

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "662ee87f5e94378ebc487821e4ed5291b66b1f7d"
sys.path.insert(0, str(ROOT))


def create_preview_app(*, data_directory=None):
    import dotenv
    local_values = dotenv.dotenv_values(ROOT / ".env")
    ai_values = {key: os.environ.get(key) or local_values.get(key) for key in ("GROQ_API_KEY", "GROQ_MODEL")}
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "GOOGLE_", "GROQ_", "PADDLE_", "RAZORPAY_", "SMTP_", "RESEND_")) or key in {"DATABASE_URL", "DISCORD_WEBHOOK_URL"}:
            os.environ.pop(key, None)
    for key, value in ai_values.items():
        if value:
            os.environ[key] = value
    directory = Path(data_directory) if data_directory is not None else ROOT / "instance/dashboard-preview"
    directory.mkdir(parents=True, exist_ok=True)
    secret_path = directory / "session-secret"
    if not secret_path.exists():
        secret_path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    os.environ["ENNOIC_TASK_DB"] = str(directory / "preview.sqlite3")
    os.environ["ENNOIC_SECRET_KEY"] = secret_path.read_text(encoding="utf-8")
    from flask import render_template_string, redirect, session, url_for
    from flask_login import current_user, login_required, login_user, logout_user
    from flask_wtf.csrf import generate_csrf
    import app as application
    import account_store
    import task_store

    application.app.config["RATELIMIT_ENABLED"] = False
    application.limiter.enabled = False
    account_store.initialize()
    # These overrides and routes exist only in this loopback preview process.
    # Exercise real signup/verification without SMTP or a production account.
    inbox = deque(maxlen=40)
    application._email_delivery_configured = lambda: True

    def deliver_locally(account, purpose):
        token = application._create_email_token(account, purpose)
        endpoint = "verify_email" if purpose == "verify" else "reset_password"
        inbox.append({"email": account["email"], "purpose": purpose,
                      "url": url_for(endpoint, token=token)})
        return True

    application._send_token_email = deliver_locally
    email = "preview@example.com"
    user = account_store.get_user_by_email(email)
    if user is None:
        user = account_store.create_user(email, "ennoic-local-preview-2026")
        account_store.verify_email(user["id"])
        for title, priority, offset, project in [
            ("Send revised proposal to Meera", "high", 0, "Work"),
            ("Review pull request #214", "high", 0, "Ennoic"),
            ("Book dentist appointment", "low", 0, "Personal"),
            ("Draft launch announcement", "high", 4, "Ennoic"),
            ("Renew passport", "medium", -2, "Personal"),
        ]:
            task_store.create_task(dict(title=title, priority=priority, project=project,
                                        due_date=(date.today() + timedelta(days=offset)).isoformat()), user_id=user["id"])
        account_store.remember(user["id"], "You", "prefer deep work before noon", "always")
        account_store.create_conversation(user["id"], "preview-launch", "Plan the launch week", [
            {"role": "user", "text": "What’s left to prepare for launch?"},
            {"role": "assistant", "text": "Here are your launch tasks:\n\n- **Draft launch announcement** (open · Ennoic)\n- **Review pull request #214** (open · Ennoic)"},
        ])

    @application.app.route("/preview")
    def preview_tools():
        return render_template_string("""<!doctype html><html lang="en"><head>
          <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
          <title>Ennoic local testing</title><style>
          body{max-width:680px;margin:50px auto;padding:20px;background:#111116;color:#eee;font:16px/1.6 system-ui}
          a{color:#c0afff}button{padding:12px 18px;margin:8px 0;background:#9a85ff;color:#111;border:0;border-radius:12px;font:inherit;cursor:pointer}
          li{margin:14px 0}form{margin:20px 0}small{color:#bbb}</style></head><body>
          <h1>Local signup playground</h1>
          <p>Accounts here exist only in your local preview database. No production
          accounts, verification emails, or 30-day deletion wait.</p>
          <form method="post" action="/preview/onboarding"><input type="hidden" name="csrf_token" value="{{ csrf }}">
          <button>Replay nickname onboarding</button><br><small>Uses the local demo account; repeat as often as you like.</small></form>
          <form method="post" action="/preview/signup"><input type="hidden" name="csrf_token" value="{{ csrf }}">
          <button>Try full email signup</button><br><small>Use any test email, such as trial@example.com, and a password of at least 12 characters.</small></form>
          <p><a href="/preview/inbox" target="_blank" rel="noopener">Open local verification inbox</a> · <a href="/app">Dashboard</a></p>
          <p>After signup, open the inbox, follow the verification link, and sign in.
          You can test again with another test email. Close the server when finished.</p>
          </body></html>""", csrf=generate_csrf())

    @application.app.route("/preview/inbox")
    def preview_inbox():
        return render_template_string("""<!doctype html><html lang="en"><head>
          <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
          <title>Local verification inbox</title></head><body>
          <h1>Local verification inbox</h1><p>No emails are sent. Refresh after signup.</p>
          <ul>{% for message in messages %}<li>{{ message.email }} — {{ message.purpose }}:
          <a href="{{ message.url }}">Open {{ message.purpose }} link</a></li>
          {% else %}<li>No messages yet.</li>{% endfor %}</ul><a href="/preview">Back to local testing</a>
          </body></html>""", messages=list(reversed(inbox)))

    @application.app.route("/preview/signup", methods=["POST"])
    def preview_signup():
        logout_user()
        session.clear()
        return redirect(url_for("login_page", form="register"))

    @application.app.route("/preview/onboarding", methods=["POST"])
    def preview_onboarding():
        demo = account_store.get_user_by_email(email)
        login_user(application.Account(demo), fresh=True)
        session["account_auth_version"] = demo["auth_version"]
        session.permanent = True
        with account_store.connection() as db:
            db.execute("UPDATE users SET nickname_pending = 1 WHERE id = ?", (demo["id"],))
        return redirect(url_for("nickname_onboarding"))

    # Git preserves the original frontend; comparison routes exist only here.
    old_template = subprocess.check_output(["git", "show", f"{BASELINE}:templates/index.html"], cwd=ROOT).decode("utf-8")
    old_script = subprocess.check_output(["git", "show", f"{BASELINE}:static/script.js"], cwd=ROOT).decode("utf-8")

    @application.app.route("/preview/old")
    @login_required
    def old_dashboard():
        return render_template_string(old_template.replace('/static/script.js', '/preview/old-script.js'),
                                      user=current_user, csrf_token=generate_csrf(), account_plan="free")

    @application.app.route("/preview/old-script.js")
    @login_required
    def old_javascript():
        return application.app.response_class(old_script, mimetype="application/javascript")

    return application.app


if __name__ == "__main__":
    preview_app = create_preview_app()
    print("Signup playground: http://127.0.0.1:5000/preview")
    print("Local verification inbox: http://127.0.0.1:5000/preview/inbox")
    print("New dashboard: http://127.0.0.1:5000/app")
    print("Old dashboard: http://127.0.0.1:5000/preview/old")
    print("Local account: preview@example.com / ennoic-local-preview-2026")
    print("Chat uses your Groq key when configured. Other external services are disabled.")
    preview_app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
