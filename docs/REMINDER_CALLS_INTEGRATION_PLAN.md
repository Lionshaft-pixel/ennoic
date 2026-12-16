# Ennoic reminder calls: production integration audit and plan

Audit date: 16 December 2026. Status: planning only; no application changes,
migrations, deployment, credential provisioning or calls were performed for this
audit. First release scope is an ordinary task reminder followed, when eligible,
by an optional native call playing the existing bundled recording. No microphone,
LLM, live conversation, paid speech pipeline or billing changes are proposed.

## Audit scope and reusable components

This is an audit of the local production-facing source and private experiment,
not a verification of the currently deployed Render revision or dashboard
configuration. The current branch is `vibecoded`, HEAD `629110b`, with substantial
pre-existing uncommitted work including authentication, storage, billing and the
call POC. Identify the deployed revision and isolate the integration diff before
implementation; do not release the whole dirty checkout. No production database
or credential contents were inspected.

| Area | Existing evidence | Reuse and gap |
| --- | --- | --- |
| Accounts | `app.py` Account loader and login/logout routes; `account_store.py` users, verified email, `auth_version`, deletion lifecycle | Keep Flask-Login, browser session/CSRF and account IDs. Device authorization needs its own narrowly scoped production lifecycle. |
| Tasks | `task_store.py` CRUD, duplicate proposals and parent/subtasks; `app.py` `/api/tasks`; `task_management.py` conversational operations | Existing writes are account-scoped. Deadlines are strictly `YYYY-MM-DD`; status is open/completed. No persisted reminder time, acknowledgement, postponement interval or reminder revision exists. |
| Time zones | `calendar_context.py` reads `X-Ennoic-Timezone` for date views | Useful for interactive views, but a scheduler has no request header. Persist a validated IANA zone and scheduling policy. |
| Database | `database.py` SQLite/PostgreSQL adapter and pooled PostgreSQL; account-level write locking in `account_store.py` | Reuse connections and transactions. New durable tables, indexes, versioned migrations and PostgreSQL concurrency tests are needed. SQLite `BEGIN IMMEDIATE` becomes ordinary `BEGIN` on PostgreSQL and is not a substitute for row locking. |
| Notifications | `discord_notifications.py` bounded in-memory queue; `static/pwa/service-worker.js` public offline cache | Discord is best-effort operational reporting, not user reminders. The service worker has no push/notification handlers. Neither provides a durable reminder service. |
| Settings | `templates/settings.html`, `static/settings.js`, existing authenticated settings route | Add a gated Reminders section and server-backed preferences. LocalStorage must not be authoritative for call consent or schedules. |
| Android | `android/calls-poc/java/com/ennoic/app/calls/` and `prepare.cjs` | Reuse self-managed Telecom, CallStyle controls, foreground call service, encrypted installation state, signed/expiring invitations, local deduplication, ringtone lifecycle and offline WAV. Current generated base targets API 36. |
| Private backend | `call_poc.py`, `staging/call_poc/` | Reuse protocol ideas and tests. Current module intentionally blocks the production host and PostgreSQL, uses a fixed test email and manual invitation endpoint, and has no task association. Preserve its guards. |
| Deployment | `render.yaml` declares a free web service, one Gunicorn worker/four threads, no reminder worker or cron service | Add an independent, durable scheduling runner. A daemon inside the web process is insufficient. Actual hosting settings remain to be verified. |
| Billing | `entitlements.py`, existing payment integrations | Preserve current $4.99/INR179 pricing, entitlements and payment flows. Reminder call safety counters are separate from AI usage; no unlimited-call product promise. |

The POC has owner-reported background and locked-device delivery, Answer/audio,
Decline, and notification-body/Home ringtone continuity on Android 12. Volume
Down, DND and revocation still need their targeted physical checks. This evidence
does not establish Android 14+ compatibility or delivery reliability under Doze.
The documented Back/OAuth issue remains outside this integration.

## Proposed reminder and escalation behavior

Use deterministic application policy, not an AI tool, to decide whether to call.

1. A verified Ennoic user explicitly configures reminders and separately opts in
   to calls, pairs an Android device with that same account and grants the needed
   notification permission. Existing tasks are not silently enrolled in calls.
