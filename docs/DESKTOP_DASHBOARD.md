# Desktop dashboard integration

The production template now uses Claude's desktop presentation through
`static/dashboard-desktop.css`. The new styles apply at 941px and above; the
existing mobile CSS, viewport/keyboard logic, navigation and PWA assets remain
in place. The desktop sidebar is 264px (220px on smaller desktop widths), with
chat in the middle and a resizable task panel on the right. Existing panel-size
preferences are respected. New installations start at a 37.5% task-panel width.

## What is connected

`templates/index.html` retains its original element IDs, Flask user/plan/CSRF
integrations, task editor, navigation and subscription controls. The existing
`static/script.js` still owns chat, account-scoped conversation persistence,
history/search/rename/pin/delete, tasks, projects, subtasks, deadlines,
priorities, task filtering/search, confirmations, loading and errors. Desktop
resizing now measures from the right, including keyboard support. New-chat
creation keeps the desktop sidebar open. Modal Escape no longer collapses the
sidebar behind the dialog. The old `?demo` simulated chat path was removed.
An additional browser regression check found and fixed a startup race: a late
conversation-history response can no longer erase a newly submitted conversation
or its reply.

The prototype's hardcoded tasks, conversations, account, memories and simulated
AI are not imported. Memory reads `/api/account/memories`, with empty, loading,
failure and retry states. Remember/forget operations continue through the
existing chat handler. Task-list Markdown emitted by the existing task handler
is presented as embedded cards on desktop. Cards represent saved reply content;
the task panel/editor remains the place to manage current task state.

Settings/profile and billing management retain their existing routes. Free/Pro
visibility still comes from the existing entitlement loader. Ennoic's wordmark
remains in its existing brand font; desktop body text uses Inter. New memory
labels are translated into the app's existing English, Spanish and French.

No backend route, API contract, database schema, authentication protection,
Android wrapper, service-worker policy or deployment configuration was changed
for this integration. The pre-existing `app.py` edit was left intact.

## Local review

From the repository root, with the requirements installed:

```powershell
python scripts/preview_dashboard.py
```

Open <http://127.0.0.1:5000/app> and sign in with:

- Email: `preview@example.com`
- Password: `ennoic-local-preview-2026`

The launcher creates a verified local account and sample tasks, a conversation,
and a memory in the ignored `instance/dashboard-preview/preview.sqlite3`.
Select **Plan the launch week** to inspect a populated conversation. The normal
app handlers are used, including real AI requests when a Groq key is available.
Only `GROQ_API_KEY` and `GROQ_MODEL` are read from the environment/`.env`;
production database, OAuth, email, payment and notification settings are excluded.
Without a Groq key, manual tasks and saved-data review work, and chat reports the
existing provider configuration error. Sample data is seeded once; edits persist.

After signing in, open <http://127.0.0.1:5000/preview/old> in another tab to
compare the previous dashboard against the same local account and data. This
launcher alone provides comparison routes. It loads the original HTML and JS
from Git commit `662ee87f5e94378ebc487821e4ed5291b66b1f7d`; the old styles remain
unchanged in the working tree. These routes are absent from `python app.py`.
The preview server binds only to localhost. Stop it with Ctrl+C.

For ordinary development with your own configured local account and environment,
`python app.py` still works. Production deployment has not been performed.

## Validation

- Python application suite: **135 passed** using isolated SQLite, without `.env`.
- Node JavaScript suite: **45 passed**.
- `python scripts/dashboard_browser_smoke.py`: passed in real headless Edge with
  temporary SQLite data and CSP enabled. Covers sign-in, conversation switching,
  creation/persistence/rename/pin/delete, task and project search, subtasks,
  manual task create/edit/complete/delete, confirmations, memory viewing,
  keyboard/pointer resizing, collapse/restore, task errors/recovery and settings.
  Tests 1440px desktop and 1024/941/940/768/390px viewports without horizontal
  overflow. No uncaught page JavaScript errors.
- `python scripts/pwa_browser_smoke.py`: passed, including cache privacy, offline
  recovery, authentication, logout, account-deletion confirmation and installed
  app behavior. An initial run failed at a sign-out assertion; a standalone
  rerun passed the complete script without changing application auth logic.
- `python scripts/android_back_browser_smoke.py`: passed; trusted Chromium
  CloseWatcher with modeled Android bridge, no uncaught page errors.
- JavaScript syntax and Git whitespace checks passed.
- Live Groq checks through the local preview UI passed for chat, task creation,
  deadline/priority editing, completion, and person/object/time memory creation
  and deletion. A task-deletion request first hit invalid classifier JSON; a retry
  removed the task. All live checks used the isolated preview account/database.

Screenshots and machine-readable dashboard results are generated under ignored
`instance/dashboard-qa/`: `desktop.png`, `prototype.png`, `old-dashboard.png`,
the five responsive screenshots, and `results.json`. The integrated dashboard
and original prototype were visually reviewed at the same 1440 × 900 viewport.
Only the standalone prototype comparison context bypasses CSP, because its
original inline script is not compatible with the production script policy.

## Remaining review

Repeatable browser automation stubs AI transport while exercising real Flask
handlers, CSRF, storage and frontend actions; the separate live checks used Groq.
The existing classifier can produce invalid JSON and require a retry. Memory
still uses the existing person/object/time schema: a live preference-style
statement about a favorite color omitted its value, while the supported
person/keys/time example and forgetting it worked. This underlying memory
model limitation remains; the frontend displays the actual stored fields.
Payment-provider execution and real Google authorization are not exercised by
these local browser runs; existing application tests cover their contracts.
Physical Android keyboard/installation/TWA and iOS Add to Home Screen behavior
still merit a device pass. Desktop presentation deliberately retains always
available task search and the full task editor for existing features.

Keep the work local for visual approval before any deployment.
