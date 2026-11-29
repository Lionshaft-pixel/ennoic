"""Real Chromium UI checks on disposable SQLite; no production or AI requests."""
import json
import logging
import os
import re
from pathlib import Path
import sys
import tempfile
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "GOOGLE_", "GROQ_", "SMTP_", "RESEND_", "PADDLE_", "RAZORPAY_")) or key in {"DATABASE_URL", "DISCORD_WEBHOOK_URL"}:
            os.environ.pop(key, None)
    os.environ["ENNOIC_SECRET_KEY"] = "isolated-memory-nickname-browser-secret"
    from playwright.sync_api import sync_playwright, expect
    expect.set_options(timeout=15000)
    from werkzeug.serving import make_server, WSGIRequestHandler
    class QuietHandler(WSGIRequestHandler):
        def log(self, *a, **k): pass
    output = ROOT / "instance/memory-nickname-qa"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ennoic-memory-name-") as directory:
        os.environ["ENNOIC_TASK_DB"] = str(Path(directory) / "test.sqlite3")
        import app as application
        import account_store as store
        application.app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
        application.limiter.enabled = False
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        store.initialize()
        users = []
        for kind in ("desktop", "mobile", "mobile-motion", "mobile-skip-motion"):
            user = store.create_user(kind + "@example.com", "browser-memory-password", nickname_pending=True)
            store.verify_email(user["id"])
            users.append(user)
        server = make_server("127.0.0.1", 0, application.app, threaded=True, request_handler=QuietHandler)
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        errors, checks = [], []
        try:
            with sync_playwright() as p:
                edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
                options = {"executable_path": str(edge)} if edge.exists() else {}
                browser = p.chromium.launch(headless=True, args=["--renderer-process-limit=2"], **options)
                for user, width, reduced, skipped_animation in zip(users, (1440, 390, 390, 390), (False, True, False, True), (False, False, False, True)):
                    context = browser.new_context(viewport={"width": width, "height": 900 if width > 400 else 844}, reduced_motion="reduce" if reduced else "no-preference")
                    context.add_init_script("""document.addEventListener('DOMContentLoaded', () => {
                      const circle = document.querySelector('.arc.o'); if (!circle) return;
                      window.nicknameMotion = [];
                      const start = performance.now();
                      function sample() {
                        const matrix = new DOMMatrix(getComputedStyle(circle).transform);
                        window.nicknameMotion.push({scale: matrix.a, y: matrix.f,
                          shown: document.querySelectorAll('#t .on').length,
                          total: document.querySelectorAll('#t .ch').length,
                          inert: document.querySelector('#s1 .rest').inert});
                        if (performance.now() - start < 3200) requestAnimationFrame(sample);
                      }
                      sample();
                    });""")
                    page = context.new_page()
                    page.set_default_timeout(15000)
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    def login():
                        page.goto(origin + "/login")
                        page.locator("#email").fill(user["email"])
                        page.locator("#password").fill("browser-memory-password")
                        with page.expect_navigation(wait_until="load"), page.expect_response(lambda response: response.request.method == "POST" and "/auth/" in response.url) as submission:
                            page.get_by_role("button", name="Continue", exact=True).click()
                        print(f"Login {user['email']}: HTTP {submission.value.status}, next {submission.value.headers.get('location', '')}", flush=True)
                    login()
                    expect(page).to_have_url(origin + "/onboarding/nickname")
                    page.wait_for_load_state("load")
                    expect(page.get_by_role("heading", name="Hi! What should we call you?")).to_be_visible()
                    if skipped_animation:
                        page.locator("#skip-animation").click()
                    expect(page.locator("body")).to_have_class(re.compile(r"\bready\b"))
                    frames = page.evaluate("window.nicknameMotion")
                    if skipped_animation:
                        expect(page.locator("body")).to_have_class(re.compile(r"\bmotion-reduced\b"))
                        assert not page.locator("#s1 .rest").evaluate("element => element.inert")
                    else:
                        assert any(frame["scale"] < .9 and frame["y"] > 0 for frame in frames), frames[:3]
                        assert frames[-1]["scale"] > .99
                        assert any(0 < frame["shown"] < frame["total"] and frame["inert"] for frame in frames)
                        expect(page.locator("#t .on")).to_have_count(len("Hi! What should we call you?"))
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert not store.get_user(user["id"])["nickname_pending"]
                    page.locator("#n").fill("Zoë 王")
                    if not skipped_animation:
                        colors = page.evaluate("""() => new Promise(resolve => {
                          const samples = [], start = performance.now();
                          function sample() {
                            samples.push(Number(getComputedStyle(document.documentElement).getPropertyValue('--p')));
                            if (performance.now() - start < 1300) requestAnimationFrame(sample);
                            else resolve(samples);
                          } sample();
                        })""")
                        assert any(0 < value < 1 for value in colors), colors
                        assert len(set(round(value, 3) for value in colors)) > 10
                        assert all(later >= earlier for earlier, later in zip(colors, colors[1:]))
                        assert colors[-1] > .999
                        checks.append(f"{width}px: circle rises from lowered/scaled position, heading types progressively before controls activate, pasted name continuously cross-fades to lavender")
                    else:
                        assert page.evaluate("Number(getComputedStyle(document.documentElement).getPropertyValue('--p'))") == 1
                    page.screenshot(path=str(output / f"onboarding-{width}.png"))
                    if width > 400:
                        page.route("**/api/account/nickname", lambda route: route.fulfill(status=503, json={"error": "Temporary save error. Retry."}))
                        page.locator("#go").click()
                        expect(page.locator("#feedback")).to_contain_text("Temporary save error")
                        page.unroute("**/api/account/nickname")
                        page.locator("#go").click()
                    elif not skipped_animation:
                        page.locator("#go").click()
                    else:
                        page.locator("#skip").click()
                    if not skipped_animation:
                        expect(page.locator("body")).to_have_class(re.compile(r"\bdone\b"))
                        expect(page.locator("#s2")).to_be_visible()
                        page.wait_for_function("""() => {
                          const bar = document.querySelector('.bar i');
                          if (!bar) return false;
                          const scale = new DOMMatrix(getComputedStyle(bar).transform).a;
                          return scale > .05 && scale < .95;
                        }""")
                        assert page.locator(".orb").evaluate("element => getComputedStyle(element, '::before').animationName") == "sp"
                        checks.append(f"{width}px: arrival screen, rotating orb and animated progress bar complete before dashboard navigation")
                    expect(page.locator("#app")).to_be_visible()
                    if width > 400:
                        expect(page.locator("#greeting").locator("..")).to_contain_text("Zoë 王")
                    else:
                        assert store.get_user(user["id"])["nickname"] == ""
                    # Existing and skipped accounts can set/change a name in Settings.
                    page.goto(origin + "/settings")
                    page.locator('[data-section="account"]').click()
                    page.locator("#settings-nickname").fill("अनुकल्प")
                    page.locator("#nickname-form button").click()
                    expect(page.locator("#nickname-feedback")).to_have_text("Nickname saved.")
                    page.reload()
                    page.locator('[data-section="account"]').click()
                    expect(page.locator("#settings-nickname")).to_have_value("अनुकल्प")
                    page.screenshot(path=str(output / f"settings-{width}.png"))
                    page.goto(origin + "/app")
                    expect(page.locator("#greeting").locator("..")).to_contain_text("अनुकल्प")
                    if width == 390:
                        page.locator("#mobile-menu-toggle").click()
                    page.locator("#open-memory").click()
                    page.locator("#add-memory").click()
                    page.locator('.memory-editor textarea').fill("I prefer dark mode and concise responses, including all important details.")
                    page.locator(".memory-editor").get_by_role("button", name="Save changes").click()
                    expect(page.locator(".memory-editor")).to_have_count(0)
                    expect(page.locator("#memory-status")).to_have_text("Memory saved.")
                    expect(page.locator("#memory-list li")).to_have_count(1)
                    page.locator("#add-memory").click()
                    page.locator('.memory-editor textarea').fill("Hand Alex the keys tomorrow.")
                    page.locator(".memory-editor").get_by_role("button", name="Save changes").click()
                    expect(page.locator(".memory-editor")).to_have_count(0)
                    expect(page.locator("#memory-list li")).to_have_count(2)
                    assert "tomorrow" not in page.locator("#memory-list").inner_text()
                    page.locator("#memory-list .memory-actions button").first.click()
                    page.locator('.memory-editor textarea').fill("A canceled edit.")
                    page.locator(".memory-editor").get_by_role("button", name="Cancel").click()
                    expect(page.locator("#memory-list")).not_to_contain_text("A canceled edit")
                    page.locator("#memory-list .memory-actions button").first.click()
                    page.locator('.memory-editor textarea').fill("My preferred language is Python. Keep <literal markup> intact.")
                    page.locator(".memory-editor").get_by_role("button", name="Save changes").click()
                    expect(page.locator(".memory-editor")).to_have_count(0)
                    expect(page.locator("#memory-list")).to_contain_text("<literal markup>")
                    page.screenshot(path=str(output / f"memories-{width}.png"))
                    assert page.locator("#memory-list literal").count() == 0
                    page.locator("#close-memory").click()
                    page.reload()
                    if width == 390: page.locator("#mobile-menu-toggle").click()
                    page.locator("#open-memory").click()
                    expect(page.locator("#memory-list")).to_contain_text("<literal markup>")
                    page.locator("#memory-list .memory-delete").first.click()
                    page.locator("#ennoic-confirmation").get_by_role("button", name="Delete", exact=True).click()
                    expect(page.locator("#memory-list li")).to_have_count(1)
                    page.locator("#close-memory").click()
                    # A new browser session still must not repeat onboarding.
                    context.close()
                    context = browser.new_context()
                    page = context.new_page()
                    page.set_default_timeout(15000)
                    login()
                    expect(page.locator("#app")).to_be_visible()
                    assert "/onboarding/" not in page.url
                    context.close()
                    checks.append(f"{width}px ({'reduced' if reduced else 'normal'} motion): one-time onboarding/save-or-skip/error retry, Unicode settings/name persistence, safe greeting, independent notes/add/edit/cancel/delete/reload/date resolution, returning login")
                    print(checks[-1], flush=True)
                browser.close()
            assert not errors, errors
            result = {"checks": checks, "page_errors": errors}
            (output / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            print(json.dumps(result, indent=2))
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