2. Persist a reminder cycle for an eligible task revision. At its configured time,
   create an in-app reminder and send an ordinary task notification to the paired
   Android device. Keep ordinary reminders on their own non-call channel.
3. Record provider acceptance separately from the device's successful notification
   posting receipt. Neither means the person read it. For the initial release,
   require a current-cycle device posting receipt before considering escalation;
   missing delivery evidence leaves the ordinary reminder pending, with no call.
4. The earliest call consideration is the later of the task's overdue boundary
   and `notification_posted_at + escalation_delay`. A proposed initial delay is
   30 minutes, configurable within server-enforced bounds. Starting the delay
   from the receipt avoids a delayed notification causing an immediate call.
5. Recheck task ownership, revision, overdue status, acknowledgement, snooze,
   schedules, consent, device binding, permissions and all limits at dispatch.
   Reserve one invitation transactionally before contacting FCM.
6. The device validates the signature, expiry, account/device binding and local
   permissions, then obtains fresh server authorization before ringing. Answer
   requires another authorization check before playing the bundled recording.
   Late, cancelled, offline/unverifiable or unsupported invitations fail closed.
7. Answer, Decline, timeout and playback completion are separate idempotent events.
   An authorized Answer acknowledges this reminder cycle; it never completes the
   task. Decline consumes the call allowance for that cycle and does not trigger
   another automatic call. No task mutation occurs through the call in v1.

Acknowledgement must be explicit and account-wide: a `Got it` action or opening
the specific reminder through its action acknowledges that cycle. Merely
receiving/dismissing a notification, browsing the task list or opening Ennoic does
not imply acknowledgement. `Remind later` suppresses the current escalation and
creates a future reminder cycle after the selected interval. Completing, deleting,
moving the deadline or clearing reminder enrollment cancels pending work. Any
rearming after reopening or rescheduling is explicit; changing a task must not
reset its safety allowance automatically.

Preserve existing date-only task behavior: a task due on a calendar date becomes
overdue at the start of the following local day, as the existing list semantics
imply. Configure its ordinary reminder time separately, for example 18:00 on the
due date; do not reinterpret the stored date as an arbitrary exact deadline.
Quiet hours can therefore move escalation to the next allowed period. Exact-time
deadlines can be a later additive feature.

Use account IANA time zones, UTC execution timestamps, minute-level schedules,
weekday-aware quiet/busy intervals and a temporary `Busy until` override. Handle
cross-midnight intervals and DST explicitly; choose one occurrence for ambiguous
times and the next valid time for nonexistent local times, with no duplicate
cycle. Confirm automatic device-zone changes with the user rather than silently
moving an established account schedule. Unknown zones block calling. After quiet
hours or an outage, re-evaluate freshness instead of releasing a backlog burst;
propose a two-hour eligibility window after the planned escalation for v1.

## Settings, rollout controls and account isolation

Add a gated Ennoic Settings > Reminders section showing normal-reminder status,
separate call consent, a user master call switch, delay, quiet/busy hours, time
zone, chosen Android device, permission status and a clear disabled reason.
Turning calls off keeps ordinary reminders available. Add an immediate native
off action as well, including when the browser/backend is unreachable.

The server evaluates all of these gates independently:

- Hard deployment feature flag, default OFF; a database-backed runtime mode
  `off`, `shadow` or `owner_pilot`, also default OFF.
- Explicit immutable-account-ID pilot allowlist. Regular users cannot reveal,
  opt in to or reach call functionality just by editing JavaScript or requests.
- Current user consent/version, master switch, active account, matching device
  registration generation, verified identity and current `auth_version`.
- Fresh task/reminder eligibility, device capability and durable limits.

The runtime operator kill switch must be checked by dispatch, pre-ring and Answer
authorization, not only by the web UI or worker startup. Turning it off cancels
pending invitations. Keep a separate normal-reminder gate so a call rollback does
not break reminders. Hide settings from regular users until a later rollout is
approved. Turning a flag back on must not rearm old cycles automatically.

Pair against the existing real-account login/CSRF flow using a short-lived,
single-use approval challenge and installation-held claim secret. The server
derives the owner from the authenticated session, never a submitted email/user
ID. Initially retain the proven explicit pairing ceremony; do not depend on a
new TWA JavaScript bridge, Firebase Auth or the browser sharing cookies with
native code. Production API origins and signing key identities are fixed/trusted,
not an arbitrary URL field. Scope device tokens to reminders/call outcomes, never
task editing, account changes, chat tools or billing. Store token hashes server
side and encrypted FCM tokens under a separate rotatable server encryption key.

