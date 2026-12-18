# Disabled reminder foundation: release procedure

Prepared 16 December 2026. This procedure authorizes no real reminder or call.
Owner pilot and external delivery are separate activation decisions.

## Verified starting point

- Render service `srv-dbgfk9ei0phs73c9jbjg`, Ennoic, Oregon, free Python web plan.
- Live deploy `dep-dcfan0uk1f9s73alp2p0`, commit
  `7f86fba57c45ad5329c7eb4c34e9507e4e8a347b`, repository branch `vibecoded`.
- Build `pip install -r requirements.txt`; start
  `gunicorn --workers 1 --threads 4 --timeout 240 app:app`; health `/healthz`.
- Live database configuration matched the existing Neon production branch.
  No SQLite override. Credentials and the original Render environment snapshot
  are stored privately outside Git.
- Candidate is isolated from unrelated local work, based on the verified live
  revision. Authentication, account store, billing, entitlements, existing
  Settings JS and deployment plan/start command are preserved byte-for-byte.

## Preflight evidence

- Candidate Python suite: 219 run, 215 passed, 4 optional PostgreSQL cases skipped
  in that process. The same four cases passed separately on the real isolated
  PostgreSQL 18 branch with independent pooled connections.
- PostgreSQL cases cover claim fencing, concurrent quota/dispatch reservation,
  task completion racing reservation and kill switch racing Answer.
- Reminder-specific suite: 32 passed. Existing logout regression suite: 4 passed.
- Browser checks passed for account isolation, CSRF, settings feedback, fresh
  scheduling and matching checkboxes at desktop/mobile widths.
- JavaScript: 62 passed; one optional PGlite test skipped in this worktree. Actual
  PostgreSQL verification above passed instead.
- Isolated branch migration applied once, second application was a no-op, all
  original 16 application tables retained identical complete row hashes, runtime
  mode off, worker processed zero jobs. PostgreSQL migration lock wait is bounded
  to five seconds, statement execution to 120 seconds.
- Production custom-format backup was read from a consistent read-only exported
  snapshot, restored to a separate loopback-only PostgreSQL instance, and all
  16 table counts and full row hashes matched. Archive SHA-256:
  `057ff95cc1e2fd92408f0c8da25545510c344f64695cde3d5d9e8c1313c4f220`.
  The verification server was stopped. Backup and manifests remain private at
  `%LOCALAPPDATA%\Ennoic\deployments\reminders-20261216\production-before.dump`.
  The dump retains ownership/ACL metadata; the local test restore used no-owner
  and no-privileges to avoid creating production roles locally.

## Deployment order and gates

1. Preserve the original environment and verify the live revision again. Explicit
   service flags `ENNOIC_REMINDERS_ENABLED`, `ENNOIC_REMINDER_CALLS_ENABLED` and
   `ENNOIC_REMINDER_SEND_APPROVED` are false. Leave the account allowlist unset:
   the application defaults it to empty. Render rejects an empty-value PUT.
2. Publish only this isolated candidate. Its parent must still equal the live
   branch tip; use a normal fast-forward push, never force. The existing Render
   auto-deploy then builds this one reviewed commit. No plan/service is added.
3. Wait for that exact commit to be live. Check `/healthz`, `/readyz`, unchanged
   APK/download metadata, authenticated-page redirects and reminder APIs denied.
   Do not create test production accounts, send email, access AI/payment endpoints
   or start a reminder runner as a health probe.
4. Apply additive migration 002 explicitly with the verified direct production
   connection and all gates off. Do not call account initialization, copy staging
   data, seed accounts or modify tasks. Recheck idempotence, schema version,
   runtime off and zero reminder jobs/invitations. Compare original application
   table contents with backup manifests; account for any independent user writes.
5. Repeat health checks, confirm the exact live SHA and verify every existing
   non-reminder Render environment value is unchanged.

## Rollback ready before deployment

