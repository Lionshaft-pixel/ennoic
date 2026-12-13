"""Exercise the regular browser's verification/reset/sign-in forms with Chromium.

Uses synthetic credentials, a disposable SQLite database and intercepted email.
Never loads .env, sends real email, or accesses the production database.
Requires Playwright and installed Chromium or Microsoft Edge.
"""

import os
import argparse
from pathlib import Path
import re
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--mobile", action="store_true")
    options = parser.parse_args()
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "GOOGLE_", "GROQ_", "PADDLE_", "PAYU_", "RAZORPAY_", "SMTP_", "RESEND_", "BREVO_")) or key in {"DATABASE_URL", "DISCORD_WEBHOOK_URL"}:
            os.environ.pop(key, None)
    os.environ["ENNOIC_SECRET_KEY"] = "isolated-auth-browser-smoke-secret-2026"
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server, WSGIRequestHandler

    class QuietHandler(WSGIRequestHandler):
        def log(self, *args, **kwargs):
            # Access logs must not print verification or password-reset URLs.
            pass

    with tempfile.TemporaryDirectory(prefix="ennoic-auth-browser-") as directory:
        os.environ["ENNOIC_TASK_DB"] = str(Path(directory) / "auth.sqlite3")
        import app
        app.app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
        app.limiter.enabled = False
        server = make_server("127.0.0.1", 0, app.app, request_handler=QuietHandler)
        origin = f"http://127.0.0.1:{server.server_port}"
        os.environ["ENNOIC_PUBLIC_ORIGIN"] = origin
        Thread(target=server.serve_forever, daemon=True).start()
        outbox = []

        def capture_email(recipient, subject, body, **kwargs):
            outbox.append(body)
            return True

        stage = "launch"
        try:
            with patch("app._email_delivery_configured", return_value=True), patch(
                "app._send_account_email", side_effect=capture_email
            ), patch("app.notify_discord"), sync_playwright() as playwright:
                engine = getattr(playwright, options.browser)
                try:
                    browser = engine.launch(headless=True)
                except Exception:
                    if options.browser != "chromium":
                        raise
                    browser = engine.launch(channel="msedge", headless=True)
                device = playwright.devices["iPhone 13"] if options.mobile else {}
                context = browser.new_context(**device)
                # Keep this test independent of external font/CDN availability.
                context.route("**/*", lambda route: route.continue_()
                              if route.request.url.startswith(origin + "/") else route.abort())
                page = context.new_page()
                page.set_default_timeout(15000)
                email = "browser-flow@example.com"
                password = "  Synthetic+Password&=café-123  "

                def sign_in(value):
                    page.wait_for_selector("#email")
                    form = page.locator('form[action="/auth/continue"]')
                    assert form.count() == 1, "Expected one visible credential form"
                    assert form.locator('#email[name="email"]').count() == 1
                    assert form.locator('#email').get_attribute('autocomplete') == 'username'
                    assert form.locator('#password[name="password"][type="password"]').count() == 1
                    assert page.locator('input[type="hidden"][name="password"]').count() == 0
                    assert form.locator('input[name="csrf_token"]').count() == 1
                    form.locator("#email").fill(email.upper())
                    form.locator("#password").fill(value)
                    with page.expect_request(lambda request: request.method == "POST" and
                                             urlsplit(request.url).path == "/auth/continue") as posted:
                        with page.expect_navigation(wait_until="domcontentloaded"):
                            form.locator('button[type="submit"]').click()
                    fields = parse_qs(posted.value.post_data, keep_blank_values=True)
                    assert fields["email"] == [email.upper()], "Email submission changed"
                    assert fields["password"] == [value], "Password submission changed"
                    assert fields["csrf_token"][0], "CSRF token missing"
                    assert not urlsplit(posted.value.url).query, "Credentials must stay in the POST body"

                stage = "registration"
                # Simulate a slow/failed enhancement script. The visible native
                # form must already carry CSRF before any user can submit it.
                context.route("**/static/auth-integration.js", lambda route: route.abort())
                page.goto(origin + "/login", wait_until="domcontentloaded")
                sign_in(password)
                context.unroute("**/static/auth-integration.js")
                assert len(outbox) == 1, "Native form registration must succeed before enhancements load"
                assert not context.request.get(origin + "/api/auth/me").json()["authenticated"]
                stage = "verification"
                page.goto(re.search(r"https?://\S+", outbox[-1]).group(), wait_until="domcontentloaded")
                stage = "login_after_verification"
                sign_in(password)
                assert context.request.get(origin + "/api/auth/me").json()["authenticated"]

                # A separate anonymous browser follows the actual recovery UI.
                recovery = browser.new_context(**device)
                recovery.route("**/*", lambda route: route.continue_()
                               if route.request.url.startswith(origin + "/") else route.abort())
                page = recovery.new_page()
                page.set_default_timeout(15000)
                stage = "reset_request"
                page.goto(origin + "/login", wait_until="domcontentloaded")
                page.get_by_text("Forgot password?", exact=True).click()
                page.locator("#auth-email-action").fill(email.upper())
                with page.expect_navigation(wait_until="domcontentloaded"):
                    page.get_by_role("button", name="Send reset link", exact=True).click()
                stage = "password_reset"
                page.goto(re.search(r"https?://\S+", outbox[-1]).group(), wait_until="domcontentloaded")
                new_password = "  Synthetic+NEW&=café-789  "
                page.locator("#new-auth-password").fill(new_password)
                with page.expect_navigation(wait_until="domcontentloaded"):
                    page.get_by_role("button", name="Change password", exact=True).click()
                stage = "login_after_reset"
                sign_in(new_password)
                assert recovery.request.get(origin + "/api/auth/me").json()["authenticated"]
                assert not context.request.get(origin + "/api/auth/me").json()["authenticated"]
                if options.mobile:
                    stage = "mobile_layout"
                    page.wait_for_selector("#app")
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert page.locator("#composer-input").evaluate("e => parseFloat(getComputedStyle(e).fontSize)") >= 16
                    assert page.locator("#composer-input").evaluate("e => getComputedStyle(e).userSelect") != "none"
                    menu = page.locator("#mobile-menu-toggle")
                    assert menu.evaluate("e => getComputedStyle(e).userSelect") == "none"
                    menu.click()
                    assert menu.get_attribute("aria-expanded") == "true"
                    page.locator("#sidebar-close").click()
                    assert menu.get_attribute("aria-expanded") == "false"
                    page.locator("#show-tasks-view").click()
                    page.locator("#create-task").wait_for(state="visible")
                    page.locator("#show-chat-view").click()
                    page.locator("#composer-input").wait_for(state="visible")
                browser.close()
            print(f"PASS ({options.browser}, mobile={options.mobile}): registration -> verification -> login; reset -> login; visible POST fields; old session revoked")
        except Exception as error:
            # Playwright error text can contain filled values and token URLs.
            print(f"FAIL: stage={stage} error_type={type(error).__name__}")
            return 1
        finally:
            server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
