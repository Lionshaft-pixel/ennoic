"""Supervised owner-pilot runner. Default is read-only inspection, never delivery.

No .env loading, scheduler installation, mode changes or automatic retries.
Use only an external private JSON environment prepared for the confirmed owner.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parents[1]
REPOSITORIES = [ROOT] + [p for p in ROOT.parents if (p/'.git').is_dir()]
sys.path.insert(0, str(ROOT))
ALLOWED = {'DATABASE_URL', 'ENNOIC_REMINDERS_ENABLED', 'ENNOIC_REMINDER_CALLS_ENABLED',
    'ENNOIC_REMINDER_SEND_APPROVED', 'ENNOIC_REMINDER_ACCOUNT_IDS', 'ENNOIC_REMINDER_ORIGIN',
    'ENNOIC_REMINDER_FIREBASE_PROJECT', 'ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT',
    'ENNOIC_REMINDER_FCM_CREDENTIALS', 'ENNOIC_REMINDER_SIGNING_KEY',
    'ENNOIC_REMINDER_OWNER_PILOT_FIREBASE_PROJECT', 'ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS',
    'ENNOIC_REMINDER_ENCRYPTION_KEY', 'ENNOIC_REMINDER_CALLS_PER_DAY',
    'ENNOIC_REMINDER_CALL_COOLDOWN', 'ENNOIC_REMINDER_CALLS_PER_TASK'}


def load(path):
    path = path.resolve(strict=True)
    # This helper is production-bound, not a route into POC/staging data.
    if any(path.is_relative_to(p) for p in REPOSITORIES) or path.stat().st_size > 16384:
        raise ValueError('Use an external private configuration.')
    values = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(values, dict) or set(values) - ALLOWED or not all(isinstance(v, str) for v in values.values()):
        raise ValueError('Unexpected configuration keys or types.')
    if values.get('ENNOIC_REMINDER_ORIGIN') != 'https://ennoic.onrender.com':
        raise ValueError('Only the reviewed production origin is supported.')
    owners = {v.strip() for v in values.get('ENNOIC_REMINDER_ACCOUNT_IDS', '').split(',') if v.strip()}
    url = urlsplit(values.get('DATABASE_URL', ''))
    if len(owners) != 1 or url.scheme not in {'postgres', 'postgresql'} or not (url.hostname or '').endswith('.neon.tech'):
        raise ValueError('An explicit single owner and Neon PostgreSQL database are required.')
    if parse_qs(url.query).get('sslmode', [''])[0] not in {'require', 'verify-ca', 'verify-full'}:
        raise ValueError('PostgreSQL TLS is required.')
    if not values.get('ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS'):
        raise ValueError('An owner-pilot sender credential file is required.')
    if values.get('ENNOIC_REMINDER_OWNER_PILOT_FIREBASE_PROJECT') != 'ennoic-test':
        raise ValueError('Owner-pilot Firebase project must be ennoic-test.')
    for name in ('ENNOIC_REMINDER_SIGNING_KEY', 'ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS'):
        file = Path(values[name])
        if not file.is_absolute() or any(file.resolve().is_relative_to(p) for p in REPOSITORIES):
            raise ValueError('Credential files must be absolute external paths.')
    return values


def inspect(values):
    import psycopg
    from psycopg import sql
    with psycopg.connect(values['DATABASE_URL'], connect_timeout=15,
            options='-c default_transaction_read_only=on -c statement_timeout=5000') as db:
        mode = db.execute('SELECT mode FROM reminder_control WHERE id=1').fetchone()[0]
        counts = {table:db.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(sql.Identifier(table))).fetchone()[0]
            for table in ('reminder_devices', 'reminder_preferences', 'reminder_jobs', 'reminder_invitations')}
    return {'mode':mode, 'counts':counts, 'configured_owner_count':1,
        'feature_enabled':values.get('ENNOIC_REMINDERS_ENABLED') == 'true',
        'calls_enabled':values.get('ENNOIC_REMINDER_CALLS_ENABLED') == 'true',
        'delivery_approved':values.get('ENNOIC_REMINDER_SEND_APPROVED') == 'true',
        'dedicated_sender_file_present':Path(values['ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS']).is_file(),
        'operation':'read-only; no delivery attempted'}


def require_live(values, state):
    if not all(values.get(key) == 'true' for key in ('ENNOIC_REMINDERS_ENABLED',
            'ENNOIC_REMINDER_CALLS_ENABLED', 'ENNOIC_REMINDER_SEND_APPROVED', 'ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT')):
        raise PermissionError('Owner pilot and real delivery must be explicitly approved separately.')
    if state['mode'] != 'owner_pilot' or not state['dedicated_sender_file_present']:
        raise PermissionError('Owner-pilot mode and a dedicated sender credential are required.')


MARKER_ID = 'owner-pilot-immediate-test-call-v1'


class TestCallRejected(Exception):
    """Safe, non-identifying rejection reason for the one-shot operation."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def call_capable_devices(db, owner_id, v2):
    import json
    rows = db.execute('''SELECT d.* FROM reminder_devices d JOIN users u ON u.id=d.user_id
        WHERE d.user_id=? AND d.revoked=0 AND d.auth_version=u.auth_version AND u.deleted_at IS NULL''', (owner_id,)).fetchall()
    result = []
    for raw in rows:
        device = dict(raw)
        try:
            caps = json.loads(device['capabilities'])
        except (TypeError, ValueError):
            continue
        if v2 and caps.get('protocol') != 2:
            continue
        if caps.get('notifications') is True and caps.get('telecom') is True and caps.get('calls') is True:
            result.append(device)
    return result


