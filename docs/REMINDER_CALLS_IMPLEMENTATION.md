# Reminder calls: local implementation and pilot handoff

16 December 2026. Development only. Nothing was deployed or enabled for real
users. No real notification or call was sent, no paid service was activated, and
neither production data nor the isolated PythonAnywhere environment was changed.
This records implementation following the earlier
[architecture audit](REMINDER_CALLS_INTEGRATION_PLAN.md); it does not activate
the release steps described below.

## Delivered scope

| Phase | Implemented locally | Remaining acceptance gate |
| --- | --- | --- |
| 1: disabled foundation | Additive SQLite/PostgreSQL migration, task revisions, account-scoped preferences, deterministic eligibility, feature gates and runtime controls | Real PostgreSQL connection/concurrency verification and release diff review |
| 2: enrollment and normal reminders | Existing Ennoic account authentication, native device challenge/approval/claim, Settings controls, ordinary Android notification protocol, posting receipt, account acknowledgement and snooze | Enabled private build with a separate Firebase project; physical normal-notification tests |
| 3: durable scheduling | Bounded worker, persistent jobs, leases/fencing, transactional effect reservation, quotas, cancellation and read-only shadow evaluator | Approved runner/API hosting and real PostgreSQL load/concurrency checks |
| 4: native integration | Reused Telecom/ringer/audio components, signed task-bound protocol, pre-ring/Answer checks, short authorization leases, notification fallback, release-signed disabled APK | Android 12 and 14+ physical acceptance of this new integration |
| 5: owner-only pilot | Exact account-ID allowlist, separate normal-only mode, consent gates, kill controls and inactive runner/runbook templates | Separate deployment and real-delivery approval; no pilot activated |
| 6: limited release | Explicit limited mode, same allowlist/consent/limits, history cleanup and rollback tools | Cohort approval, distribution eligibility, reliability/cost review; no general release |

The normal delivery implemented here is a private Android notification plus
reminder history/actions in the authenticated Settings UI. Browser Web Push is
not implemented. AI conversation, speech services, task completion by voice and
billing changes are outside this release.

## Behavior and safeguards

- Users deliberately enable normal reminders, confirm a time zone, separately
  consent to calls and pair one current Android installation. Existing tasks are
  never enrolled automatically. No production test-account shortcut exists.
- A normal notification must obtain a device posting receipt before escalation.
  FCM acceptance and posting are separate from acknowledgement; posting does not
  establish that the person read the notification. Missing receipt means no call.
- Calls wait until both the task is overdue and the configurable delay after
  posting has elapsed. Existing date-only deadlines become overdue at the next
  midnight in the saved IANA time zone. Default delay is 30 minutes.
- Quiet/busy intervals support weekdays, overnight periods and temporary pauses.
  The intended execution time moves to the next permitted period; DST gaps and
  overlaps are handled explicitly. A two-hour freshness bound prevents restart
  catch-up calls. The UI can deliberately schedule a fresh reminder for a stale
  task, subject to its deadline/time settings and quiet hours.
- Any task edit, completion, postponement or deletion invalidates the old cycle
  in the same database transaction. Rearming is explicit. Acknowledgement or
  snoozing cancels the previous call. Answer acknowledges the reminder without
  changing the task's status. Decline/timeout does not automatically call again.
- Default safety limits are 6 attempts per account per rolling 24 hours, 30
  minutes between calls and 1 call per task. These are application policy, not an
  FCM price/free-tier limit or an unlimited subscription entitlement. The server
  supports bounded configuration. Uncertain attempts conservatively consume
  allowance, and deleting old history does not restore the per-task budget.
- Jobs persist across restarts. Unique effects, transactional reservation,
  fencing and a fresh eligibility check prevent automatic duplicate sends.
  HTTP occurs outside database locks. A crash/unknown provider response is not
  blindly retried: this favors avoiding duplicate calls over guaranteed delivery.
- Native invitations bind signature, HTTPS origin, device generation, identity,
  type and expiry. They contain no task title/description. Device bearer tokens
  are hashed in the database; FCM tokens are encrypted with a separate key.
  Browser mutations retain session authentication and CSRF protection. Only
  separately authenticated native APIs are CSRF-exempt. Both pairing-page paths
  retain authentication and rate limits.
- Logout, password/auth-version changes, deletion and device replacement revoke
  enrollment. Device capability checks are repeated. Revoked consent and task
  state are checked at pre-ring, Answer and renew, rather than trusting a push.
  Logout still revokes a migrated registration while the hard feature flag is
  off, so re-enabling it cannot restore a logged-out device. Unmigrated installs
  remain safe and no schema is created by logout.
- Ringing/playback authorization lasts at most five seconds and renews about
  every two seconds. Failed online authorization stops the local call. Cancel
  pushes are advisory; a disconnected device may take the remaining lease time
  to stop. The native local disable action stops it immediately. An authorized
  late Answer has a separate bounded 20-second playback window, not an unlimited
  extension of invitation validity.