Start with one explicitly selected call device per user. Pairing a replacement
revokes the old generation and cancels its pending invitations. Synchronize FCM
token rotation; invalidate rejected/unregistered tokens. Track capability and
permission status, but always recheck locally because server snapshots can be
stale. No automatic failover that could ring a second device after an uncertain
first delivery. Logout, account deletion, password-reset/auth-version changes and
account switching invalidate registrations; retain conservative account-wide
revocation on logout for the first release. Require fresh consent/re-pairing
afterward. No implicit transfer of private-test pairing or consent to production.

PythonAnywhere stays on its disposable SQLite account and `ennoic-test` Firebase
project. It gets no production database access, account export or production
secret. Later provision a separate production Firebase Spark project and keys;
test builds must not accept production invitations and production builds must
reject staging invitations. Keep `com.ennoic.app` and the established release
certificate; validate live Digital Asset Links against that certificate before
any new handoff is introduced. The local `pwa.py` fallback is still the older test
certificate, so confirm the actual deployed override rather than assuming it is
wrong or changing OAuth/Back handling. Keep the POC build available separately;
the production variant must exclude its test launcher and operator endpoint.

## Durable storage and cancellation

Use the existing relational database, adding a small reminder subsystem rather
than Redis/Celery initially. Suggested records are:

| Record | Purpose |
| --- | --- |
| User reminder preferences and blocked intervals | Versioned consent, master switch, IANA zone, delay, quiet/busy schedule and temporary pause. |
| Reminder devices and pairing challenges | Account/installation ownership, generation, scoped credentials, encrypted FCM token, consent and capabilities. |
| Task reminder settings and revision | Enrollment, chosen local reminder time, snooze, explicit rearm and a monotonic revision. |
| Reminder cycles and delivery receipts | One ordinary reminder for a task revision; posting, acknowledgement, cancellation and escalation eligibility. |
| Durable jobs/outbox | Due time, bounded retries, lease owner/expiry, fencing version and unique effect key. |
| Call invitations and attempt ledger | Device/account/task cycle binding, short expiry, reserved/sent/unknown/answered/declined/missed/cancelled state and immutable budget accounting. |
| Runtime control | Immediate operational kill switch, rollout mode and allowlist. |

Use owner-constrained foreign keys/queries and unique keys such as
`(user_id, task_id, revision, channel, escalation_number)`. Index due jobs, active
registrations and recent attempts. Do not count from a process-local limiter or
from invitations that can be deleted to restore budget. Deleting a task cancels
its jobs but retains minimal attempt accounting until retention expires; account
purge removes related personal records according to the existing lifecycle.
Legacy tasks with no owner are never eligible.

Add explicit migrations and a recorded schema version; test application of the
migration twice and rollback of application code against the additive schema.
Do not initialize new tables by visiting an experiment endpoint. Maintain SQLite
support for local tests and exercise PostgreSQL constraints and concurrency
independently against a disposable database before release.

Task mutation and reminder invalidation must commit together in the task store,
covering REST, conversational edits, duplicate-proposal updates, bulk creation,
parent deletion/cascades and future import paths. Serialize competing dispatch,
quota reservation, acknowledgement, preference and task changes with a consistent
per-account lock order. PostgreSQL needs explicit row locks/CAS; SQLite uses its
writer reservation. Never hold a database transaction open while calling FCM.

Recheck immediately before transmission, before ringing and before Answer. Send
signed cancellation on invalidation and stop local UI/audio when received. The
current POC only checks with the server at Answer, so its pre-ring path needs
hardening before it can meet production task-state requirements. Use a bounded
authorization step in an Android-managed lifecycle (for example an expedited
WorkManager job where permitted); measure its latency and fall back to the normal
reminder if the lifecycle or time budget cannot support it. Do not launch an
unmanaged network thread and assume FCM keeps the process alive.

