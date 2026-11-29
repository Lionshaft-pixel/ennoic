# Flexible memories and one-time nickname onboarding

Implemented for the existing `vibecoded` application on 29 November 2026.

## Behavior

- The memory dialog is a list of independent natural-language notes with Add,
  Edit, Save, Cancel, and Delete. No person, date, or category is required.
  Text is persisted without AI rewriting in the manual editor, apart from
  anchoring supported relative date phrases. Each note allows 15,000 characters.
- Chat memory classification preserves full facts and uses the same note store.
  Explicit “Remember …” requests save memories; “Remind me …” continues through
  the existing task flow and its duplicate confirmation. Exact note duplicates
  return the existing record; explicit corrections target one owned record.
- Manual creation, chat creation, and edits resolve common English relative dates
  (`today`, `tomorrow`, `yesterday`, `in N days`, `next Monday`, etc.) against the
  browser's validated IANA timezone. Chat classification also receives that local
  calendar date for other date expressions. Missing/invalid timezone uses UTC.
- Both chat classifiers and answers receive a bounded current memory snapshot,
  prioritized by query-word overlap and recency. Large notes can be excerpted for
  retrieval; the saved content remains intact. Edits/deletions affect later chats.
- Existing Free/Pro capacity settings remain authoritative. New-note counting and
  duplicate checks are serialized per account on PostgreSQL and through SQLite's
  writer reservation. Editing remains possible when capacity is full.

## Nickname lifecycle

Only newly created email or Google accounts receive a pending onboarding flag.
Email users first verify their email and sign in; Google signup retains the
existing verified-identity checks. The authenticated welcome page consumes the
flag atomically when displayed, **once per account**, even if the user skips,
refreshes, closes the page, or signs in later without choosing a nickname.

Nicknames are saved server-side, support international names, and use a trimmed,
NFC-normalized limit of 1–30 characters without control characters. Templates
escape nicknames and JavaScript uses text content. The greeting and avatars use
the nickname; no email prefix is used as a fallback display name. Account email
remains visible as the account identifier. Existing users choose a nickname in
Settings; they receive no new access barrier or repeated signup prompt.

The integrated welcome retains the prototype's horizon, color transition, arrival
screen, desktop/mobile layout, and reduced-motion support. Save failures allow
retry; Skip continues without a name. Installed-app launch and checkout return
destinations are retained.

## Migration

`account_store.initialize()` performs a transactional, additive, repeatable schema
upgrade using the repository's existing SQLite/PostgreSQL migration pattern:

- Add `users.nickname` and `users.nickname_pending`; existing accounts default to
  an empty nickname and no pending prompt.
- Add `memories.content`. Backfill only NULL content from all nonempty old fields,
  separated with ` · `. IDs, owner IDs, timestamps, and original structured fields
  remain intact. Already-edited content is not overwritten on restart.
- Replace the old person/topic unique index with an account/created-time index.
  Note duplicate checks use full content inside the account write transaction.
- PostgreSQL initialization takes a transaction-scoped advisory lock so multiple
  application workers cannot race the schema upgrade.

Old relative dates are preserved as written: the original creator's local date
and timezone cannot safely be reconstructed. Legacy import/helpers remain
compatible and populate both representations.

The production schema was copied to disposable **schema-only** Neon branches;
synthetic old-format account/memory rows were inserted before upgrading. Tests
verified preservation, unassigned ownership, repeat initialization, new-note CRUD,
limits/duplicates, account isolation, Unicode names, and one-time verified signup
state. No production user data was copied or changed by these tests. QA branches
and temporary connection files were removed after verification.

`templates/dashboard_implement.html` and `templates/nickname_implement.html` were
removed after checking design integration and removing the obsolete QA-only
prototype route. No active routes or tests depend on either prototype.

## Validation

- Python: full 155-test suite passed; focused memory/dashboard regressions rerun
  after final refinements.
- JavaScript: all 50 tests passed.
- Real Chromium: new onboarding/memory checks at 1440px and 390px; signup save,
  skip, failed-save retry, returning login, settings edits, Unicode greeting,
  note add/edit/cancel/delete/reload, date resolution, and safe literal markup.
- Motion checks sample the rendered entrance transform, progressive heading
  characters, delayed form activation, and continuous lavender palette changes
  on desktop and mobile, including an OS reduced-motion preference. The welcome
  plays the full prototype sequence by default; its explicit **Skip animation**
  control immediately reveals the form and disables motion for that visit.
- Existing dashboard smoke: all task/cache/count/search/CRUD, sidebar hover/resize,
  conversation/title races, settings, error recovery, and 390–1440px layouts passed.
- Existing PWA and Android Back browser checks passed without page errors.
- Live Groq with synthetic notes in isolated SQLite: three independent memories,
  exact Gino birthday wording, local “tomorrow,” preference retrieval, and removal
  of only the requested preference passed.
- Production release verification checks Render's exact commit deployment status,
  served asset bytes, health/readiness, guest page privacy, and auth boundaries.

Browser screenshots/results and test logs are in ignored `instance/` QA folders.
Google identity exchange is mocked in automated tests; physical iOS/Android and
real Google consent were not exercised. Manual date parsing covers the documented
common phrases; complex or ambiguous expressions should use chat or an explicit
date. Retrieval is bounded lexical prioritization, not a semantic-search index.

## Try signup locally without production accounts

Run `python scripts/preview_dashboard.py`, then open
`http://127.0.0.1:5000/preview`.

- **Replay nickname onboarding** opens the welcome screen using the local demo
  account. It can be repeated immediately without deleting an account.
- **Try full email signup** uses the real signup and verification handlers with
  a test address such as `trial@example.com`. Open `/preview/inbox` to follow the
  locally captured verification link, then sign in and choose a nickname.
- These accounts exist only in `instance/dashboard-preview/preview.sqlite3`.
  There is no production account or real email, and no need for the production
  30-day deletion process. Use another test address for another complete signup.

The local inbox and replay endpoints are registered only by the preview launcher;
they are unavailable in the production application. Chat still uses Groq when
configured. Inbox messages last for the current preview-server process.
