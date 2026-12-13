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
    from playwright.sync_api import sync_playwright, expect
    expect.set_options(timeout=15000)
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
        password_statuses = []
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
                    # Hold the native handoff before navigation starts. A pending
                    # document request prevents WebKit from inspecting the old DOM.
                    form.evaluate("""form => {
                      const original = HTMLFormElement.prototype.submit;
                      window.__qaAuthHandoffs = 0;
                      HTMLFormElement.prototype.submit = function() {
                        if (this === form) window.__qaAuthHandoffs++;
                        else original.call(this);
                      };
                      const hold = event => {
                        if (event.target === form && !event.defaultPrevented) {
                          event.preventDefault(); window.__qaAuthHandoffs++;
                        }
                      };
                      window.addEventListener('submit', hold);
                      window.__qaResumeAuth = () => {
                        window.removeEventListener('submit', hold);
                        HTMLFormElement.prototype.submit = original;
                        original.call(form);
                      };
                      form.requestSubmit();
                    }""")
                    expect(form.locator('button[type="submit"]')).to_have_text("Continuing...")
                    expect(form.locator('button[type="submit"]')).to_be_disabled()
                    form.evaluate("form => form.dispatchEvent(new Event('submit', {bubbles:true, cancelable:true}))")
                    assert page.evaluate("window.__qaAuthHandoffs") == 1, "Duplicate credential POST was not blocked"
                    with page.expect_request(lambda request: request.method == "POST" and
                                             urlsplit(request.url).path == "/auth/continue") as posted:
                        with page.expect_navigation(wait_until="domcontentloaded"):
                            page.evaluate("window.__qaResumeAuth()")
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
                page.on("response", lambda response: password_statuses.append(response.status)
                        if urlsplit(response.url).path == "/api/account/password/set" else None)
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
                page.get_by_role("button", name="Show password", exact=True).click()
                assert page.locator("#new-auth-password").get_attribute("type") == "text"
                page.get_by_role("button", name="Hide password", exact=True).click()
                assert page.locator("#new-auth-password").input_value() == new_password
                with page.expect_navigation(wait_until="domcontentloaded"):
                    page.get_by_role("button", name="Change password", exact=True).click()
                stage = "login_after_reset"
                sign_in(new_password)
                assert recovery.request.get(origin + "/api/auth/me").json()["authenticated"]
                assert not context.request.get(origin + "/api/auth/me").json()["authenticated"]
                stage = "settings_password"
                page.goto(origin + "/settings#account", wait_until="domcontentloaded")
                quota = recovery.request.get(origin + "/api/entitlements").json()["usage"]["ai_requests"]
                expect(page.locator("#account-ai-remaining")).to_have_text(str(max(0, quota["limit"] - quota["used"])))
                expect(page.locator("#account-ai-reset")).not_to_be_empty()
                assert page.locator("#settings-nickname").count() == 1
                page.locator("#settings-current-password").fill("wrong-local-password")
                page.locator("#settings-new-password").fill(password)
                page.locator("#settings-confirm-password").fill(password)
                page.route("**/api/account/password/set", lambda route: route.abort())
                page.get_by_role("button", name="Set password", exact=True).click()
                expect(page.locator("#password-feedback")).not_to_be_empty()
                expect(page.get_by_role("button", name="Set password", exact=True)).to_be_enabled()
                page.unroute("**/api/account/password/set")
                page.get_by_role("button", name="Set password", exact=True).click()
                expect(page.locator("#password-feedback")).to_contain_text("current password")
                expect(page.get_by_role("button", name="Set password", exact=True)).to_be_enabled()
                page.locator("#settings-current-password").fill(new_password)
                page.locator('[aria-controls="settings-new-password"]').click()
                assert page.locator("#settings-new-password").get_attribute("type") == "text"
                page.get_by_role("button", name="Set password", exact=True).click()
                expect(page.locator("#password-feedback")).to_contain_text("Password saved")
                assert page.locator("#settings-new-password").input_value() == ""
                assert page.locator("#settings-new-password").get_attribute("type") == "password"
                csrf = page.locator('meta[name="csrf-token"]').get_attribute("content")
                assert all(value == csrf for value in page.locator('input[name="csrf_token"]').evaluate_all("nodes => nodes.map(n => n.value)"))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.screenshot(path=str(Path('instance') / f'password-settings-{options.browser}.png'), full_page=True)
                page.goto(origin + "/app", wait_until="domcontentloaded")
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
            print(f"PASS ({options.browser}, mobile={options.mobile}): registration/verification/reset/login; loading/duplicate prevention; settings password/visibility/failure recovery; native fields/CSRF; session revocation")
        except Exception as error:
            # Playwright error text can contain filled values and token URLs.
            trace = error.__traceback__
            lines = []
            while trace:
                if trace.tb_frame.f_code.co_filename == __file__:
                    lines.append(trace.tb_lineno)
                trace = trace.tb_next
            print(f"FAIL: stage={stage} error_type={type(error).__name__} script_lines={lines} password_statuses={password_statuses}")
            return 1
        finally:
            server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