A completed/postponed task cannot pass a subsequent authorization check. However,
there is an unavoidable network race if it changes after an authorization was
issued. Mitigate that with versioned cancellation, short renewable ringing leases
(propose at most five seconds without renewal), and local off handling. Server
off blocks new authorizations immediately; cancellation on an offline device
cannot honestly be guaranteed instantaneous. Stop ringing on lease expiry and
recheck at Answer; no cached offline permission to play. Test and document this
bounded race rather than claiming absolute remote revocation.

Initial pilot policy proposal: one call per cycle, one automatic call per task
unless deliberately rearmed, six reserved attempts per user per rolling 24 hours,
and a 30-minute per-user cooldown. Values are configurable server safety policy,
not Firebase limits or public plan entitlements. Rescheduling does not silently
erase task/user counters. Reject excess work with a reason and next eligibility
time. Add a separate operational throughput ceiling and backlog bounds to protect
the service as user count grows; do not share the POC account's ten-call budget
across all users.

Workers may reclaim abandoned planning jobs after lease expiry. Once an external
send might have happened, keep the same invitation identity and mark uncertainty;
never automatically send a new call to compensate. Durable uniqueness, fencing
and device tombstones prevent duplicate ringing, but do not promise exactly-once
FCM delivery. Count uncertain attempts conservatively. Record safe reason codes
and timestamps, not tokens, credentials, task titles or full payloads.

## Hosting, cost and Android compatibility

