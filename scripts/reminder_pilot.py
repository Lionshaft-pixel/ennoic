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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--run-approved', action='store_true', help='REAL delivery, only after explicit owner test approval')
    parser.add_argument('--seconds', type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error('Sessions must be bounded to 1–600 seconds.')
    values = load(args.config)
    state = inspect(values)
    print(json.dumps(state))
    if not args.run_approved:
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
    from reminders.transport import firebase_project
    firebase_project({'user_id':values['ENNOIC_REMINDER_ACCOUNT_IDS'].strip()})
    end = time.monotonic() + args.seconds
    try:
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
