# Reminder runner templates (inactive)

Nothing in this directory is installed, deployed or referenced by `render.yaml`.
Keep every gate OFF until the owner explicitly approves a real pilot. The systemd
files are an alternative runner template for an approved always-running Linux
host, not a request to buy a server or enable a timer.

Use `requirements-reminders.txt` for the API/runner when deliberately building the
integration. The normal production dependency file and Render configuration are
unchanged. Keep `worker.env.example` values disabled; put actual secrets in a
host-managed private environment file, never in this directory.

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