def audit_store_available(db):
    import database
    if database.uses_postgres():
        return bool(db.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='reminder_events'").fetchone())
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reminder_events'").fetchone())


def validate_owner_sender(device):
    """Validate sender selection and account identity before writing test rows."""
    from reminders import transport
    try:
        project = transport.firebase_project(device)
    except Exception as error:
        raise TestCallRejected('sender_configuration_invalid') from error
    if project != 'ennoic-test':
        raise TestCallRejected('sender_project_mismatch')
    from google.oauth2 import service_account
    try:
        credentials = service_account.Credentials.from_service_account_file(
            os.environ['ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS'],
            scopes=['https://www.googleapis.com/auth/firebase.messaging'])
    except Exception as error:
        raise TestCallRejected('sender_credentials_invalid') from error
    if credentials.project_id != 'ennoic-test' or credentials.service_account_email != 'ennoic-owner-pilot@ennoic-test.iam.gserviceaccount.com':
        raise TestCallRejected('sender_identity_mismatch')
    return project


def execute_test_call(owner_id, *, at=None, delivery=None, sender_validator=None):
    """Attempt exactly one synthetic call through worker reservation and transport."""
    import database
    from reminders import policy, service, worker
    from reminders.transport import FcmTransport

    if not owner_id or {v.strip() for v in os.environ.get('ENNOIC_REMINDER_ACCOUNT_IDS', '').split(',') if v.strip()} != {owner_id}:
        raise TestCallRejected('owner_scope_mismatch')
    if not all(os.environ.get(k) == 'true' for k in (
            'ENNOIC_REMINDERS_ENABLED', 'ENNOIC_REMINDER_CALLS_ENABLED',
            'ENNOIC_REMINDER_SEND_APPROVED', 'ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT')):
        raise TestCallRejected('delivery_gates_disabled')
    at = service.now() if at is None else at
    with database.connection() as db:
        if service.mode(db) != 'owner_pilot':
            raise TestCallRejected('owner_pilot_mode_disabled')
        if not audit_store_available(db):
            raise TestCallRejected('audit_store_unavailable')
        user = service.account(db, owner_id)
        if not user:
            raise TestCallRejected('owner_account_ineligible')
        pref = service.preferences(db, owner_id)
        if not pref['enabled'] or not pref['calls_enabled'] or pref['consent_version'] != policy.consent():
            raise TestCallRejected('call_consent_missing')
        if policy.blocked(pref, at):
            raise TestCallRejected('quiet_or_busy_hours')
        candidates = call_capable_devices(db, owner_id, policy.v2())
        if len(candidates) != 1:
            raise TestCallRejected('call_device_count_not_one')
        device = candidates[0]

    validator = sender_validator or validate_owner_sender
    if validator(device) != 'ennoic-test':
        raise TestCallRejected('sender_project_mismatch')

    task_id = 'owner-pilot-test-task-' + service.uid()
    cycle_id = 'owner-pilot-test-cycle-' + service.uid()
    lease_owner = 'owner-pilot-test-' + service.uid()
    stamp = datetime.fromtimestamp(at, timezone.utc).isoformat()
    outcome, reserved, marker_claimed = 'rejected', False, False
    try:
        with service.transaction(owner_id) as db:
            if service.mode(db) != 'owner_pilot' or not service.account(db, owner_id):
                raise TestCallRejected('owner_account_ineligible')
            pref = service.preferences(db, owner_id)
            if not pref['enabled'] or not pref['calls_enabled'] or pref['consent_version'] != policy.consent():
                raise TestCallRejected('call_consent_missing')
            candidates = call_capable_devices(db, owner_id, policy.v2())
            if len(candidates) != 1 or candidates[0]['id'] != device['id']:
                raise TestCallRejected('call_device_count_not_one')
            inserted = db.execute('''INSERT INTO reminder_events(id,user_id,cycle_id,conversation_id,kind,text,created_at,published)
                VALUES(?,?,NULL,NULL,'owner_pilot_test_call','Owner-pilot immediate test call attempt claimed.',?,0)
                ON CONFLICT(id) DO NOTHING''', (MARKER_ID, owner_id, at)).rowcount
            if inserted != 1:
                raise TestCallRejected('already_used')
            marker_claimed = True
            due_at = at - pref['delay_seconds']
            db.execute('''INSERT INTO tasks(id,title,description,project,due_date,priority,status,parent_task_id,created_at,updated_at,user_id)
                VALUES(?,?,NULL,NULL,?,'medium','open',NULL,?,?,?)''',
                (task_id, 'Temporary owner-pilot call test', datetime.fromtimestamp(at, timezone.utc).date().isoformat(), stamp, stamp, owner_id))
            db.execute('INSERT INTO reminder_task_settings(task_id,user_id,armed,minute,snoozed_until,calls_used,generation) VALUES(?,?,1,?,?,0,1)',
                (task_id, owner_id, pref['minute'], 0))
            if policy.v2():
                episode_key = datetime.fromtimestamp(at, timezone.utc).strftime('%Y-%m-%dT%H:%M')
                db.execute('INSERT INTO reminder_episodes(user_id,task_ref,episode_key,calls_used,declined) VALUES(?,?,?,0,0)',
                    (owner_id, task_id, episode_key))
                db.execute('''INSERT INTO reminder_cycles(id,user_id,task_id,task_ref,revision,generation,pref_version,remind_at,due_at,posted_at,warning_posted_at,next_call_at,episode_key)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (cycle_id, owner_id, task_id, task_id, 0, 1, pref['version'], at, due_at, at, at, at, episode_key))
            else:
                db.execute('''INSERT INTO reminder_cycles(id,user_id,task_id,task_ref,revision,generation,pref_version,remind_at,due_at,posted_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)''',
                    (cycle_id, owner_id, task_id, task_id, 0, 1, pref['version'], at, due_at, due_at))
            db.execute('''INSERT INTO reminder_jobs(id,cycle_id,kind,run_at,state,lease_owner,lease_until,fence,attempts)
                VALUES(?,?, 'call', ?, 'leased', ?, ?, 1, 1)''',
                ('owner-pilot-test-job:' + cycle_id, cycle_id, at, lease_owner, at + 30))
            job = dict(db.execute('SELECT * FROM reminder_jobs WHERE cycle_id=?', (cycle_id,)).fetchone())

        # This is the sole job considered; no generic claim/tick/reconcile path runs.
        dispatch, reason = worker.reserve(job, at, expected_device_id=device['id'],
            require_single_call_device=True, one_shot=True)
        if dispatch is None:
            return {'result': 'rejected', 'reserved': False, 'reason': reason}
        reserved = True
        send = delivery or FcmTransport()
        try:
            state = worker.deliver(dispatch, at, send, require_device_id=device['id'],
                mark_uncertain_before_send=True, revoke_invalid=False)
        except Exception:
            state = 'unknown'
        outcome = {'sent': 'sent', 'unknown': 'uncertain', 'cancelled': 'rejected'}.get(state, 'rejected')
        return {'result': outcome, 'reserved': True}
    except TestCallRejected as error:
        outcome = 'rejected'
        return {'result': outcome, 'reserved': reserved, 'reason': error.code}
    finally:
        # Deleting the synthetic task cascades its settings and cycle-owned data.
        # The cycle-independent, single-use audit marker remains permanently.
        if marker_claimed:
            try:
                with service.transaction(owner_id) as db:
                    db.execute('DELETE FROM reminder_episodes WHERE user_id=? AND task_ref=?', (owner_id, task_id))
                    db.execute('DELETE FROM reminder_cycles WHERE id=? AND user_id=?', (cycle_id, owner_id))
                    db.execute('DELETE FROM tasks WHERE id=? AND user_id=?', (task_id, owner_id))
                    audit_kind = {'sent': 'owner_pilot_test_sent', 'uncertain': 'owner_pilot_test_uncertain'}.get(outcome, 'owner_pilot_test_call')
                    db.execute('UPDATE reminder_events SET kind=?,text=? WHERE id=? AND user_id=?',
                        (audit_kind, 'Owner-pilot immediate test call outcome: ' + outcome + ('. Reserved.' if reserved else '. Not reserved.'), MARKER_ID, owner_id))
            except Exception:
                # If the database is unavailable, keep the durable marker/cycle so no second attempt can happen.
                pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--run-approved', action='store_true', help='Run the bounded legacy supervised runner')
    actions.add_argument('--send-test-call', action='store_true', help='Attempt the single-use owner-only immediate test call')
    parser.add_argument('--seconds', type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error('Sessions must be bounded to 1–600 seconds.')
    values = load(args.config)
    state = inspect(values)
    if args.send_test_call:
        state['operation'] = 'single-use owner test requested; delivery not attempted yet'
    print(json.dumps(state))
    if not args.run_approved:
        if not args.send_test_call:
            return
    require_live(values, state)
    # No inherited SQLite or alternate account/provider environment may leak in.
    os.environ.pop('ENNOIC_TASK_DB', None)
    for key in list(os.environ):
        if key.startswith('ENNOIC_REMINDER'):
            del os.environ[key]
    os.environ.update(values)
    import database
    from reminders import worker
    try:
        if args.send_test_call:
            try:
                result = execute_test_call(values['ENNOIC_REMINDER_ACCOUNT_IDS'].strip())
            except TestCallRejected as error:
                result = {'result': 'rejected', 'reserved': False, 'reason': error.code}
            print(json.dumps(result), flush=True)
            return
        from reminders.transport import firebase_project
        firebase_project({'user_id':values['ENNOIC_REMINDER_ACCOUNT_IDS'].strip()})
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            result = worker.tick(batch=1)
            print(json.dumps(result), flush=True)
            if result['mode'] != 'owner_pilot' or 'reason' in result:
                break
            time.sleep(min(5, max(0, end-time.monotonic())))
    finally:
        if database._postgres_pool is not None:
            database._postgres_pool.close()
        print('Supervised session stopped. No scheduler was installed.')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('Stopped by operator.')
    except Exception as error:
        # Database/provider errors can contain credentials. Never print their text.
        print('Pilot operation stopped safely: '+type(error).__name__, file=sys.stderr)
        sys.exit(1)
