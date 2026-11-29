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

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "662ee87f5e94378ebc487821e4ed5291b66b1f7d"
sys.path.insert(0, str(ROOT))


def create_preview_app():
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
    directory = ROOT / "instance/dashboard-preview"
    directory.mkdir(parents=True, exist_ok=True)
    secret_path = directory / "session-secret"
    if not secret_path.exists():
        secret_path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    os.environ["ENNOIC_TASK_DB"] = str(directory / "preview.sqlite3")
    os.environ["ENNOIC_SECRET_KEY"] = secret_path.read_text(encoding="utf-8")
    from flask import render_template_string
    from flask_login import current_user, login_required
    from flask_wtf.csrf import generate_csrf
    import app as application
    import account_store
    import task_store

    account_store.initialize()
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
    print("New dashboard: http://127.0.0.1:5000/app")
    print("Old dashboard: http://127.0.0.1:5000/preview/old")
    print("Local account: preview@example.com / ennoic-local-preview-2026")
    print("Chat uses your Groq key when configured. Other external services are disabled.")
    preview_app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
