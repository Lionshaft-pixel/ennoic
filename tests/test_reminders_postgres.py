"""Optional real multi-session PostgreSQL tests. Never use DATABASE_URL implicitly.

Set ENNOIC_REMINDER_TEST_DATABASE_URL to a dedicated disposable PostgreSQL DB.
Each test owns a randomly named schema and drops only that exact schema.
"""
import json
import os
import secrets
from datetime import datetime, timezone
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet
import account_store
import database
import task_store
from reminders import migrations,policy,service,worker,transport


@unittest.skipUnless(os.environ.get('ENNOIC_REMINDER_TEST_DATABASE_URL'),'Dedicated PostgreSQL test URL is not configured; no database connection attempted')
class RealPostgresReminders(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg_pool import ConnectionPool
        url=os.environ['ENNOIC_REMINDER_TEST_DATABASE_URL']
        if url==os.environ.get('DATABASE_URL'):
            self.skipTest('Test URL must differ from the application DATABASE_URL.')
        self.schema='ennoic_reminder_test_'+secrets.token_hex(10)
        self.admin=psycopg.connect(url,autocommit=True)
        self.admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup_schema)
        def configure(connection):
            connection.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(self.schema)));connection.commit()
        self.pool=ConnectionPool(url,min_size=0,max_size=4,configure=configure,open=True,kwargs={'row_factory':psycopg.rows.dict_row})
        self.addCleanup(self.pool.close)
        pool_patch=patch.object(database,'_postgres_pool',self.pool);pool_patch.start();self.addCleanup(pool_patch.stop)
        env=patch.dict(os.environ,{'DATABASE_URL':url,'ENNOIC_TASK_DB':'','ENNOIC_REMINDERS_ENABLED':'false','ENNOIC_REMINDER_CALLS_ENABLED':'true','ENNOIC_REMINDER_CALL_COOLDOWN':'60','ENNOIC_REMINDER_ENCRYPTION_KEY':Fernet.generate_key().decode()});env.start();self.addCleanup(env.stop)
        account_store.initialize();migrations.apply()
        self.user=account_store.create_user('postgres-fixture@example.invalid','postgres-fixture-password-123');account_store.verify_email(self.user['id'])
        os.environ['ENNOIC_REMINDERS_ENABLED']='true';os.environ['ENNOIC_REMINDER_ACCOUNT_IDS']=self.user['id']
        self.at=int(datetime(2026,12,17,18,0,tzinfo=timezone.utc).timestamp())
        clock=patch('reminders.service.now',return_value=self.at);clock.start();self.addCleanup(clock.stop)
        service.set_mode('owner_pilot')
        service.save_preferences(self.user['id'],{'enabled':True,'calls_enabled':True,'consent':policy.CONSENT,'zone':'UTC','blocked':[]})
        self.native_token=secrets.token_urlsafe(32)
        with service.transaction() as db:
            db.execute('INSERT INTO reminder_devices(id,user_id,token_hash,fcm,auth_version,generation,capabilities,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?)',('fixture-device',self.user['id'],service.digest(self.native_token),transport.encrypt('not-real-fcm'),0,'g',json.dumps({'notifications':True,'telecom':True,'calls':True}),self.at,self.at))
        self.sender=transport.SimulationTransport()

    def cleanup_schema(self):
        from psycopg import sql
        assert self.schema.startswith('ennoic_reminder_test_') and len(self.schema)==41
        self.admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
        self.admin.close()

    def test_concurrent_claims_and_task_trigger(self):
        task=task_store.create_task({'title':'PostgreSQL fixture','due_date':'2026-12-17'},user_id=self.user['id'])
        cycle=service.arm(self.user['id'],task['id'],snooze=self.at+60)
        with database.connection() as db:db.execute('UPDATE reminder_jobs SET run_at=? WHERE cycle_id=?',(self.at+90000,cycle))
        # Claim fencing uses independent pooled server connections.
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda who:worker.claim(self.at+90000,who),('worker-a','worker-b')))
        self.assertEqual(sum(row is not None for row in results),1)
        task_store.set_task_status(task['id'],'completed',user_id=self.user['id'])
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT state FROM reminder_jobs WHERE cycle_id=?',(cycle,)).fetchone()['state'],'cancelled')
            self.assertEqual(db.execute('SELECT reminder_revision FROM tasks WHERE id=?',(task['id'],)).fetchone()['reminder_revision'],1)
        self.assertFalse(self.sender.messages)

    def normal_cycle(self, title='Concurrent PostgreSQL fixture'):
        task=task_store.create_task({'title':title,'due_date':'2026-12-17'},user_id=self.user['id'])
        return task,service.arm(self.user['id'],task['id'])

    def post_normals(self):
        worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:
            device=dict(db.execute("SELECT * FROM reminder_devices WHERE id='fixture-device'").fetchone())
            deliveries=[dict(row) for row in db.execute('SELECT * FROM reminder_deliveries').fetchall()]
        for row in deliveries:service.posted(device,row['id'],self.at)
        return device,self.at+6*3600

    def test_concurrent_dispatch_and_daily_budget_are_atomic(self):
        self.assertFalse(migrations.apply())
        self.normal_cycle('One');self.normal_cycle('Two')
        device,call_at=self.post_normals()
        with patch.dict(os.environ,{'ENNOIC_REMINDER_CALLS_PER_DAY':'1'}):
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda _:worker.tick(at=call_at,transport=self.sender),range(2)))
        invitations=[item for item in self.sender.messages if item['payload']['type']=='invite']
        self.assertEqual(len(invitations),1)
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations').fetchone()['n'],1)
            self.assertEqual(db.execute('SELECT SUM(calls_used) AS n FROM reminder_task_settings').fetchone()['n'],1)
        # A restart cannot replay the reserved effect or reset the rolling budget.
        worker.tick(at=call_at+1,transport=self.sender)
        self.assertEqual(len([x for x in self.sender.messages if x['payload']['type']=='invite']),1)

    def test_task_completion_racing_reservation_denies_answer(self):
        task,cycle=self.normal_cycle();device,call_at=self.post_normals()
        job=worker.claim(call_at,'postgres-race-worker');self.assertIsNotNone(job)
        with ThreadPoolExecutor(max_workers=2) as pool:
            reservation=pool.submit(worker.reserve,job,call_at)
            completion=pool.submit(task_store.set_task_status,task['id'],'completed',user_id=self.user['id'])
            reservation.result();completion.result()
        with database.connection() as db:
            self.assertIn(db.execute('SELECT state FROM reminder_jobs WHERE id=?',(job['id'],)).fetchone()['state'],{'cancelled','done'})
            rows=db.execute('SELECT id,state FROM reminder_invitations').fetchall()
            for row in rows:self.assertEqual(row['state'],'cancelled')
        for row in rows:
            with self.assertRaises(ValueError):service.invitation_action(device,row['id'],'answer',call_at)
        self.assertFalse([x for x in self.sender.messages if x['payload']['type']=='invite'])

    def test_kill_switch_racing_answer_revokes_renewal(self):
        self.normal_cycle();device,call_at=self.post_normals();worker.tick(at=call_at,transport=self.sender)
        invitation=next(x['payload']['id'] for x in self.sender.messages if x['payload']['type']=='invite')
        service.invitation_action(device,invitation,'prepare',call_at)
        def answer():
            try:return service.invitation_action(device,invitation,'answer',call_at)
            except ValueError:return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            response=pool.submit(answer);stop=pool.submit(service.set_mode,'off');response.result();stop.result()
        with self.assertRaises(ValueError):service.invitation_action(device,invitation,'renew',call_at+1)
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT state FROM reminder_invitations WHERE id=?',(invitation,)).fetchone()['state'],'cancelled')

    def test_native_call_query_budget_and_locks(self):
        self.normal_cycle();_,call_at=self.post_normals();worker.tick(at=call_at,transport=self.sender)
        invitation=next(x['payload']['id'] for x in self.sender.messages if x['payload']['type']=='invite')
        original=database.PostgresConnection.execute; statements=[]
        def measured(db,statement,args=()):
            statements.append(statement)
            return original(db,statement,args)
        with patch.object(database.PostgresConnection,'execute',measured),patch('reminders.service.now',return_value=call_at):
            response=service.native_invitation_action(self.native_token,invitation,'prepare')
        self.assertEqual(response,{'state':'ringing','lease_until':call_at+5})
        # BEGIN, runtime lock, bearer+account lock, joined snapshot, mutation.
        self.assertEqual(len(statements),5)
        self.assertIn('reminder_control',statements[1]);self.assertIn('FOR UPDATE',statements[1])
        self.assertIn('FOR UPDATE OF u',statements[2])

    def test_native_prepare_racing_completion_is_revoked(self):
        task,_=self.normal_cycle();_,call_at=self.post_normals();worker.tick(at=call_at,transport=self.sender)
        invitation=next(x['payload']['id'] for x in self.sender.messages if x['payload']['type']=='invite')
        def prepare():
            try:return service.native_invitation_action(self.native_token,invitation,'prepare')
            except ValueError:return None
        with patch('reminders.service.now',return_value=call_at),ThreadPoolExecutor(max_workers=2) as pool:
            prepared=pool.submit(prepare)
            completed=pool.submit(task_store.set_task_status,task['id'],'completed',user_id=self.user['id'])
            prepared.result();completed.result()
            with self.assertRaises(ValueError):service.native_invitation_action(self.native_token,invitation,'answer')
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT state FROM reminder_invitations WHERE id=?',(invitation,)).fetchone()['state'],'cancelled')

    def test_native_answer_racing_kill_cannot_renew(self):
        self.normal_cycle();_,call_at=self.post_normals();worker.tick(at=call_at,transport=self.sender)
        invitation=next(x['payload']['id'] for x in self.sender.messages if x['payload']['type']=='invite')
        def answer():
            try:return service.native_invitation_action(self.native_token,invitation,'answer')
            except ValueError:return None
        with patch('reminders.service.now',return_value=call_at),ThreadPoolExecutor(max_workers=2) as pool:
            response=pool.submit(answer);stopped=pool.submit(service.set_mode,'off')
            response.result();stopped.result()
            with self.assertRaises(ValueError):service.native_invitation_action(self.native_token,invitation,'renew')
