"""Explicit reminder migration/control/tick CLI. Defaults never select a database."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    target=parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--local-db', type=Path, help='Explicit disposable SQLite file; does not read .env')
    target.add_argument('--release-database', action='store_true', help='Use manually exported DATABASE_URL; requires release acknowledgement')
    parser.add_argument('--acknowledge-release-operation', action='store_true')
    parser.add_argument('command', choices=['migrate','migrate-public','status','off','shadow','normal_only','owner_pilot','limited','tick','evaluate'])
    args=parser.parse_args()
    if args.local_db:
        selected=args.local_db.resolve()
        if selected==Path(__file__).resolve().parents[1]/'tasks.sqlite3':
            parser.error('The application SQLite file is forbidden for the local helper.')
        os.environ['ENNOIC_TASK_DB']=str(selected)
    elif not args.acknowledge_release_operation or not os.environ.get('DATABASE_URL') or os.environ.get('ENNOIC_TASK_DB'):
        parser.error('Release operations require explicit acknowledgement and an externally configured PostgreSQL database.')
    from reminders import migrations, service, worker
    import database
    if args.command in {'migrate','migrate-public'}:
        if args.local_db:
            import account_store
            account_store.initialize()
        first=migrations.apply()
        second=migrations.apply('003_reminder_public') if args.command=='migrate-public' else False
        print(json.dumps({'migrated':first or second,'public_migration':second,'delivery':'unchanged; disabled unless separately approved'}))
    elif args.command in {'off','shadow','normal_only','owner_pilot','limited'}:
        service.set_mode(args.command)
        print(json.dumps({'mode':args.command,'note':'No invitation sent. Deployment and account gates remain independent.'}))
    elif args.command=='tick':
        print(json.dumps(worker.tick()))
    elif args.command=='evaluate':
        print(json.dumps(worker.shadow()))
    else:
        with database.connection() as db:
            print(json.dumps({'mode':service.mode(db),'pending_jobs':db.execute("SELECT COUNT(*) AS n FROM reminder_jobs WHERE state='pending'").fetchone()['n']}))


if __name__=='__main__':
    try:
        main()
    finally:
        import database
        if database._postgres_pool is not None:
            database._postgres_pool.close()
