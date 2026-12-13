"""Reproduce a late authenticated response racing logout in an isolated browser.

No .env, production database/accounts, email, OAuth or payment calls. --app-root
can point at the old checkout with --expect-vulnerable to demonstrate the bug.
Only synthetic credentials are used; errors never print cookies or tokens.
"""

import argparse
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from threading import Event, Thread
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--expect-vulnerable", action="store_true")
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    options = parser.parse_args()
    sys.path.insert(0, str(options.app_root.resolve()))
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "GOOGLE_", "GROQ_", "BREVO_", "RESEND_", "SMTP_", "PADDLE_", "RAZORPAY_")) or key in {"DATABASE_URL", "DISCORD_WEBHOOK_URL"}:
            os.environ.pop(key, None)
    os.environ["ENNOIC_SECRET_KEY"] = "isolated-logout-browser-secret-2026-32-chars"
    from flask import request
    from playwright.sync_api import sync_playwright, expect
    from werkzeug.serving import make_server, WSGIRequestHandler
    expect.set_options(timeout=15000)

    class QuietHandler(WSGIRequestHandler):
        def log(self, *args, **kwargs):
            pass

    with tempfile.TemporaryDirectory(prefix="ennoic-logout-") as directory:
        os.environ["ENNOIC_TASK_DB"] = str(Path(directory) / "auth.sqlite3")
        import app
        import account_store
        app.app.config.update(TESTING=True, WTF_CSRF_ENABLED=True, RATELIMIT_ENABLED=False)
        app.limiter.enabled = False
        account_store.initialize()
        user = account_store.create_user("logout-browser@example.invalid", "local-browser-password-2026")
        account_store.verify_email(user["id"])
        started, release = Event(), Event()
        original = app.app.view_functions["app_launch"]

        def delayed_app():
            response = original()
            if request.args.get("logout_race") == "1":
                started.set()
                release.wait(timeout=30)
            return response

        app.app.view_functions["app_launch"] = delayed_app
        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietHandler)
        origin = f"http://127.0.0.1:{server.server_port}"
        Thread(target=server.serve_forever, daemon=True).start()
        stage = "launch"
        restoration_debug = None
        try:
            with patch("app.notify_discord"), patch("app.requests.sessions.Session.request", side_effect=AssertionError("External transport blocked")), sync_playwright() as p:
                engine = getattr(p, options.browser)

                def launch():
                    if options.browser == "chromium":
                        return engine.launch(channel="msedge", headless=True)
                    return engine.launch(headless=True)

                browser = launch()
                context = browser.new_context()
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
                page = context.new_page()
                page.set_default_timeout(15000)
                stage = "sign_in"
                page.goto(origin + "/login")
                page.locator("#email").fill(user["email"])
                page.locator("#password").fill("local-browser-password-2026")
                page.get_by_role("button", name="Continue", exact=True).click()
                expect(page.locator("#app")).to_be_visible()
                page.wait_for_load_state("load")

                stage = "hold_background_response"
                restored_page = context.new_page()
                restored_page.goto(origin + "/settings")
                expect(restored_page.locator("#settings-app")).to_be_visible()
                restored_page.wait_for_load_state("load")
                background = context.new_page()
                background.goto(origin + "/")
                expect(background.locator("#app")).to_be_visible()
                background.evaluate("url => { window.location.href = url; }", origin + "/app?logout_race=1")
                deadline = time.monotonic() + 15
                while not started.is_set() and time.monotonic() < deadline:
                    page.wait_for_timeout(50)
                assert started.is_set(), "Delayed authenticated response did not start"

                stage = "sign_out"
                page.goto(origin + "/settings#account")
                page.locator("#settings-sign-out-form button").click()
                dialog = page.get_by_role("dialog")
                dialog.locator("[data-confirmation-accept]").click()
                expect(page.locator('a[href="/login?form=register"]')).to_be_visible()
                assert context.request.get(origin + "/api/auth/me").json()["authenticated"] is False

                stage = "release_late_response"
                with background.expect_response(lambda r: "logout_race=1" in r.url):
                    release.set()
                background.wait_for_load_state("load")
                state = context.request.get(origin + "/api/auth/me").json()

                stage = "get_started_and_direct_login"
                page.get_by_role("link", name=re.compile("get started", re.I)).first.click()
                if options.expect_vulnerable:
                    assert state["authenticated"] is True
                    expect(page.locator("#app")).to_be_visible()
                    page.goto(origin + "/login")
                    expect(page.locator("#app")).to_be_visible()
                    print("REPRODUCED: late background response restores authentication; Get Started and /login both return to app")
                    browser.close()
                    return 0
                assert state["authenticated"] is False
                expect(page.locator("#email")).to_be_visible()
                page.goto(origin + "/login")
                expect(page.locator("#email")).to_be_visible()

                stage = "restored_background_document"
                # Real BFCache availability varies; send its standard event to
                # the restored authenticated document to test revalidation.
                restored_page.bring_to_front()
                restored_page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))")
                restoration_debug = restored_page.evaluate("""() => ({
                  visible:document.visibilityState, ready:document.readyState,
                  marker:document.querySelector('meta[name="ennoic-authenticated"]')?.content,
                  script:!!document.querySelector('script[src="/static/auth-session.js"]'),
                  path:location.pathname
                })""")
                expect(restored_page.locator("#email")).to_be_visible()
                saved = context.storage_state()
                browser.close()

                stage = "browser_restart"
                browser = launch()
                restored = browser.new_context(storage_state=saved)
                restored.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
                page = restored.new_page()
                page.goto(origin + "/login")
                expect(page.locator("#email")).to_be_visible()
                assert restored.request.get(origin + "/api/auth/me").json()["authenticated"] is False
                browser.close()
                print(f"PASS ({options.browser}): late response/logout race, Get Started, direct login, restored-page revalidation and browser restart stay signed out")
        except Exception as error:
            print(f"FAIL: stage={stage} error_type={type(error).__name__}")
            if stage == "restored_background_document":
                print("Restoration diagnostics", restoration_debug)
            return 1
        finally:
            release.set()
            server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