Recommend an independently runnable, bounded worker tick using the existing
database, with jobs claimed transactionally. Use a manual runner for local/test
validation first; choose a production scheduler only after hosting and budget
review. Render's free web plan sleeps after idle periods and loses local files,
so neither a web-process thread nor SQLite on that filesystem provides the needed
service. Production must also answer pre-ring/Answer authorization promptly.
A scheduler alone cannot fix a sleeping authorization endpoint. See
[Render free service limits](https://render.com/docs/free).

One practical later option is a Render cron job plus a non-sleeping API service.
Cron currently has a minimum USD1/month charge, with additional runtime charges;
the API and database costs are separate and must be quoted before approval.
No paid infrastructure is authorized by this plan. See
[Render cron billing](https://render.com/docs/cronjobs#compute-plans-and-billing).

FCM is a no-cost Firebase product, including production use on Spark; this does
not make hosting, database usage or dispatch capacity unlimited. Bundled audio
has no per-call speech/LLM bill. Keep existing subscription prices unchanged and
measure requests, job lag, storage and call outcomes before setting public
allowances. See [Firebase pricing plans](https://firebase.google.com/docs/projects/billing/firebase-pricing-plans).

Android release gates:

- On Android 14+, check `canUseFullScreenIntent()` at presentation time. If not
  allowed, keep an actionable CallStyle notification with Answer/Decline and a
  user-tap route into the call UI. Heads-up/lock-screen visibility still depends
  on OS/user settings. Never start an activity to bypass denial. The POC already
  has the capability check, but needs tests of the denied case. See
  [Android full-screen restrictions](https://developer.android.com/about/versions/14/behavior-changes-14#secure-fsi).
- Automatic full-screen eligibility on Google Play depends on the app's core
  use case. Do not assume a task assistant playing prerecorded reminders qualifies
  as a phone/VoIP calling app. User special access and Play declarations/review
  are separate from a successful sideload test. If the intended use is rejected,
  ship notification reminders with user-initiated audio instead. See
  [Play full-screen and foreground-service requirements](https://support.google.com/googleplay/android-developer/answer/13392821?hl=en).
- Retain `MANAGE_OWN_CALLS`, self-managed PhoneAccount/ConnectionService and
  `phoneCall` foreground-service declarations for the permitted native path;
  no default-dialer role, call-log or microphone permission. Manifest permissions
  alone do not guarantee a permitted background start. See
  [phone-call service prerequisites](https://developer.android.com/about/versions/14/changes/fgs-types-required#phone-call).
- Check actual delivered FCM priority and handle background-service denial without
  retry loops or ringing. Normal notification fallback is separate from starting
  a call service. Android grants only specific background-start exemptions. See
  [foreground-service background limits](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start).
- The existing stable FCM HTTP v1 signed data-message protocol remains the initial
  adapter. Use urgent priority only for eligible visible invitations; denied or
  stale invitations do not justify repeated silent urgent messages. Notification
  permission/capability checks and bounded validation are important because
  invisible high-priority traffic can be downgraded. See
  [FCM delivery priority](https://firebase.google.com/docs/cloud-messaging/android-message-priority).
- Current Firebase docs also introduce AndroidConfigV2 with different client
  callbacks/notification ownership, but mark it preview. Evaluate it separately;
  do not mix that migration into this stable-protocol integration. See
  [AndroidConfigV2 status](https://firebase.google.com/docs/cloud-messaging/send/v2-api).
- Keep notification permission and channels as explicit product prerequisites,
  even though Android documents limited self-managed-call exemptions. Do not use
  an exemption to bypass a user's notification choice. See
  [notification permission rules](https://developer.android.com/develop/ui/views/notifications/notification-permission).
- Test Android 14, 15 and 16 as well as the proven Android 12 tablet. Review
  PendingIntent activity-launch rules for the current target; test body taps,
  actions and fallback under background/locked conditions. See
  [background activity security](https://developer.android.com/guide/components/activities/secure-bal).

## Phased delivery and independently testable gates

| Phase | Deliverable | Required evidence before proceeding |
| --- | --- | --- |
| 1. Disabled foundation | Isolated integration branch/diff; additive schema, policy evaluator, revisions, consent/runtime controls and structured suppression reasons. No sender. All rollout gates OFF. | Temporary SQLite plus disposable PostgreSQL migration/isolation tests; date-only/DST/busy rules; ordinary account/task/auth/billing regressions. Off mode creates no delivery work or external traffic. |
| 2. Real-account enrollment and normal reminders | Gated Settings UI, production-protocol device pairing, ordinary native/in-app reminder, posting receipt, acknowledgement and snooze. Calls remain OFF. | Two-account ownership tests, CSRF/challenge expiry/replay, device replacement, permission denial, token rotation, logout/reset/deletion and normal-reminder delivery. Test environment uses synthetic accounts, never production copies. |
| 3. Durable scheduling in shadow mode | Leased jobs/outbox and escalation evaluator recording what would happen, without sending calls. | Two concurrent workers, restart at every boundary, quotas, completion/delete/postpone/consent races, stale backlog, no receipt/no call, deterministic duplicate prevention. No FCM call transmission. |
| 4. Native protocol integration in a separate test environment | Reused Telecom/audio components connected to the new task-bound invitations; pre-ring/Answer authorization, cancellation and notification fallback. | Android 12 and 14+ physical tests, DND/volume/channel denial, full-screen denied, Home/locked/process death, bad network, duplicate/expired FCM, existing calls and immediate local off. Every call uses fixture Ennoic accounts/tasks in a separate test DB. |
| 5. Explicit owner-only production pilot | Only after later deployment/hosting approval: known migration, reliable runner/API, separate production secrets and exact owner account allowlist. Regular-user gate remains OFF. | Opt in afresh on owner's real account/device; normal reminder first; complete/postpone/delete/ack/revoke before and during escalation; bounded cancellation timing; audit counters and rollback drill. No existing-user task backlog enrollment. |
| 6. Limited opt-in release | Later approval only, small cohort with visible settings/status and measured limits. | Policy/distribution eligibility, latency/delivery metrics, support/cleanup runbook, capacity/cost review and staged rollout. AI conversations remain a separate project. |

The next implementation milestone should be phase 1 only: a disabled reminder
foundation with deterministic fixture tests and no sender. It is concrete and
reviewable without provisioning Firebase, accessing production data or choosing
paid hosting. Phase 5 is the first point where real production accounts/data
participate; it is not authorized by merely completing this audit.

Before any real-user enablement, require evidence that no call is authorized for
a completed/deleted/postponed or acknowledged task; that stale revisions and
revoked devices fail at pre-ring/Answer; that per-task/user limits hold across
restarts/concurrent workers; and that denying full-screen/notification access
never causes a bypass. Distinguish provider acceptance, posting, ringing,
Answer and audio completion in metrics. A broken reminder worker must not affect
existing chat, authentication, task CRUD or payments.

Rollback is runtime OFF plus worker pause, invalidation of pending invitations,
best-effort signed cancellation and lease expiry on devices. Keep ordinary
reminders and the additive schema; rolling back code must not reset counters or
implicitly restore consent. No production activation, APK publishing, billing
modification or reopening of Back/OAuth is part of this planning change.
