# Reminder runner templates (inactive)

Nothing in this directory is installed, deployed or referenced by `render.yaml`.
Keep every gate OFF until the owner explicitly approves a real pilot. The systemd
files are an alternative runner template for an approved always-running Linux
host, not a request to buy a server or enable a timer.

Use `requirements-reminders.txt` for the API/runner when deliberately building the
integration. `render.yaml` keeps reminder, call, delivery and provider gates
explicitly false and sets only the production origin/project identifiers. Keep
`worker.env.example` values disabled; put actual secrets in a host-managed private
environment file, never in this directory.

The worker command is a bounded tick, suitable for an independently approved
one-minute cron/timer. It has no Flask daemon thread, and database leases and
effect identities remain authoritative across runner restarts/overlap. The API
must remain responsive for pre-ring, Answer and two-second lease renewals; a
sleeping web service is not an adequate call-authorization host.

## Local commands (disposable database only)

Run from the repository root:

```text
python scripts/reminder_admin.py --local-db instance/reminder-integration/demo.sqlite3 migrate
python scripts/reminder_admin.py --local-db instance/reminder-integration/demo.sqlite3 status
python scripts/reminder_admin.py --local-db instance/reminder-integration/demo.sqlite3 tick
python scripts/simulate_reminders.py
```

The first command explicitly initializes/migrates only that chosen local file;
the last uses and deletes its own temporary database and blocks HTTP requests.
Neither loads `.env`. The simulation uses synthetic accounts through the actual
Ennoic account/task workflow. A tick with default gates does nothing.

## Later approved release operations

These are instructions only. They have not been executed against a release DB.
Configure `DATABASE_URL` securely outside Git, with `ENNOIC_TASK_DB` unset. The CLI
requires both `--release-database` and `--acknowledge-release-operation`; it never
selects production credentials implicitly.

```text
python scripts/reminder_admin.py --release-database --acknowledge-release-operation migrate
python scripts/reminder_admin.py --release-database --acknowledge-release-operation status
python scripts/reminder_admin.py --release-database --acknowledge-release-operation shadow
python scripts/reminder_admin.py --release-database --acknowledge-release-operation evaluate
```

Migrate before turning the hard feature gate on. `shadow` invalidates existing
work; arm fixture/test-account tasks after switching mode. `evaluate` is read-only
and prints aggregate reasons. `owner_pilot` and `limited` modes do not override
the hard flags, delivery approval, immutable account-ID allowlist or consent.

The actual tick command, only after separate delivery approval, is:

```text
python scripts/reminder_admin.py --release-database --acknowledge-release-operation tick
```

Do not set `ENNOIC_REMINDER_SEND_APPROVED=true` to test a dry run. Use the local
simulation instead. No UI or native endpoint grants permission to transmit FCM.

## Kill and rollback

Runtime `normal_only` immediately denies/cancels call authorizations while leaving
normal reminders running. Runtime `off` cancels the whole subsystem and disarms
existing cycles. These commands do not send a real notification themselves:

```text
python scripts/reminder_admin.py --release-database --acknowledge-release-operation normal_only
python scripts/reminder_admin.py --release-database --acknowledge-release-operation off
```

Also disable delivery approval and pause the runner for a full rollback. Keep the
additive schema and counters; do not drop migration objects or reset allowance.
In-flight remote ringing/audio stops on signed cancellation when delivered or
when its five-second lease expires. An offline device is not guaranteed an
instantaneous cancellation push. The native off button stops it locally at once.

For key rotation, first stop delivery and revoke/re-pair devices. The server key
for FCM token encryption is independent of the Flask session secret. The app pins
the invitation public key returned by its fixed-origin authenticated pairing;
rotating that signing key requires a fresh pairing. Do not replace inaccessible
keys with fallback keys or reuse the PythonAnywhere/`ennoic-test` credentials.

## Private owner pilot preparation (December 2026)

The existing `ennoic-test` Android registration may be reused for the private
single-owner pilot. Its staging service-account key must not be reused. The new
`ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT` gate defaults false; enabling it permits
the shared broker only in `owner_pilot` mode, with exactly one allowlisted account,
the fixed production origin and a dedicated
`ennoic-owner-pilot@ennoic-test.iam.gserviceaccount.com` sender. All ordinary feature,
delivery and consent gates still apply. Limited/general releases require a
separate Firebase project. The signed v2 protocol, production pairing key,
installation generation and native state remain separate from the POC.

`prepare-firebase-pilot.cjs` defaults to read-only inspection using the existing
Firebase CLI login. After Google reauthentication, its explicit `--apply` option
can prepare a free dedicated principal, a custom role containing only
`cloudmessaging.messages.create` and a credential outside the repository. It
verifies billing is unlinked before changes, preserves existing IAM bindings and
uses Google's etag to reject concurrent policy replacement. It never enables
APIs/billing, changes staging grants, deploys credentials or sends messages.
If IAM preparation stops after a partial change, inspect its state before retrying;
do not regenerate keys or overwrite the private policy backup blindly.

The supervised `scripts/reminder_pilot.py --config <external-private-json>` command
defaults to read-only PostgreSQL inspection. It never loads `.env` or installs a
scheduler. Real execution additionally requires `--run-approved`, all explicit
delivery gates, a single owner, owner-pilot runtime mode and dedicated credentials.
Sessions are bounded to ten minutes. The live flag must not be used before the
user explicitly approves a real notification/call test.

The free supervised option is a local worker session while the existing API is
already responsive during an attended test. It is not unattended production
hosting: PC sleep, connectivity loss or API cold start stops delivery/leases
safely. No keepalive service or sleep bypass is configured. Render Free has no free
worker/cron and its API can sleep; PythonAnywhere Free cannot run this PostgreSQL
worker or provide a dependable periodic scheduler. The isolated PythonAnywhere
test app must stay separate.
