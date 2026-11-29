# Dashboard performance, reliability and interaction polish

## Task state and counters

The dashboard loads `/api/tasks?view=all` into one in-memory, account-local state
module (`static/task-state.js`). All five filters, search and counters use that
snapshot and the same date/status predicates. Search includes title, notes and
project; counters reflect the current search. The existing deadline/creation
ordering and parent/subtask relationships are retained. No task snapshot is
saved to browser storage or added to the service-worker cache.

Filter switching and typing a search perform no task requests. A real browser
checks measured 21 filter switches in **14.4–16.4 ms total**, with **zero task requests**.
This is a local cached-render sample, not a production network benchmark.

Successful manual edits, status changes, deletions, duplicate confirmations and
AI replies re-fetch the authoritative snapshot. A version guard drops responses
that started before a mutation, and concurrent refreshes coalesce. Failed refreshes
retain usable cached data and show a retry control. Visible pages revalidate at
60 seconds, on focus/return when stale, and at midnight. Local calendar dates
are recomputed on return; backwards clock changes invalidate freshness too.

Date-only deadlines use the viewer's local calendar, rather than UTC conversion
of a date string. The browser sends its IANA timezone for matching backend views
and AI date interpretation. Invalid/missing timezone headers fall back to UTC.
`tzdata` supplies this data on Windows. Midnight scheduling uses the next local
calendar day, including daylight-saving changes.

## AI failure investigation and diagnostics

The reported reference `1f99638b52b5` identified `HTTPError` at the original
`models.ask_cloud_model` HTTP-status check. This establishes an HTTP rejection
in the Groq completion request, before a successful task mutation. The supplied
record did **not** retain HTTP status, provider code or provider response; the
historical provider response was unavailable. Therefore the exact historical
subcause (for example rate limiting versus a rejected generated tool call)
cannot be established honestly from that record.

The exact input was exercised against the live provider. Original prompt-only
classification succeeded on repeated attempts too, so a historical tool-call or
rate-limit cause is **not claimed**. With the new path, the real local dashboard
created **Wish happy birthday to Gino**, due **2026-12-02**, and a subsequent live
request correctly entered the duplicate-confirmation flow.

Task and memory classifiers now request Groq's JSON-object response format,
include explicit intent-only/no-tools instructions, and validate returned JSON
before database actions. Memory fields also receive shape/type validation.
This fixes the verified reliance on prompt-only structured output without
introducing a speculative retry loop or executing provider tools. Reference:
[Groq structured outputs](https://console.groq.com/docs/structured-outputs),
[Groq API reference](https://console.groq.com/docs/api-reference).

HTTP failures now retain only status, an allow-listed code/category, purpose and
a validated provider request ID. Application logs correlate these with the
existing hashed request reference; the response shows that reference to the user.
Existing Discord failure notifications include the safe status/category/code.
Credentials, prompts, raw response bodies and failed generations are excluded.
Provider errors leave task/memory state unchanged and release the AI reservation.
Timeout, connection, provider 4xx/5xx, rate-limit and invalid/truncated-JSON cases
are distinguishable. A provider failure remains an error, never a claimed success.

## Memory editing and conversation titles

Memory rows have direct Edit/Save/Cancel/Delete controls, confirmation and error
feedback. Account-scoped PATCH/DELETE handlers use the existing memory IDs and
ownership checks. All three existing fields are editable; the details field is
free text. No schema migration or LLM reinterpretation is needed to preserve an
edited detail. Case-insensitive duplicate conflicts are rejected without changing
either record. Edits do not consume memory capacity or AI requests.

Normal AI chat now receives a bounded current-memory snapshot even in a fresh
conversation. This is necessary for UI edits/deletions to take effect without a
preceding chat-based memory confirmation. A live test edits a preference and
verifies that a new AI conversation uses it.

After the first successful turn of a new, unrenamed conversation, the response
contains a short-lived, signed title-request token. The browser requests a title
separately; rendering/sending is not held for it. One small JSON title completion
uses only the first exchange, aiming for 3–6 words. Existing manually named
conversations are preserved. Failure retains an eight-word fallback subject.

The existing creation/update timestamps provide a conditional-write version:
claiming the token consumes its one attempt; a manual rename (including a rename
to the same text), deletion or newer turn invalidates a late title write. Both
the token and database operations are scoped to the authenticated user. A second
turn can intentionally make a pending title fall back rather than overwrite
newer work. The UI also guards against late results after local manual renaming.
No queue, new table or schema migration is introduced. A live title example was
**Birthday Reminder Task**.

## Visual and navigation details

Repeated AI-message rings are removed; the welcome orb remains. Long history
titles fade only when overflowing, have full native title tooltips, and update
their overflow state as the sidebar resizes. Desktop fine-pointer hover opens
a temporary overlay with a 280 ms leave delay; focus inside it keeps controls
usable. Clicking still pins open/closes explicitly. Sidebar resizing supports
pointer dragging, arrow keys and Home/End, with a safe width at tablet boundaries.
Touch/mobile controls and Android Back behavior remain in place. Memory is also
available in the mobile conversation drawer and suspends the Android watcher
while its native dialog is open.

## Verification

- Full Python suite: **145 passed** before the final two regression cases were
  added; focused polish suite: **12 passed**, including both new cases. Existing
  auth, subscription, task, memory, duplicate, usage and account tests passed.
- JavaScript suite: **50 passed**, including snapshot reuse, all counters,
  date rollover, stale-response rejection, expiry, clock changes and recovery.
- Expanded dashboard browser suite passed: real handlers/storage, counters,
  zero-request switching, search, CRUD, subtasks, memory editing/persistence,
  titles, hover/no layout shift, pinning, resizing and 390–1440px viewports.
- PWA and Android Back browser suites passed with no uncaught page errors.
  The PWA harness now waits for completed navigation before checking its
  controllers and bounds renderer processes for this low-memory Windows host.
  Earlier overlapping runs hit a host memory limit; sequential reruns passed.
- A **schema-only Neon branch** passed PostgreSQL memory ownership/edit/delete,
  title conditional writes/manual-rename protection and task cascade checks.
  It was deleted after verification. Production data was neither copied nor
  modified by the database tests.
- Live Groq checks used only the isolated local preview account/database.
  Repeatable automated suites stub AI transport. Physical Android/iOS runtime
  checks remain outside browser emulation.

Browser screenshots/results are under ignored `instance/dashboard-qa/`. The
existing local preview launcher still works. Production verification is performed
after pushing `vibecoded`: Render's exact-commit deployment status, source-asset
matching, repeated health/readiness and anonymous-access boundaries.
