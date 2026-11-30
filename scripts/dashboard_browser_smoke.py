"""Exercise the dashboard against an isolated SQLite database in real Chromium.

Never loads .env. AI transport is stubbed; Flask handlers, CSRF, persistence,
authentication and frontend actions are real. Requires playwright and Chromium
or installed Edge. Screenshots and results go in ignored instance/dashboard-qa.
Run: python scripts/dashboard_browser_smoke.py
"""
import json
import logging
import os
from datetime import date, timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "662ee87f5e94378ebc487821e4ed5291b66b1f7d"
sys.path.insert(0, str(ROOT))
import dotenv
from playwright.sync_api import sync_playwright, expect
from flask import render_template_string
from werkzeug.serving import make_server, WSGIRequestHandler


class QuietHandler(WSGIRequestHandler):
    def log(self, *args, **kwargs):
        pass


def dispatch_touch_swipe(session, start, end):
    session.send("Input.dispatchTouchEvent", {
        "type": "touchStart",
        "touchPoints": [{"x": start[0], "y": start[1], "id": 1}],
    })
    for fraction in (1 / 3, 2 / 3, 1):
        point = [
            start[index] + (end[index] - start[index]) * fraction
            for index in range(2)
        ]
        session.send("Input.dispatchTouchEvent", {
            "type": "touchMove",
            "touchPoints": [{"x": point[0], "y": point[1], "id": 1}],
        })
    session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def main():
    dotenv.load_dotenv = lambda *args, **kwargs: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "GOOGLE_", "GROQ_", "PADDLE_", "RAZORPAY_", "SMTP_", "RESEND_")) or key in {"DATABASE_URL", "DISCORD_WEBHOOK_URL"}:
            os.environ.pop(key, None)
    os.environ["ENNOIC_SECRET_KEY"] = "isolated-dashboard-smoke-secret-2026"
    output = ROOT / "instance/dashboard-qa"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ennoic-dashboard-") as directory:
        os.environ["ENNOIC_TASK_DB"] = str(Path(directory) / "test.sqlite3")
        import app as application
        import account_store
        import task_store
        application.app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
        application.limiter.enabled = False
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        account_store.initialize()
        user = account_store.create_user("anukalp@example.com", "dashboard-local-password-2026")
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
        parent = task_store.create_task({"title": "Quarterly review", "project": "Work"}, user_id=user["id"])
        task_store.create_tasks([{"title": "Prepare review slides"}], parent_task_id=parent["id"], user_id=user["id"])
        account_store.remember(user["id"], "You", "prefer deep work before noon", "always")
        account_store.create_conversation(user["id"], "launch-week", "Plan the launch week", [
            {"role": "user", "text": "I need to get ready for the launch next week. Can you help me sort what’s left?"},
            {"role": "assistant", "text": "Two launch tasks are on the critical path. Want me to mark both as high priority?\n\n- **Draft launch announcement** (open · Ennoic)\n- **Review pull request #214** (open · Ennoic)"},
            {"role": "user", "text": "Yes. And leave the passport renewal where it is."},
            {"role": "assistant", "text": "Both are high priority now. The passport renewal stays under Overdue so it doesn’t get lost."},
        ])
        account_store.create_conversation(user["id"], "errands", "Weekly groceries and errands")
        assistant_reply = (
            "Local AI transport test succeeded.\n\n"
            "## Formatting check\n\n"
            "A **bold phrase**, `inline code`, and [a link](https://example.test).\n\n"
            "- First list item\n- Second list item\n\n"
            "Inline math: \\(x^2\\) and $\\frac{1}{2}$.\n\n"
            "\\[\n\\frac{a}{b}\n\\]\n\n"
            "Chemical formula: \\(\\mathrm{H_2O}\\).\n\n"
            "```python\nprint('safe code')\n```\n\n"
            "<script>window.__qaInjected = true;</script>"
        )
        application.process_message_with_metadata = lambda *a, **k: {"reply": assistant_reply}
        application.ask_cloud_model = lambda *a, **k: json.dumps({"title": "Local Dashboard Review"})
        application.requests.sessions.Session.request = lambda *a, **k: (_ for _ in ()).throw(AssertionError("External server request blocked"))
        # QA-only comparison routes; no preview/debug route enters production.
        old_template = subprocess.check_output(["git", "show", f"{BASELINE}:templates/index.html"], cwd=ROOT).decode("utf-8")
        old_script = subprocess.check_output(["git", "show", f"{BASELINE}:static/script.js"], cwd=ROOT).decode("utf-8")
        @application.app.route("/qa/old-dashboard")
        def old_dashboard():
            return render_template_string(old_template.replace('/static/script.js', '/qa/old-script.js'), user=user, account_plan="free")
        @application.app.route("/qa/old-script.js")
        def old_javascript():
            return application.app.response_class(old_script, mimetype="application/javascript")
        server = make_server("127.0.0.1", 0, application.app, threaded=True, request_handler=QuietHandler)
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        errors = []
        checks = []
        try:
            with sync_playwright() as p:
                edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
                options = {"executable_path": str(edge)} if edge.exists() else {}
                browser = p.chromium.launch(headless=True, **options)
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                task_requests = []
                page.on("request", lambda request: task_requests.append(request.url) if "/api/tasks?" in request.url and request.method == "GET" else None)
                page.set_default_timeout(15000)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(origin + "/login")
                page.locator("#email").fill(user["email"])
                page.locator("#password").fill("dashboard-local-password-2026")
                page.get_by_role("button", name="Continue", exact=True).click()
                page.wait_for_selector("#app")
                expect(page.locator("#task-status")).to_contain_text("3 tasks")
                expect(page.locator("#open-settings")).to_have_text("My Account")
                expect(page.locator(".dashboard-avatar")).to_have_text("M")
                expect(page.locator(".account-menu-user")).not_to_contain_text(user["email"])
                assert page.evaluate(
                    "document.documentElement.dataset.taskPanelPreference"
                ) == "open"
                expect(page.locator("#task-dashboard")).to_be_visible()
                first_frame = context.new_page()
                first_frame.set_viewport_size({"width": 1440, "height": 900})
                first_frame.add_init_script("""(() => {
                  const params = new URL(location.href).searchParams;
                  const panel = params.get("qaPanel");
                  if (panel === "unset") localStorage.removeItem("ennoic-mind:task-panel");
                  else localStorage.setItem("ennoic-mind:task-panel", panel === "closed" ? "closed" : "open");
                  localStorage.setItem("ennoic-mind:language", "en");
                  Math.random = () => 0.02;
                  const hour = Number(params.get("qaHour"));
                  const nativeGetHours = Date.prototype.getHours;
                  Date.prototype.getHours = function() {
                    return Number.isInteger(hour) ? hour : nativeGetHours.call(this);
                  };
                })();""")
                first_frame.route(
                    "**/static/script.js*",
                    lambda route: route.fulfill(status=200, content_type="text/javascript", body=""),
                )
                for hour, greeting, panel in [
                    (4, "Up late?", "closed"), (5, "Good morning.", "open"),
                    (9, "Good morning.", "unset"),
                    (11, "Good morning.", "closed"), (12, "Good afternoon.", "open"),
                    (16, "Good afternoon.", "closed"), (17, "Good evening.", "open"),
                    (20, "Good evening.", "closed"), (21, "Up late?", "open"),
                    (0, "Up late?", "closed"),
                ]:
                    first_frame.goto(f"{origin}/?qaHour={hour}&qaPanel={panel}", wait_until="load")
                    expect(first_frame.locator("#greeting")).to_have_text(greeting)
                    starter = first_frame.locator("#conversation-starter").text_content()
                    assert starter == "What are we working on today?"
                    assert first_frame.evaluate("""(starter) => {
                      const phrases = window.EnnoicConversationStarters;
                      return document.documentElement.dataset.conversationStarter === starter
                        && (phrases[document.documentElement.dataset.dashboardLanguage] || phrases.en).includes(starter);
                    }""", starter)
                    display = first_frame.locator("#task-dashboard").evaluate(
                        "(element) => getComputedStyle(element).display"
                    )
                    assert display == ("none" if panel == "closed" else "flex"), (hour, panel, display)
                    preference = first_frame.evaluate(
                        "document.documentElement.dataset.taskPanelPreference"
                    )
                    assert preference == ("closed" if panel == "closed" else "open"), (hour, panel, preference)
                    assert first_frame.evaluate(
                        "document.documentElement.classList.contains('greeting-ready')"
                    )
                first_frame.close()
                timezone_results = []
                fixed_clock = """(() => {
                  const NativeDate = Date;
                  const fixed = NativeDate.parse("2026-01-01T20:30:00.000Z");
                  window.Date = class extends NativeDate {
                    constructor(...args) { super(...(args.length ? args : [fixed])); }
                    static now() { return fixed; }
                  };
                  localStorage.setItem("ennoic-mind:task-panel", "open");
                })();"""
                for timezone, expected in [
                    ("Pacific/Kiritimati", "Good morning."),
                    ("America/Los_Angeles", "Good afternoon."),
                ]:
                    timezone_context = browser.new_context(
                        viewport={"width": 1440, "height": 900},
                        timezone_id=timezone,
                        storage_state=context.storage_state(),
                    )
                    timezone_page = timezone_context.new_page()
                    timezone_page.add_init_script(fixed_clock)
                    timezone_page.route(
                        "**/static/script.js*",
                        lambda route: route.fulfill(status=200, content_type="text/javascript", body=""),
                    )
                    timezone_page.goto(origin + "/app", wait_until="load")
                    expect(timezone_page.locator("#greeting")).to_have_text(expected)
                    timezone_results.append(timezone)
                    timezone_context.close()
                page.evaluate("localStorage.removeItem('ennoic-mind:task-panel')")
                if page.locator("#app").get_attribute("data-task-panel") == "closed":
                    page.locator("#restore-tasks").click()
                checks.append(
                    "first-frame saved panel state and all greeting boundaries before deferred dashboard code; "
                    f"browser timezone greetings: {', '.join(timezone_results)}"
                )
                local_hour = page.evaluate("new Date().getHours()")
                local_greeting = "Up late?" if local_hour >= 21 or local_hour < 5 else (
                    "Good morning." if local_hour < 12 else
                    "Good afternoon." if local_hour < 17 else "Good evening."
                )
                expect(page.locator("#greeting")).to_have_text(local_greeting)
                page.evaluate("""() => {
                  window.__qaNativeGetHours = Date.prototype.getHours;
                  Date.prototype.getHours = function() { return window.__qaLocalHour; };
                }""")
                for hour, greeting in [
                    (4, "Up late?"), (5, "Good morning."), (11, "Good morning."),
                    (12, "Good afternoon."), (16, "Good afternoon."),
                    (17, "Good evening."), (20, "Good evening."),
                    (21, "Up late?"), (0, "Up late?"),
                ]:
                    page.evaluate("(hour) => { window.__qaLocalHour = hour; document.getElementById('new-chat').click(); }", hour)
                    expect(page.locator("#greeting")).to_have_text(greeting)
                starter_samples = page.evaluate("""() => {
                  const samples = [];
                  for (let i = 0; i < 120; i++) {
                    document.getElementById('new-chat').click();
                    samples.push(document.getElementById('conversation-starter').textContent);
                  }
                  Date.prototype.getHours = window.__qaNativeGetHours;
                  return samples;
                }""")
                assert len(set(starter_samples)) >= 30, len(set(starter_samples))
                assert all(a != b for a, b in zip(starter_samples, starter_samples[1:]))
                stable_starter = page.locator("#conversation-starter").text_content()
                page.locator('[data-task-view="upcoming"]').click()
                expect(page.locator("#conversation-starter")).to_have_text(stable_starter)
                checks.append("neutral missing-name fallback, browser-local greeting periods and 120 stable/non-repeating randomized starter selections")
                for view, count in [("today", 3), ("upcoming", 1), ("overdue", 1), ("open", 7), ("completed", 0)]:
                    expect(page.locator(f'[data-task-count="{view}"]')).to_have_text(str(count))
                baseline_requests = len(task_requests)
                filter_ms = page.evaluate("""() => {
                  const start = performance.now();
                  for (let i = 0; i < 4; i++) document.querySelectorAll('[data-task-view]').forEach(button => button.click());
                  document.querySelector('[data-task-view="today"]').click();
                  return performance.now() - start;
                }""")
                assert len(task_requests) == baseline_requests, task_requests
                checks.append(f"21 local filter switches: {filter_ms:.1f}ms total, zero task requests; all five counters correct")
                page.get_by_role("button", name="Plan the launch week", exact=True).click()
                expect(page.locator("#conversation-title")).to_have_text("Plan the launch week")
                expect(page.locator(".chat-task-card")).to_have_count(2)
                page.screenshot(path=str(output / "desktop.png"))
                checks.append("sign-in, real task/conversation data, conversation switching")
                old_page = context.new_page()
                old_page.goto(origin + "/qa/old-dashboard")
                old_page.screenshot(path=str(output / "old-dashboard.png"))
                old_page.close()
                # Right-hand panel resizes in the direction of the pointer/key.
                divider = page.locator("#panel-divider")
                before = page.locator("#task-dashboard").bounding_box()["width"]
                divider.focus()
                page.keyboard.press("ArrowLeft")
                assert page.locator("#task-dashboard").bounding_box()["width"] > before
                box = divider.bounding_box()
                page.mouse.move(box["x"] + 3, box["y"] + 100)
                page.mouse.down()
                page.mouse.move(box["x"] - 30, box["y"] + 100)
                page.mouse.up()
                page.locator("#collapse-tasks").click()
                expect(page.locator("#task-dashboard")).not_to_be_visible()
                page.locator("#restore-tasks").click()
                page.locator("#toggle-sidebar").click()
                expect(page.locator("#sidebar")).not_to_be_visible()
                main_before = page.locator(".main").bounding_box()
                page.locator("#toggle-sidebar").hover()
                expect(page.locator("#app")).to_have_attribute("data-sidebar-preview", "true")
                assert page.locator(".main").bounding_box() == main_before
                page.locator("#composer-input").click()
                page.mouse.move(700, 500)
                expect(page.locator("#sidebar")).not_to_be_visible()
                page.locator("#toggle-sidebar").click()
                sidebar_width = page.locator("#sidebar").bounding_box()["width"]
                page.locator("#sidebar-divider").focus()
                page.keyboard.press("ArrowRight")
                assert page.locator("#sidebar").bounding_box()["width"] > sidebar_width
                checks.append("desktop hover overlay does not shift main content; mouse-leave collapse, pinning, keyboard sidebar resizing")
                checks.append("keyboard/pointer panel resizing, collapse and restore")
                row = page.locator('[data-conversation-id="errands"]')
                row.hover()
                row_bounds = row.bounding_box()
                trigger_bounds = row.locator(".conversation-menu-trigger").bounding_box()
                title_bounds = row.locator(".history-item-title").bounding_box()
                assert trigger_bounds["x"] >= row_bounds["x"]
                assert trigger_bounds["x"] + trigger_bounds["width"] <= row_bounds["x"] + row_bounds["width"]
                assert title_bounds["x"] + title_bounds["width"] <= trigger_bounds["x"]
                row.locator(".conversation-menu-trigger").click()
                row.get_by_role("menuitem", name="Rename", exact=True).click()
                row.locator(".conversation-rename input").fill("Renamed errands")
                row.get_by_role("button", name="Save", exact=True).click()
                expect(row.locator(".history-item-title")).to_have_text("Renamed errands")
                row.hover()
                row.locator(".conversation-menu-trigger").click()
                row.get_by_role("menuitem", name="Pin", exact=True).click()
                expect(row.locator(".pinned-indicator")).to_be_visible()
                row.hover()
                row.locator(".conversation-menu-trigger").click()
                row.get_by_role("menuitem", name="Delete", exact=True).click()
                page.locator("#ennoic-confirmation").get_by_role("button", name="Delete", exact=True).click()
                expect(row).to_have_count(0)
                checks.append("persisted conversation rename, pin and deletion; embedded task cards")
                page.locator("#search").fill("launch")
                expect(page.locator(".history-row")).to_have_count(1)
                page.locator("#search").fill("")
                page.locator('[data-task-view="open"]').click()
                page.locator("#task-search").fill("Ennoic")
                expect(page.locator(".task-item")).to_have_count(2)
                page.locator("#task-search").fill("")
                expect(page.locator(".task-item.subtask")).to_have_count(1)
                page.locator("#create-task").click()
                page.locator("#task-title-input").fill("QA manual task")
                page.locator("#task-project-input").fill("QA project")
                page.locator("#task-priority-input").select_option("high")
                page.locator("#save-task").click()
                expect(page.locator(".task-title", has_text="QA manual task")).to_be_visible()
                page.get_by_role("button", name="Edit QA manual task", exact=True).click(force=True)
                page.locator("#task-title-input").fill("QA edited task")
                page.locator("#save-task").click()
                page.get_by_role("checkbox", name="Complete QA edited task", exact=True).check()
                page.locator('[data-task-view="completed"]').click()
                expect(page.locator(".task-title", has_text="QA edited task")).to_be_visible()
                page.get_by_role("button", name="Delete QA edited task", exact=True).click(force=True)
                page.locator("#ennoic-confirmation").get_by_role("button", name="Delete", exact=True).click()
                expect(page.locator(".task-title", has_text="QA edited task")).to_have_count(0)
                checks.append("task/project search, subtasks, manual create/edit/complete/delete with confirmation")
                page.locator("#open-memory").click()
                expect(page.locator("#memory-list")).to_contain_text("deep work before noon")
                page.locator("#memory-list .memory-actions button").first.click()
                page.locator('.memory-editor textarea[name="content"]').fill("Prefer violet, short replies, and deep work before noon.")
                page.locator(".memory-editor").get_by_role("button", name="Save changes", exact=True).click()
                expect(page.locator("#memory-status")).to_have_text("Memory saved.")
                expect(page.locator("#memory-list")).to_contain_text("Prefer violet")
                page.keyboard.press("Escape")
                page.locator("#open-memory").click()
                expect(page.locator("#memory-list")).to_contain_text("Prefer violet")
                page.locator("#memory-list .memory-delete").click()
                page.locator("#ennoic-confirmation").get_by_role("button", name="Delete", exact=True).click()
                expect(page.locator("#memory-list li")).to_have_count(0)
                page.locator("#close-memory").click()
                checks.append("memory edit/save/reopen persistence and direct deletion")
                page.locator("#new-chat").click()
                expect(page.locator("#sidebar")).to_be_visible()
                page.locator("#composer-input").fill("Hello dashboard")
                page.locator("#send").click()
                expect(page.locator(".message.assistant")).to_contain_text("Local AI transport test succeeded.")
                reply = page.locator(".message.assistant").last
                expect(reply.locator("h2")).to_have_text("Formatting check")
                expect(reply.locator("strong")).to_contain_text("bold phrase")
                expect(reply.locator("p code")).to_have_text("inline code")
                expect(reply.locator("ul li")).to_have_count(2)
                expect(reply.locator('a[href="https://example.test"]')).to_have_count(1)
                expect(reply.locator("pre code")).to_contain_text("print('safe code')")
                expect(reply.locator(".katex")).to_have_count(4)
                expect(reply.locator(".katex-display")).to_have_count(1)
                assert page.evaluate("!!document.querySelector('link[href*=\"katex.min.css\"]')?.sheet")
                expect(reply.locator("script")).to_have_count(0)
                assert page.evaluate("window.__qaInjected === undefined")
                expect(page.locator("#conversation-title")).to_have_text("Local Dashboard Review")
                page.reload()
                expect(page.locator(".message.assistant")).to_contain_text("Local AI transport test succeeded.")
                checks.append("memory endpoint/modal, new chat, real chat handler and reload persistence (stubbed AI transport)")
                # Server error states through existing frontend handlers.
                page.route("**/api/tasks?*", lambda route: route.fulfill(status=503, json={"error": "QA task service unavailable"}))
                page.reload()
                expect(page.locator("#task-status")).to_contain_text("QA task service unavailable")
                page.unroute("**/api/tasks?*")
                page.locator("#task-status").get_by_role("button", name="Retry", exact=True).click()
                if page.locator("#app").get_attribute("data-task-panel") == "closed":
                    page.locator("#restore-tasks").click()
                page.locator('[data-task-view="upcoming"]').click()
                expect(page.locator(".task-title", has_text="Draft launch")).to_be_visible()
                checks.append("task error state and recovery")
                page.locator("#collapse-tasks").click()
                expect(page.locator("#task-dashboard")).not_to_be_visible()
                for width, height in [(1024, 768), (941, 900), (940, 900), (768, 1024), (390, 844), (360, 780)]:
                    page.set_viewport_size({"width": width, "height": height})
                    if width <= 940:
                        if width == 390:
                            gesture_states = page.evaluate("""() => {
                              const app = document.getElementById("app");
                              const sidebar = document.getElementById("sidebar");
                              const fire = (type, x, y, target = document.elementFromPoint(x, y)) => {
                                const event = new PointerEvent(type, {
                                  bubbles: true, cancelable: true, pointerId: 31,
                                  pointerType: "touch", isPrimary: true,
                                  clientX: x, clientY: y, button: 0,
                                  buttons: type === "pointerdown" ? 1 : 0,
                                });
                                target.dispatchEvent(event);
                                return event.defaultPrevented;
                              };
                              const swipe = (start, end, target) => {
                                const prevented = fire("pointerdown", ...start, target);
                                fire("pointerup", ...end, target || document.elementFromPoint(...end));
                                return prevented;
                              };
                              swipe([30, 200], [120, 203]);
                              const openedFromInset = app.dataset.sidebar;
                              document.getElementById("mobile-menu-toggle").click();
                              swipe([30, 200], [32, 300]);
                              const vertical = app.dataset.sidebar;
                              fire("pointerdown", 30, 200);
                              fire("pointercancel", 30, 200);
                              const cancelled = app.dataset.sidebar;
                              const openPrevented = swipe([30, 200], [110, 203]);
                              const opened = app.dataset.sidebar;
                              const newChat = document.getElementById("new-chat");
                              const button = newChat.getBoundingClientRect();
                              const interactivePrevented = swipe(
                                [button.x + button.width / 2, button.y + button.height / 2],
                                [button.x + button.width / 2 - 100, button.y + button.height / 2],
                                newChat,
                              );
                              const afterInteractive = app.dataset.sidebar;
                              const search = document.getElementById("search");
                              const searchBounds = search.getBoundingClientRect();
                              swipe(
                                [searchBounds.x + 20, searchBounds.y + searchBounds.height / 2],
                                [searchBounds.x - 80, searchBounds.y + searchBounds.height / 2],
                                search,
                              );
                              const afterInput = app.dataset.sidebar;
                              window.getSelection()?.removeAllRanges();
                              const range = document.createRange();
                              range.selectNodeContents(sidebar.querySelector(".sidebar-brand"));
                              window.getSelection()?.addRange(range);
                              swipe([200, 300], [100, 303], sidebar);
                              const afterSelection = app.dataset.sidebar;
                              window.getSelection()?.removeAllRanges();
                              const bounds = sidebar.getBoundingClientRect();
                              const closeStart = [bounds.left + bounds.width * .65, bounds.top + bounds.height * .65];
                              const closePrevented = swipe(closeStart, [closeStart[0] - 100, closeStart[1] + 3], sidebar);
                              return {
                                openedFromInset, vertical, cancelled, opened, afterInteractive, afterInput, afterSelection,
                                closed: app.dataset.sidebar,
                                closeStart, sidebarBounds: [bounds.left, bounds.top, bounds.right, bounds.bottom],
                                prevented: [openPrevented, interactivePrevented, closePrevented],
                              };
                            }""")
                            assert all(gesture_states[key] == expected for key, expected in {
                                "openedFromInset": "open", "vertical": "closed", "cancelled": "closed",
                                "opened": "open", "afterInteractive": "open", "afterInput": "open",
                                "afterSelection": "open", "closed": "closed",
                            }.items()), gesture_states
                            assert gesture_states["prevented"] == [False, False, False], gesture_states
                            page.locator("#mobile-menu-toggle").click()
                            expect(page.locator("#open-memory")).to_be_visible()
                            page.locator("#open-memory").click()
                            expect(page.locator("#memory-dialog")).to_be_visible()
                            page.keyboard.press("Escape")
                            page.locator("#sidebar-close").click()
                            touch_session = context.new_cdp_session(page)
                            try:
                                touch_session.send("Emulation.setTouchEmulationEnabled", {
                                    "enabled": True,
                                    "configuration": "mobile",
                                })
                                page.evaluate("""() => {
                                  window.__mobileSwipePointerEvents = [];
                                  for (const type of ["pointerdown", "pointerup", "pointercancel"]) {
                                    document.addEventListener(type, event => {
                                      if (event.pointerType === "touch") {
                                        window.__mobileSwipePointerEvents.push(type);
                                      }
                                    }, true);
                                  }
                                }""")
                                surfaces = page.evaluate("""() => ({
                                  thread: getComputedStyle(document.querySelector(".thread")).touchAction,
                                  history: getComputedStyle(document.querySelector(".history")).touchAction,
                                  tasks: getComputedStyle(document.querySelector(".task-list")).touchAction,
                                  upgrade: (() => {
                                    const button = document.querySelector("#app-upgrade");
                                    const label = button.querySelector(".upgrade-mobile-label");
                                    const buttonRect = button.getBoundingClientRect();
                                    const labelRect = label.getBoundingClientRect();
                                    return {
                                      display: getComputedStyle(button).display,
                                      alignItems: getComputedStyle(button).alignItems,
                                      justifyContent: getComputedStyle(button).justifyContent,
                                      radius: getComputedStyle(button).borderRadius,
                                      decoration: getComputedStyle(button).textDecorationLine,
                                      verticalOffset: Math.abs(
                                        (buttonRect.top + buttonRect.height / 2)
                                        - (labelRect.top + labelRect.height / 2)
                                      ),
                                    };
                                  })(),
                                })""")
                                assert surfaces["thread"] == "pan-y pinch-zoom", surfaces
                                assert surfaces["history"] == "pan-y pinch-zoom", surfaces
                                assert surfaces["tasks"] == "pan-y pinch-zoom", surfaces
                                expect(page.locator("#app-upgrade")).to_be_visible()
                                assert surfaces["upgrade"]["display"] == "flex", surfaces
                                assert surfaces["upgrade"]["alignItems"] == "center", surfaces
                                assert surfaces["upgrade"]["justifyContent"] == "center", surfaces
                                assert surfaces["upgrade"]["decoration"] == "none", surfaces
                                assert surfaces["upgrade"]["verticalOffset"] <= 1, surfaces

                                dispatch_touch_swipe(touch_session, (30, 200), (120, 203))
                                expect(page.locator("#app")).to_have_attribute("data-sidebar", "open")
                                history_item = page.locator("#sidebar .history-item").first
                                expect(history_item).to_be_visible()
                                page.wait_for_timeout(220)
                                item_bounds = history_item.bounding_box()
                                assert item_bounds, "Conversation row was not visible after opening the sidebar."
                                close_start = (
                                    item_bounds["x"] + item_bounds["width"] * .65,
                                    item_bounds["y"] + item_bounds["height"] / 2,
                                )
                                dispatch_touch_swipe(
                                    touch_session,
                                    close_start,
                                    (close_start[0] - 100, close_start[1] + 2),
                                )
                                expect(page.locator("#app")).to_have_attribute("data-sidebar", "closed")
                                touch_events = page.evaluate("window.__mobileSwipePointerEvents")
                                assert touch_events.count("pointerdown") == 2, touch_events
                                assert touch_events.count("pointerup") == 2, touch_events
                                assert "pointercancel" not in touch_events, touch_events
                                checks.append(
                                    "CDP-delivered mobile touch swipes open/close the sidebar with vertical scrolling preserved"
                                )
                            finally:
                                touch_session.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
                                touch_session.detach()
                                page.evaluate("window.getSelection()?.removeAllRanges()")
                        page.locator("#show-tasks-view").click()
                        expect(page.locator("#task-dashboard")).to_be_visible()
                        assert page.locator("#app").get_attribute("data-task-panel") == "closed"
                        if width == 360:
                            page.locator("#task-search").fill("launch")
                            expect(page.locator(".task-title", has_text="Draft launch")).to_be_visible()
                            page.locator("#task-search").fill("")
                            page.locator("#create-task").click()
                            expect(page.locator("#task-editor")).to_be_visible()
                            editor = page.locator("#task-editor").bounding_box()
                            assert editor["x"] >= 0 and editor["x"] + editor["width"] <= width
                            page.locator("#cancel-task").click()
                            page.screenshot(path=str(output / "mobile-tasks-360.png"))
                        page.locator("#show-chat-view").click()
                        expect(page.locator("#composer-input")).to_be_visible()
                        if width == 390:
                            selection_state = page.evaluate("""() => {
                              const reply = [...document.querySelectorAll(".message.assistant")]
                                .find(message => message.textContent.includes("Formatting check"));
                              const paragraph = [...(reply?.querySelectorAll("p") || [])]
                                .find(item => item.textContent.includes("bold phrase"));
                              if (!paragraph) throw Error("Formatted assistant paragraph missing");
                              const range = document.createRange();
                              range.selectNodeContents(paragraph);
                              const selection = window.getSelection();
                              selection.removeAllRanges();
                              selection.addRange(range);
                              const state = {
                                text: selection.toString(),
                                userSelect: getComputedStyle(reply).userSelect,
                                webkitUserSelect: getComputedStyle(reply).webkitUserSelect,
                              };
                              selection.removeAllRanges();
                              return state;
                            }""")
                            assert "bold phrase" in selection_state["text"]
                            assert selection_state["userSelect"] == "text", selection_state
                            assert selection_state["webkitUserSelect"] == "text", selection_state
                            page.locator("#composer-input").fill("Mobile keyboard check")
                            page.set_viewport_size({"width": width, "height": 420})
                            page.wait_for_timeout(100)
                            composer = page.locator(".composer").bounding_box()
                            assert composer["y"] + composer["height"] <= 421, composer
                            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                            page.locator("#composer-input").fill("")
                            page.set_viewport_size({"width": width, "height": height})
                            page.locator("#mobile-menu-toggle").click()
                            page.locator("#new-chat").click()
                            visual_state = page.evaluate("""() => {
                              const hero = document.querySelector(".hero");
                              const orb = hero.querySelector(".orb");
                              const composer = document.querySelector(".composer");
                              const input = document.getElementById("composer-input");
                              const send = document.getElementById("send");
                              const upgrade = document.getElementById("app-upgrade");
                              const wasHidden = upgrade.hidden;
                              upgrade.hidden = false;
                              const upgradeStyle = getComputedStyle(upgrade);
                              const upgradeHeight = upgrade.getBoundingClientRect().height;
                              upgrade.hidden = wasHidden;
                              return {
                                heroOverflow: getComputedStyle(hero).overflow,
                                orbVisible: getComputedStyle(orb).display !== "none",
                                composerHeight: composer.getBoundingClientRect().height,
                                inputHeight: input.getBoundingClientRect().height,
                                sendHeight: send.getBoundingClientRect().height,
                                desktopUpgrade: getComputedStyle(upgrade.querySelector(".upgrade-desktop-label")).display,
                                mobileUpgrade: getComputedStyle(upgrade.querySelector(".upgrade-mobile-label")).display,
                                mobileUpgradeText: upgrade.querySelector(".upgrade-mobile-label").textContent.trim(),
                                upgradeRadius: upgradeStyle.borderTopLeftRadius,
                                upgradeHeight,
                                upgradeTextDecoration: upgradeStyle.textDecorationLine,
                              };
                            }""")
                            assert visual_state["heroOverflow"] == "visible", visual_state
                            assert visual_state["orbVisible"], visual_state
                            assert visual_state["composerHeight"] <= 52, visual_state
                            assert visual_state["inputHeight"] <= 38, visual_state
                            assert visual_state["sendHeight"] <= 38, visual_state
                            assert visual_state["desktopUpgrade"] == "none", visual_state
                            assert visual_state["mobileUpgrade"] == "block", visual_state
                            assert visual_state["mobileUpgradeText"] == "Get Pro", visual_state
                            assert visual_state["upgradeRadius"] == "999px", visual_state
                            assert visual_state["upgradeHeight"] <= 36, visual_state
                            assert visual_state["upgradeTextDecoration"] == "none", visual_state
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.screenshot(path=str(output / f"viewport-{width}.png"))
                checks.append("360/390px mobile gestures, task/chat, memory, keyboard and task-editor interactions; 768px tablet; 941/1024px layout and overflow")
                page.set_viewport_size({"width": 1440, "height": 900})
                page.locator("#restore-tasks").click()
                if page.locator("#app").get_attribute("data-sidebar") == "closed":
                    page.locator("#toggle-sidebar").click()
                page.locator("#collapse-tasks").click()
                expect(page.locator("#task-dashboard")).not_to_be_visible()
                page.locator("#open-settings").click()
                expect(page.locator("#settings-app")).to_be_visible()
                expect(page.locator("#settings-page-title")).to_have_text("Settings")
                expect(page.locator("#password-form")).to_have_count(0)
                expect(page.locator("body")).not_to_contain_text("Ennoic will confirm cancellation with your payment provider before deletion")
                page.locator('.settings-nav-item[data-section="profile"]').click()
                expect(page.locator(".profile-email")).to_have_text(user["email"])
                page.locator('.settings-nav-item[data-section="account"]').click()
                expect(page.locator("#account-card-title")).to_be_visible()
                page.locator("#delete-account").click()
                delete_message = page.locator("#ennoic-confirmation-message")
                expect(delete_message).to_contain_text("permanent deletion")
                expect(delete_message).to_contain_text("30 days")
                expect(delete_message).to_contain_text("payment-provider subscription")
                pro_delete_copy = page.evaluate("EnnoicI18n.translate('en', 'deleteAccountProConfirm')")
                assert all(text in pro_delete_copy for text in ("payment provider", "cancel", "30 days", "permanent", "refund"))
                page.locator("[data-confirmation-cancel]").click()
                page.locator("#settings-nickname").fill("Dashboard Friend")
                page.locator("#nickname-form button").click()
                expect(page.locator("#nickname-feedback")).to_have_text("Nickname saved.")
                page.go_back()
                expect(page.locator("#task-dashboard")).not_to_be_visible()
                assert page.locator("#app").get_attribute("data-task-panel") == "closed"
                page.locator("#restore-tasks").click()
                expect(page.locator("#open-settings")).to_have_text("Dashboard Friend")
                expect(page.locator(".dashboard-avatar")).to_have_text("D")
                expect(page.locator("#greeting")).to_contain_text("Dashboard Friend")
                page.evaluate("""() => {
                  window.__qaLocalHour = 4;
                  Date.prototype.getHours = function() { return window.__qaLocalHour; };
                }""")
                for hour, greeting in [
                    (4, "Up late, Dashboard Friend?"),
                    (5, "Good morning, Dashboard Friend."),
                    (12, "Good afternoon, Dashboard Friend."),
                    (17, "Good evening, Dashboard Friend."),
                    (21, "Up late, Dashboard Friend?"),
                ]:
                    page.evaluate("(value) => { window.__qaLocalHour = value; }", hour)
                    page.locator("#new-chat").click()
                    expect(page.locator("#greeting")).to_have_text(greeting)
                page.evaluate("Date.prototype.getHours = window.__qaNativeGetHours")
                checks.append("settings navigation")
                # Deliver an intentionally stale startup history after a real
                # chat reply has arrived. It must preserve the new conversation.
                delayed = context.new_page()
                delayed.on("pageerror", lambda error: errors.append(str(error)))
                held_history = []
                delayed.route("**/api/conversations", lambda route: held_history.append(route)
                              if route.request.method == "GET" else route.continue_())
                delayed.goto(origin + "/app")
                delayed.locator("#new-chat").click()
                delayed.locator("#composer-input").fill("Slow history regression check")
                delayed.locator("#send").click()
                expect(delayed.locator(".message.assistant")).to_contain_text("Local AI transport test succeeded.")
                assert held_history
                with delayed.expect_response(lambda response: response.url.endswith("/api/conversations") and response.request.method == "GET") as response:
                    held_history[0].fulfill(json={"conversations": [], "has_more": False, "history_limit": 10})
                response.value.finished()
                expect(delayed.locator("#conversation-title")).to_have_text("Local Dashboard Review")
                expect(delayed.locator(".message.assistant")).to_contain_text("Local AI transport test succeeded.")
                delayed.close()
                checks.append("late startup history preserves a newly submitted conversation and reply")
                assert not errors, errors
                browser.close()
            result = {"checks": checks, "page_errors": errors, "ai_transport": "stubbed; no external requests"}
            (output / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            print(json.dumps(result, indent=2))
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