If the build fails, Render keeps the previous live deploy; do not migrate. If the
new live application fails verification, keep all flags false and roll back to
`dep-dcfan0uk1f9s73alp2p0` using the Render dashboard or
`POST /v1/services/srv-dbgfk9ei0phs73c9jbjg/rollback` with that `deployId`.
Disable auto-deploy on rollback so a later push cannot reintroduce the failed
release. Reverify health and the live commit. Restore the intended auto-deploy
setting only after the issue is resolved.

Retain additive reminder tables, triggers and counters when rolling code/flags
back. Never overwrite a live database with the backup automatically: a data
restore is a separate, potentially destructive recovery action requiring an
explicit maintenance/recovery decision. The original app tolerates the added
task column but can expose it as an additional response field on an old-code
rollback; the foundation serializer hides it. Review this compatibility detail
before choosing a long-term rollback revision.

## Remaining activation gates

No Firebase production project/key/config was provisioned. No FCM sender was
armed, no Android pilot APK enabled, and PythonAnywhere remained separate.
The existing Android artifact is compile-time disabled.

The free Render web plan can sleep; no independent production runner currently
exists. Render cron has a minimum monthly charge, so it was not provisioned.
Durable scheduling schema/worker/runner templates are included, but a reliable
runner and responsive authorization API need an approved hosting choice before
real calling. Do not substitute keep-alive traffic or weaken short leases.

After deployment verification, identify the owner's exact immutable account ID
before allowlisting only that account. Keep delivery and the call server flag
false until explicit test approval. Then arrange separate production Firebase
credentials, a reviewed enabled private Android build, Android 12/14+ physical
fallback/cancellation tests, and fresh account/device consent. No regular user
is enrolled automatically. First approve a normal-notification test, then an
overdue reminder call test; preserve prices and billing.

References: [Render deploys](https://render.com/docs/deploys),
[rollbacks](https://render.com/docs/rollbacks),
[free-plan behavior](https://render.com/docs/free),
[cron pricing](https://render.com/docs/cronjobs).

## Owner-pilot call authorization timeout fix — 18 December 2026

In the separately approved owner pilot, native v0.4.3 posted the normal reminder
and its receipt, then call preparation failed with SocketTimeoutException after
4,922 ms. Telecom submission was never reached. The server's `ringing` state
meant authorization had run; it was not evidence that Android displayed a call.
The bounded runner expired that invitation and restored runtime off.

The native call-action route now authenticates and acts in one transaction,
locking runtime then account in the existing order. One joined snapshot checks
current bearer/auth version, account and invitation ownership, task state and
revision, preferences/consent, quiet/busy hours, runtime and selected device.
It shares the existing eligibility policy with normal reminders. No auth or
eligibility result is cached. Prepare uses five SQL executions instead of
eighteen across two transactions. The five-second lease begins after lock and
snapshot acquisition, with expiry and eligibility checked at that same instant.
Client call timeouts, invitation expiry, lease duration, quotas and no-retry
behavior are unchanged. Answer does not complete the task or extend repeated
playback authorization. Slow/failed actions log only a controlled action name,
outcome and duration; identifiers, tokens, payloads and exception text are omitted.

Verification used disposable SQLite fixtures and seven actual loopback PostgreSQL
tests, including completion/kill races, lock order and query count. The broader
reminder suite passed (49 tests plus seven separately executed PostgreSQL tests),
then nine native tests passed including the additional log-privacy regression.
Twenty-two task regression tests passed. The fixture benchmark measured SQL
round trips, not deployed network latency; physical confirmation is still required.

No migration or APK replacement is required. A fresh 26-table production dump was
restored and row-verified on loopback before rollout. Runtime remains off and no
delivery runner is active during deployment. Environment/secrets, single-owner
allowlist, main settings UI, account/task/billing code and PythonAnywhere staging
are unchanged. Rollback is the previous backend revision
`a11fa2f0a1f4ac8ab46359857743fe511bc71c4d`; no database rollback is needed.
The failed invitation remains in history and has consumed its task's call budget;
a later deliberate physical test must respect that budget and the user cooldown.