- Runtime `normal_only` stops calls while preserving ordinary reminders. Runtime
  `off` invalidates the subsystem and disarms work. The user's immediate Stop
  calls action revokes call consent while preserving pending normal reminders.
- Terminal history can be removed after 30 days. The retained-cycle safety limit
  is 1,000 per account; cumulative task call budgets survive pruning.

## Settings appearance

The existing Settings layout, fonts, colors and buttons are reused. New styles
are scoped to the gated reminder panel; checkboxes are 18 px with the existing
purple accent. Desktop 1280 px and mobile 390 px browser checks passed with no
horizontal overflow or JavaScript errors. Both screenshots were visually
reviewed. Existing `static/settings.js` was not changed by this integration.

## Migration and code boundaries

`migrations/002_reminders.sqlite.sql` and `002_reminders.postgres.sql` add:

- `tasks.reminder_revision`, without exposing it in existing task API responses;
- control, preferences, device, pairing, task-settings, cycle, job, delivery and
  invitation tables, with ownership foreign keys, indexes and unique effects;
- task mutation/deletion and account auth-version/deletion triggers that revoke
  stale work regardless of whether a change comes from REST or chat tooling;
- a migration marker/checksum, transactional application and PostgreSQL migration
  locking in `reminders/migrations.py`.

Migrations are explicit, never run on application import or requests. Local
application and repeat application were checked against a new disposable SQLite
file: first migrated, second no-op, mode off, zero pending jobs, zero processed.
No production migration was run. Roll back application flags/code while retaining
the additive schema and safety counters; dropping them is not the rollback plan.

Backend implementation lives in `reminders/`; integration changes to `app.py`
register the blueprint and gated Settings visibility. `task_store.py` shares the
reminder transaction lock order only for enabled/allowlisted accounts and keeps
its existing public task shape. The new UI uses separate templates/CSS/JS.
Optional dependencies are in `requirements-reminders.txt`.

Hash comparisons with the start-of-task snapshot confirm that `account_store.py`,
`billing.py`, `entitlements.py`, `render.yaml`, `static/settings.js` and the POC
builder were unchanged by this work. The previous private POC APK is unchanged.
There was substantial unrelated dirty work before implementation; this is not a
clean release branch and must not be deployed wholesale. No commit or push was
made. The known Back/OAuth issue was not reopened; the three validated TWA
launcher/back/recovery source files are byte-identical to their POC baseline.

## Verification

Final evidence is stored locally in `instance/reminder-integration/` (ignored by
Git). All account/task fixtures use temporary local databases.

| Check | Result / evidence |
| --- | --- |
| Full Python regression suite | 307 run: 306 passed, 1 skipped (`python-regressions-final.log`). The final pairing-alias limit and hard-off logout fixes were subsequently covered by the focused suite |
| Reminder-specific Python tests | 32 passed against final source, including pairing-alias rate limiting and hard-off/unmigrated logout (`backend-tests-complete.log`) |
| JavaScript regression suite | 69 passed, 0 skipped (`js-regressions-final.log`) |
| PostgreSQL SQL/PLpgSQL | Included PGlite test passed: transactional DDL rollback, revisions, cancellation, ownership/history and account purge |
| Real PostgreSQL multi-session test | Not run: dedicated disposable `ENNOIC_REMINDER_TEST_DATABASE_URL` was not configured. PGlite does not replace this gate |
| Browser smoke | Passed: gated UI, save, quiet intervals, task disarm/fresh schedule, desktop/mobile checkbox styling, immediate call stop, CSRF and other-account isolation (`browser-smoke-final.log`) |
| End-to-end local simulation | Passed normal reminder → invite → cancel, pre-ring/Answer, task stays open, postponement denies renewal. All HTTP blocked, 0 real calls/notifications (`simulation-final.log`) |
| Android build/unit tests | Release build successful; 14 JVM tests passed |
| Android lint | 0 errors, 37 warnings; details in generated lint XML/HTML |
| Artifact verification | Signature, certificate, 16 KiB alignment, bundled WAV, disabled native gate, absence of Firebase configuration/credentials and unchanged launcher baseline verified (`apk-verification.json`) |

The full suite emits expected negative-path authentication/CSRF/provider logs and
some existing unclosed static-file ResourceWarnings; these are not real delivery
attempts. Lint warnings include UI text localization, icon/resource suggestions,
synchronous preference persistence and the Telecom service export protected by
`BIND_TELECOM_CONNECTION_SERVICE`. They remain review items, not a clean-lint claim.

Reproducible local entry points:

```text
python -m unittest discover -s tests -p 'test_*.py'
node --max-old-space-size=256 --liftoff-only --no-wasm-tier-up --test tests/*.test.cjs
python scripts/reminder_browser_smoke.py
python scripts/simulate_reminders.py
python scripts/verify_reminder_apk.py
```

PGlite was installed only in an ignored local check directory; its SQL test skips
when that optional package is absent. The real PostgreSQL test uses an explicitly
provided disposable database, never implicitly selects `DATABASE_URL`, and owns
only a randomly named test schema.

