"""Actual multi-session PostgreSQL validation. Explicit loopback fixture URL only."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import account_store,database,task_store
from reminders import migrations,policy,service,worker,transport,enrollment,public
from tests import test_reminders_postgres as legacy

@unittest.skipUnless(os.environ.get('ENNOIC_REMINDER_TEST_DATABASE_URL'),'No explicit disposable PostgreSQL URL; no connection attempted')
class PublicPostgres(unittest.TestCase):
    cleanup_schema=legacy.RealPostgresReminders.cleanup_schema
    def setUp(self):
        from urllib.parse import urlsplit
        assert urlsplit(os.environ['ENNOIC_REMINDER_TEST_DATABASE_URL']).hostname in {'127.0.0.1','localhost'},'Public tests require isolated loopback PostgreSQL'
        legacy.RealPostgresReminders.setUp(self)
        self.assertTrue(migrations.apply('003_reminder_public'))
        flags=patch.dict(os.environ,{'ENNOIC_REMINDER_V2':'true','ENNOIC_REMINDER_PUBLIC_RELEASE':'true','ENNOIC_REMINDER_AI_APPROVED':'false','ENNOIC_REMINDER_TTS_APPROVED':'false','ENNOIC_REMINDER_CALLS_PER_DAY':'6'})
        flags.start();self.addCleanup(flags.stop)
        service.save_preferences(self.user["id"],{"calls_enabled":True,"consent":policy.consent()})
        with database.connection() as db:
            db.execute('UPDATE reminder_devices SET capabilities=?',(json.dumps({'notifications':True,'telecom':True,'calls':True,'protocol':2}),))

    def task(self):
        return task_store.create_task({'title':'Public PG fixture','due_date':'2026-12-16'},user_id=self.user['id'])

    def test_migration_idempotent_and_rolls_back_new_phase(self):
        self.assertFalse(migrations.apply('003_reminder_public'))
        with database.connection() as db:
            self.assertTrue(db.execute('SELECT id FROM reminder_devices').fetchone())
            with self.assertRaises(Exception):
                with db._connection.transaction():
                    db.execute('ALTER TABLE reminder_cycles ADD COLUMN rollback_probe TEXT')
                    raise RuntimeError('rollback fixture')
            self.assertFalse(db.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='reminder_cycles' AND column_name='rollback_probe'").fetchone())

    def test_simultaneous_reconcile_claims_one_cycle_and_one_delivery(self):
        task=self.task()
        with ThreadPoolExecutor(2) as pool:list(pool.map(public.reconcile,[self.at,self.at]))
        with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:worker.tick(at=self.at,transport=self.sender),range(2)))
        with database.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM reminder_cycles WHERE task_ref=? AND state='planned'",(task['id'],)).fetchone()['n'],1)
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_deliveries').fetchone()['n'],1)

    def test_stage_uniqueness_episode_budget_and_concurrent_call_workers(self):
        task=self.task();cycle=service.arm(self.user['id'],task['id'],snooze=self.at)
        with service.transaction() as db:
            device=dict(db.execute('SELECT * FROM reminder_devices').fetchone())
        worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:first=db.execute('SELECT id FROM reminder_deliveries WHERE stage=0').fetchone()['id']
        service.posted(device,first,self.at)
        self.at+=1800
        worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:warning=db.execute('SELECT id FROM reminder_deliveries WHERE stage=1').fetchone()['id']
        service.posted(device,warning,self.at);self.at+=900
        with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:worker.tick(at=self.at,transport=self.sender),range(2)))
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations').fetchone()['n'],1)
            self.assertEqual(db.execute('SELECT calls_used FROM reminder_episodes').fetchone()['calls_used'],1)
            invite=dict(db.execute('SELECT * FROM reminder_invitations').fetchone())
        service.invitation_action(device,invite['id'],'missed',self.at);self.at+=10800
        with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:worker.tick(at=self.at,transport=self.sender),range(2)))
        with database.connection() as db:self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations').fetchone()['n'],2)

    def test_task_auth_triggers_preserved_and_cross_account_not_readable(self):
        task=self.task();cycle=service.arm(self.user['id'],task['id'],snooze=self.at)
        task_store.update_task(task['id'],{'due_date':'2026-12-25'},user_id=self.user['id'])
        with database.connection() as db:self.assertEqual(db.execute('SELECT state FROM reminder_cycles WHERE id=?',(cycle,)).fetchone()['state'],'cancelled')
        account_store.update_password(self.user['id'],'new-fixture-password-123')
        with self.assertRaises(PermissionError):service.authenticate(self.native_token)

    def test_events_append_once_concurrently_with_no_conversation_per_reminder(self):
        task=self.task();cycle=service.arm(self.user['id'],task['id'],snooze=self.at)
        with service.transaction() as db:
            c=service.context(db,cycle)[0];public.event(db,c,'call_missed','Reminder call was not answered.','pg-event-fixture')
        with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:public.flush_events(),range(2)))
        chats=account_store.list_conversations(self.user['id'])
        self.assertEqual(len(chats),1)
        self.assertEqual(sum(m.get('event_id')=='pg-event-fixture' for m in chats[0]['messages']),1)

    def test_different_users_do_not_serialize_behind_global_runtime_write_lock(self):
        from threading import Event
        other=account_store.create_user('second-public-pg@example.invalid','second-public-password-123');account_store.verify_email(other['id'])
        acquired=Event()
        def second_user():
            with service.transaction(other['id']):acquired.set()
        with ThreadPoolExecutor(1) as pool:
            with service.transaction(self.user['id']):
                future=pool.submit(second_user)
                self.assertTrue(acquired.wait(2),'Unrelated user must not wait for a global exclusive lock')
            future.result(timeout=5)