## Private APK

Exact path:

```text
C:\Users\anuka\Desktop\ENNOIC\android\build\ennoic-0.4.0-reminders-disabled-PRIVATE.apk
```

- Package `com.ennoic.app`; version `0.4.0-reminders-disabled`, code 11.
- Size: 2,682,121 bytes.
- SHA-256: `8557930e9c2b30882570ee3009c107812a810a95898ab00de226a4d3ac7be611`.
- Release certificate SHA-256:
  `44e22134ecb5b9b656dcb90cd8ae8f6197469cee8a38d9c61684847244dab753`.
  Verified against the published v0.3.1 APK. Existing release keystore and DPAPI
  password were reused privately; no new key or debug signing was used.
- Native integration is **compile-time disabled**, with no Firebase client
  configuration included. This artifact cannot initiate pairing/calling by
  toggling a setting. It is an inspection/regression artifact, not an enabled
  owner-pilot build. It was not installed, published or distributed by this task.
- Reused bundled audio is unchanged, including its existing proof-of-concept
  wording. There is no microphone, LLM, paid speech pipeline or downloaded audio.

`android/reminders/` generates a separate work directory, leaving the POC intact.
It targets API 36, guards calling APIs, checks API 34 full-screen access and keeps
CallStyle Answer/Decline notification fallback. It requests no default-dialer
role or restriction bypass. Notification permission, channels, DND and ringtone
volume remain respected. Android 14+ and distribution-policy eligibility are
**not established by a successful build**. The original Android 12 POC results
do not substitute for testing this new task-bound protocol.

## Required sequence before an owner-only production pilot

These are future steps, not instructions that were executed automatically.

1. Identify the deployed revision and isolate this integration from unrelated
   local work. Review the diff, schema and rollback with all gates off.
2. Provide a dedicated disposable PostgreSQL environment and run
   `tests/test_reminders_postgres.py` with independent connections. Exercise
   worker overlap, migration, task/auth mutations, cancellation and lock order
   using the deployment's actual psycopg/pool configuration. Never connect the
   isolated PythonAnywhere test app to production data.
3. Choose a separate production Firebase project and Android registration.
   Keep Spark/no billing unless separately approved. Supply FCM credentials,
   RSA signing key and independent Fernet encryption key via private host secret
   storage. The integrated sender rejects `ennoic-test`; none of its credentials
   or the PythonAnywhere configuration may be reused here.
4. Approve a responsive API host and durable independent runner within the
   budget. A sleeping free web process cannot promise call authorization or
   two-second renewals. No host, paid runner, timer or scheduler was activated.
   Inactive templates and exact admin commands are in
   [deploy/reminders/README.md](../deploy/reminders/README.md).
5. Make a reviewed native build configuration change for an enabled private
   variant, using that new project's client configuration and the fixed approved
   HTTPS origin. Keep release signing. Verify the deployed Digital Asset Links
   certificate override; local fallback metadata is not evidence of live host
   configuration. The current delivered APK intentionally remains disabled.
6. In a separate test backend with synthetic Ennoic accounts/tasks, explicitly
   approve any real test delivery and test Android 12/14/15/16: app closed,
   locked, Home/body tap, Answer/Decline, DND/volume/channel and notification
   denial, full-screen denied fallback, existing call, poor/offline network,
   duplicate/expired pushes, task completion/deletion/postponement while ringing,
   acknowledgement/snooze, consent removal, logout and device replacement.
   Measure stop timing and verify no ringtone/audio overlap or task completion.
7. Only after separate **deployment approval**, back up and migrate the approved
   production database explicitly, install the optional dependency set and deploy
   the API/runner code with `ENNOIC_REMINDERS_ENABLED=false`,
   `ENNOIC_REMINDER_CALLS_ENABLED=false`,
   `ENNOIC_REMINDER_SEND_APPROVED=false`, empty account allowlist and runtime
   mode `off`. Verify existing auth/tasks/chat/billing before changing gates.
8. Add only the owner's immutable account ID. Enable gated UI and shadow
   evaluation, create fresh tasks and enroll deliberately. No automatic backlog
   enrollment. First obtain separate approval for real normal notifications,
   then use `normal_only` with calls still off and verify posting/ack/snooze.
9. After explicit **real-call approval**, pair afresh, confirm native and account
   consent/permissions, review limits/quiet hours, then select `owner_pilot` and
   enable the server call flag. Test normal-first/overdue behavior and all cancel
   races, review outcomes and perform the normal-only/off rollback drill. Keep
   every regular user outside the allowlist.
10. Require another release decision before expanding the allowlist or publishing
    an enabled APK. Review full-screen intent/foreground service distribution
    eligibility, support processes, latency, suppression/unknown-delivery rates,
    storage growth and hosting costs. Keep the existing subscription prices.

The owner pilot is blocked on the environment, credentials, physical acceptance
and explicit external-action approvals above. Local development does not grant
permission to send real notifications/calls or deploy these changes.
