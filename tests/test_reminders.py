"""No-network integration tests against disposable real-account/task fixtures."""
import base64
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, date
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import app
import account_store
import database
import task_store
from scripts import reminder_pilot
from reminders import migrations, policy, service, worker, transport

BASE = int(datetime(2026, 12, 16, 23, 59, tzinfo=timezone.utc).timestamp())


class ReminderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.environment = patch.dict(os.environ, {"ENNOIC_TASK_DB": str(self.root/"fixture.sqlite3"),
            "ENNOIC_REMINDERS_ENABLED":"false", "ENNOIC_REMINDER_CALLS_ENABLED":"true",
            "ENNOIC_REMINDER_ACCOUNT_IDS":"", "ENNOIC_REMINDER_SEND_APPROVED":"false",
            "ENNOIC_REMINDER_ENCRYPTION_KEY":Fernet.generate_key().decode(),
            "ENNOIC_REMINDER_SIGNING_KEY":str(self.root/"fixture.pem"),
            "ENNOIC_REMINDER_ORIGIN":"https://fixture.ennoic.invalid", "ENNOIC_REMINDER_CALLS_PER_DAY":"6",
            "ENNOIC_REMINDER_CALL_COOLDOWN":"60", "ENNOIC_REMINDER_CALLS_PER_TASK":"1"})
        self.environment.start(); self.addCleanup(self.environment.stop)
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        (self.root/"fixture.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        app.app.config.update(TESTING=True,WTF_CSRF_ENABLED=False,RATELIMIT_ENABLED=False)
        app.limiter.enabled=False; app._initialized_databases.clear()
        account_store.initialize()
        self.user=account_store.create_user("reminder-fixture@example.invalid","fixture-password-123")
        self.other=account_store.create_user("other-fixture@example.invalid","fixture-password-123")
        account_store.verify_email(self.user["id"]); account_store.verify_email(self.other["id"])
        self.assertTrue(migrations.apply())
        os.environ["ENNOIC_REMINDERS_ENABLED"]="true"
        os.environ["ENNOIC_REMINDER_ACCOUNT_IDS"]=self.user["id"]
        self.at=BASE
        clock=patch("reminders.service.now", side_effect=lambda:self.at);clock.start();self.addCleanup(clock.stop)
        self.client=app.app.test_client()
        self.assertEqual(self.client.post('/auth/login',data={'email':self.user['email'],'password':'fixture-password-123'}).status_code,302)
        service.set_mode("owner_pilot")
        service.save_preferences(self.user["id"], {"enabled":True,"calls_enabled":True,"consent":policy.CONSENT,"zone":"UTC","minute":1439,"delay_seconds":60,"blocked":[]})
        self.native_token=service.uid();self.device_id=service.uid()
        with service.transaction() as db:
            db.execute("INSERT INTO reminder_devices(id,user_id,token_hash,fcm,auth_version,generation,capabilities,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?)",(self.device_id,self.user["id"],service.digest(self.native_token),transport.encrypt("fixture-fcm-token-not-real"),0,"fixture-generation",json.dumps({"notifications":True,"telecom":True,"calls":True,"full_screen":False}),BASE,BASE))
        self.bound=service.authenticate(self.native_token)
        self.sender=transport.SimulationTransport()

    def cycle(self, title="Fixture task", parent=None):
        task=task_store.create_task({"title":title,"due_date":"2026-12-16","parent_task_id":parent},user_id=self.user["id"])
        cycle=service.arm(self.user["id"],task["id"])
        return task,cycle

    def delivered(self):
        task,cycle=self.cycle()
        worker.tick(at=self.at,transport=self.sender)
        payload=next(item['payload'] for item in reversed(self.sender.messages) if item['payload']['type']=='reminder')
        self.assertEqual(payload["type"],"reminder")
        service.posted(self.bound,payload["id"],self.at)
        self.at=BASE+61
        return task,cycle

    def invitation(self):
        task,cycle=self.delivered();worker.tick(at=self.at,transport=self.sender)
        packet=self.sender.messages[-1]["payload"]
        self.assertEqual(packet["type"],"invite")
        return task,cycle,packet["id"]

    def test_migration_idempotent_and_private_poc_absent(self):
        self.assertFalse(migrations.apply())
        with database.connection() as db:
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'call_poc_%'").fetchall())

    def test_defaults_hidden_and_no_provider_or_migration_at_startup(self):
        with patch.dict(os.environ,{"ENNOIC_REMINDERS_ENABLED":"false"}):
            with patch("reminders.transport.FcmTransport.send") as send:
                self.assertEqual(self.client.get('/api/reminders/settings').status_code,404)
                self.assertEqual(worker.tick()["processed"],0);send.assert_not_called()
                self.assertNotIn(b'reminder-preferences',self.client.get('/settings').data)

    def test_other_account_denied_and_task_isolation(self):
        task,cycle=self.cycle()
        other_client=app.app.test_client()
        self.assertEqual(other_client.post('/auth/login',data={'email':self.other['email'],'password':'fixture-password-123'}).status_code,302)
        self.assertEqual(other_client.get('/api/reminders/settings').status_code,404)
        with service.transaction() as db:
            with self.assertRaises(LookupError):service.acknowledge(db,self.other['id'],cycle,self.at)
        with self.assertRaises(LookupError):service.arm(self.other['id'],task['id'])

    def test_consent_required_and_strict_validation(self):
        service.save_preferences(self.user['id'],{'calls_enabled':False})
        with self.assertRaises(ValueError):service.save_preferences(self.user['id'],{'calls_enabled':True})
        for data in ({'zone':'invalid/nowhere'},{'delay_seconds':0},{'enabled':1},{'blocked':[{'start':1}]}):
            with self.assertRaises(ValueError):service.save_preferences(self.user['id'],data)

    def test_normal_receipt_delay_and_overdue_all_required(self):
        task,cycle=self.cycle();worker.tick(at=self.at,transport=self.sender)
        self.at=BASE+61;worker.tick(at=self.at,transport=self.sender)
        self.assertEqual(len(self.sender.messages),1)
        service.posted(self.bound,self.sender.messages[0]['payload']['id'],self.at)
        worker.tick(at=self.at,transport=self.sender);self.assertEqual(len(self.sender.messages),1)
        self.at+=60;worker.tick(at=self.at,transport=self.sender)
        self.assertEqual(self.sender.messages[-1]['payload']['type'],'invite')

    def test_answer_is_ack_not_task_completion_and_lease_renews(self):
        task,cycle,invite=self.invitation()
        self.assertEqual(service.invitation_action(self.bound,invite,'prepare',self.at)['state'],'ringing')
        self.assertEqual(service.invitation_action(self.bound,invite,'answer',self.at)['state'],'answered')
        self.at+=2
        self.assertEqual(service.invitation_action(self.bound,invite,'renew',self.at)['state'],'answered')
        self.assertEqual(task_store.get_task(task['id'],user_id=self.user['id'])['status'],'open')
        self.assertEqual(service.invitation_action(self.bound,invite,'ended',self.at)['state'],'ended')
        self.assertEqual(service.invitation_action(self.bound,invite,'ended',self.at)['state'],'ended')

    def test_complete_delete_reschedule_cancel_before_ringing(self):
        for action in ('complete','delete','postpone'):
            self.at=BASE
            task,cycle,invite=self.invitation()
            if action=='complete':task_store.set_task_status(task['id'],'completed',user_id=self.user['id'])
            elif action=='delete':task_store.delete_task(task['id'],user_id=self.user['id'])
            else:task_store.update_task(task['id'],{'due_date':'2026-12-20'},user_id=self.user['id'])
            with self.assertRaises(ValueError):service.invitation_action(self.bound,invite,'prepare',self.at)
            with database.connection() as db:
                self.assertEqual(db.execute('SELECT state FROM reminder_invitations WHERE id=?',(invite,)).fetchone()['state'],'cancelled')
            # Each independent scenario is outside the test cooldown.
            with database.connection() as db:db.execute('UPDATE reminder_invitations SET issued=?',(BASE-86401,))

    def test_revision_not_exposed_and_parent_delete_cancels_subtask(self):
        parent,_=self.cycle('Parent');child,cycle=self.cycle('Child',parent['id'])
        self.assertNotIn('reminder_revision',child)
        task_store.delete_task(parent['id'],user_id=self.user['id'])
        with database.connection() as db:self.assertEqual(db.execute('SELECT state FROM reminder_cycles WHERE id=?',(cycle,)).fetchone()['state'],'cancelled')

    def test_acknowledgement_and_snooze_cancel_old_invitation(self):
        task,cycle,invite=self.invitation()
        with service.transaction() as db:service.acknowledge(db,self.user['id'],cycle,self.at)
        with self.assertRaises(ValueError):service.invitation_action(self.bound,invite,'answer',self.at)
        new_cycle=service.arm(self.user['id'],task['id'],snooze=self.at+900)
        self.assertNotEqual(cycle,new_cycle)
        with database.connection() as db:self.assertEqual(db.execute('SELECT remind_at FROM reminder_cycles WHERE id=?',(new_cycle,)).fetchone()['remind_at'],self.at+900)
        fresh=self.client.post('/api/reminders/tasks/'+task['id'],json={'armed':True,'snooze_seconds':600})
        self.assertEqual(fresh.status_code,200)
        with database.connection() as db:self.assertGreaterEqual(db.execute('SELECT remind_at FROM reminder_cycles WHERE id=?',(fresh.json['cycle_id'],)).fetchone()['remind_at'],self.at+600)

    def test_quiet_busy_permission_and_call_flag(self):
        task,cycle=self.delivered()
        with patch.dict(os.environ,{'ENNOIC_REMINDER_CALLS_ENABLED':'false'}):
            worker.tick(at=self.at,transport=self.sender)
        self.assertEqual(len(self.sender.messages),1)
        # Pure interval rules include start weekday across midnight.
        pref={'zone':'UTC','busy_until':0,'blocked_json':json.dumps([{'days':[2],'start':1320,'end':480}])}
        self.assertTrue(policy.blocked(pref,BASE+61))
        pref['busy_until']=BASE+1000;pref['blocked_json']='[]';self.assertTrue(policy.blocked(pref,BASE+61))
        with service.transaction() as db:
            db.execute('UPDATE reminder_devices SET capabilities=? WHERE id=?',(json.dumps({'notifications':False}),self.device_id))
            self.assertIsNone(service.active_device(db,self.user['id'],calling=True))

    def test_rolling_quota_and_task_budget_survive_delete(self):
        self.invitation()
        with patch.dict(os.environ,{'ENNOIC_REMINDER_CALLS_PER_DAY':'1'}):
            self.at=BASE
            task,cycle=self.delivered();result=worker.tick(at=self.at,transport=self.sender)
            self.assertIn('quota_or_cooldown',result['reasons'])
        with database.connection() as db:self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations').fetchone()['n'],1)

    def test_concurrent_workers_send_one_normal_and_one_call(self):
        task,cycle=self.cycle()
        with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda _:worker.tick(at=self.at,transport=self.sender),range(2)))
        self.assertEqual(len(self.sender.messages),1)
        service.posted(self.bound,self.sender.messages[0]['payload']['id'],self.at);self.at+=61
        with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda _:worker.tick(at=self.at,transport=self.sender),range(2)))
        self.assertEqual(len(self.sender.messages),2)

    def test_uncertain_send_is_never_retried(self):
        class Lost:
            def send(self,*args):raise TimeoutError()
        self.cycle();worker.tick(at=self.at,transport=Lost())
        worker.tick(at=self.at+100,transport=self.sender);self.assertFalse(self.sender.messages)
        with database.connection() as db:self.assertEqual(db.execute('SELECT state FROM reminder_deliveries').fetchone()['state'],'unknown')

    def test_crashed_reserved_send_and_stale_worker_fencing(self):
        self.cycle();job=worker.claim(self.at,'crashed')
        fresh=worker.claim(self.at+31,'replacement')
        self.assertEqual(worker.reserve(job,self.at+31)[1],'lease_lost')
        dispatch,_=worker.reserve(fresh,self.at+31)
        self.assertIsNotNone(dispatch)  # Crash here: reserved effect persists, no replay.
        worker.tick(at=self.at+90,transport=self.sender);self.assertFalse(self.sender.messages)

    def test_logout_password_reset_and_kill_switch_block_answer(self):
        task,cycle,invite=self.invitation()
        service.set_mode('off')
        with self.assertRaises(ValueError):service.invitation_action(self.bound,invite,'answer',self.at)
        service.set_mode('owner_pilot')
        account_store.update_password(self.user['id'],'another-fixture-password-123')
        with self.assertRaises(PermissionError):service.authenticate(self.native_token)

    def test_logout_revokes_while_hard_flag_off_and_unmigrated_logout_is_safe(self):
        task,cycle,invite=self.invitation()
        with patch.dict(os.environ,{'ENNOIC_REMINDERS_ENABLED':'false'}):
            self.assertEqual(self.client.post('/auth/logout').status_code,302)
        with self.assertRaises(PermissionError):service.authenticate(self.native_token)
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT revoked FROM reminder_devices WHERE id=?',(self.device_id,)).fetchone()['revoked'],1)
            self.assertEqual(db.execute('SELECT state FROM reminder_invitations WHERE id=?',(invite,)).fetchone()['state'],'cancelled')
        with patch.dict(os.environ,{'ENNOIC_TASK_DB':str(self.root/'unmigrated.sqlite3'),'ENNOIC_REMINDERS_ENABLED':'false'}):
            account_store.initialize()
            service.revoke_user('unmigrated-fixture')
            with database.connection() as db:
                self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'reminder_%'").fetchall())

    def test_browser_csrf_and_bearer_scope(self):
        app.app.config['WTF_CSRF_ENABLED']=True
        response=self.client.post('/api/reminders/settings',json={'enabled':False})
        self.assertEqual(response.status_code,400)
        # Browser cookies do not authenticate native APIs.
        self.assertEqual(self.client.post('/api/reminders/native/device/sync',json={}).status_code,401)
        outsider=app.app.test_client()
        self.assertEqual(outsider.post('/api/tasks',headers={'Authorization':'Bearer '+self.native_token},json={'title':'Forbidden'}).status_code,400)

    def test_pairing_browser_alias_is_rate_limited(self):
        app.limiter.enabled=True
        app.app.config['RATELIMIT_ENABLED']=True
        self.addCleanup(setattr,app.limiter,'enabled',False)
        self.addCleanup(app.app.config.update,RATELIMIT_ENABLED=False)
        app.limiter.reset()
        for _ in range(30):
            response=self.client.post('/reminders/pair',data={'code':'UNAVAILABLE','approve':'yes'})
            self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.post('/reminders/pair',data={'code':'UNAVAILABLE','approve':'yes'}).status_code,429)

    def test_pairing_expiry_approval_single_use_and_device_replacement(self):
        response=self.client.post('/api/reminders/native/pair/start',json={'fcm_token':'fixture-device-token-not-real'})
        self.assertEqual(response.status_code,200);pair=response.json
        payload={**pair,'native_consent':True,'capabilities':{'notifications':True,'telecom':True,'calls':True,'full_screen':False}}
        self.assertEqual(self.client.post('/api/reminders/native/pair/claim',json=payload).status_code,202)
        self.assertEqual(self.client.post('/reminders/pair',data={'code':pair['code'],'approve':'yes'}).status_code,200)
        result=self.client.post('/api/reminders/native/pair/claim',json=payload)
        self.assertEqual(result.status_code,200)
        with self.assertRaises(PermissionError):service.authenticate(self.native_token)
        self.assertEqual(self.client.post('/api/reminders/native/pair/claim',json=payload).status_code,404)

    def test_browser_paste_preserves_native_code_and_completes_pairing_delivery_off(self):
        service.set_mode('off')
        service.save_preferences(self.user['id'],{'enabled':False,'calls_enabled':False})
        class CodeInput(HTMLParser):
            attributes = None
            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if tag == 'input' and values.get('name') == 'code':
                    self.attributes = values
        for path in ('/reminders/pair', '/api/reminders/pair'):
            form = self.client.get(path)
            self.assertEqual(form.status_code, 200)
            parser = CodeInput(); parser.feed(form.get_data(as_text=True))
            self.assertIsNotNone(parser.attributes)
            attrs = parser.attributes
            pair = self.client.post('/api/reminders/native/pair/start',json={'fcm_token':'fixture-device-token-not-real'}).json
            # Browser paste obeys maxlength; direct POST alone missed truncation.
            pasted = pair['code'][:int(attrs['maxlength'])]
            self.assertEqual(pasted, pair['code'])
            self.assertEqual(int(attrs['minlength']), len(pair['code']))
            self.assertTrue(re.fullmatch(attrs['pattern'], pasted))
            approval = self.client.post(path,data={'code':pasted,'approve':'yes'})
            self.assertIn(b'Approval saved.', approval.data)
            result = self.client.post('/api/reminders/native/pair/claim',json={**pair,'native_consent':True,
                'capabilities':{'notifications':True,'telecom':True,'calls':True,'full_screen':False}})
            self.assertEqual(result.status_code, 200)
            with database.connection() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_pairs').fetchone()['n'], 0)
        self.assertFalse(self.sender.messages)
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_deliveries').fetchone()['n'],0)

    def test_pairing_installed_android_code_contract_and_real_expiry_while_delivery_off(self):
        service.set_mode('off')
        service.save_preferences(self.user['id'],{'enabled':False,'calls_enabled':False})
        def start():
            response=self.client.post('/api/reminders/native/pair/start',json={'fcm_token':'fixture-device-token-not-real'})
            self.assertEqual(response.status_code,200)
            pair=response.json
            # v0.4.1's unchanged PairingCodePolicy is the client wire contract.
            self.assertRegex(pair['code'],r'\A[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{10}\Z')
            self.assertEqual(pair['expires'],self.at+300)
            with database.connection() as db:
                row=db.execute('SELECT expires FROM reminder_pairs WHERE id=?',(pair['pair_id'],)).fetchone()
                self.assertEqual(row['expires'],pair['expires'])
            return pair
        def claim(pair):
            return self.client.post('/api/reminders/native/pair/claim',json={**pair,'native_consent':True,
                'capabilities':{'notifications':True,'telecom':True,'calls':True,'full_screen':False}})
        pair=start()
        self.at=pair['expires']-1
        approved=self.client.post('/reminders/pair',data={'code':pair['code'],'approve':'yes'})
        self.assertIn(b'Approval saved',approved.data)
        self.assertEqual(claim(pair).status_code,200)
        pair=start()
        self.client.post('/reminders/pair',data={'code':pair['code'],'approve':'yes'})
        self.at=pair['expires']
        self.assertEqual(claim(pair).status_code,404)
        with database.connection() as db:
            pref=service.preferences(db,self.user['id'])
            self.assertFalse(pref['enabled']);self.assertFalse(pref['calls_enabled'])
            self.assertEqual(service.mode(db),'off')
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations').fetchone()['n'],0)
        self.assertFalse(self.sender.messages)

    def test_date_only_dst_gap_fold_and_strict_minutes(self):
        remind,due=policy.schedule('2026-03-08',150,'America/New_York')
        self.assertEqual(datetime.fromtimestamp(remind,timezone.utc).hour,7)
        self.assertEqual(datetime.fromtimestamp(remind,policy.zone('America/New_York')).hour,3)
        first=policy.local_timestamp(date(2026,11,1),90,policy.zone('America/New_York'))
        self.assertEqual(datetime.fromtimestamp(first,timezone.utc).hour,5)
        self.assertGreater(due,remind)

    def test_without_send_approval_worker_does_not_reserve(self):
        self.cycle()
        with patch('reminders.transport.FcmTransport.send') as send:
            self.assertEqual(worker.tick(at=self.at)['reason'],'delivery_not_approved');send.assert_not_called()
        with database.connection() as db:self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_deliveries').fetchone()['n'],0)

    def test_receipt_idempotency_and_call_expiry(self):
        task,cycle=self.cycle();worker.tick(at=self.at,transport=self.sender)
        delivery=self.sender.messages[0]['payload']['id']
        service.posted(self.bound,delivery,self.at);service.posted(self.bound,delivery,self.at+10)
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT posted_at FROM reminder_cycles WHERE id=?',(cycle,)).fetchone()['posted_at'],BASE)
            self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM reminder_jobs WHERE kind='call'").fetchone()['n'],1)
        self.at+=61;worker.tick(at=self.at,transport=self.sender)
        invite=self.sender.messages[-1]['payload']['id']
        with self.assertRaises(ValueError):service.invitation_action(self.bound,invite,'prepare',self.at+30)

    def test_shadow_is_read_only_and_retains_jobs(self):
        service.set_mode('shadow');self.cycle()
        with database.connection() as db:before=[dict(r) for r in db.execute('SELECT * FROM reminder_jobs')]
        self.assertEqual(worker.shadow(self.at)['reasons'],{'eligible':1})
        worker.tick(at=self.at,transport=self.sender);self.assertFalse(self.sender.messages)
        with database.connection() as db:self.assertEqual(before,[dict(r) for r in db.execute('SELECT * FROM reminder_jobs')])

    def test_after_prepare_revocation_and_stale_backlog(self):
        task,cycle,invite=self.invitation()
        service.invitation_action(self.bound,invite,'prepare',self.at)
        service.save_preferences(self.user['id'],{'calls_enabled':False})
        with self.assertRaises(ValueError):service.invitation_action(self.bound,invite,'renew',self.at+1)
        self.at=BASE;task,cycle=self.cycle('Stale fixture')
        previous=len(self.sender.messages);worker.tick(at=self.at+7201,transport=self.sender)
        # An advisory cancellation may be sent, but no stale reminder or new call.
        self.assertTrue(all(m['payload']['type']=='cancel' for m in self.sender.messages[previous:]))

    def test_native_ack_and_capability_revocation(self):
        task,cycle=self.delivered();delivery=self.sender.messages[0]['payload']['id']
        anonymous=app.app.test_client();headers={'Authorization':'Bearer '+self.native_token}
        result=anonymous.post('/api/reminders/native/deliveries/'+delivery+'/ack',headers=headers,json={})
        self.assertEqual(result.status_code,200)
        self.assertEqual(task_store.get_task(task['id'],user_id=self.user['id'])['status'],'open')
        self.assertEqual(anonymous.post('/api/tasks',headers=headers,json={'title':'Unauthorized'}).status_code,401)
        caps={'notifications':False,'telecom':True,'calls':False,'full_screen':False}
        self.assertEqual(anonymous.post('/api/reminders/native/device/sync',headers=headers,json={'capabilities':caps}).status_code,200)
        with database.connection() as db:self.assertIsNone(service.active_device(db,self.user['id'],calling=True))

    def test_invalid_device_and_lease_expiry_never_replay(self):
        class Gone:
            def send(self,*args):raise transport.InvalidDevice()
        self.cycle();worker.tick(at=self.at,transport=Gone())
        with self.assertRaises(PermissionError):service.authenticate(self.native_token)
        worker.tick(at=self.at+61,transport=self.sender)
        self.assertFalse(any(m['payload']['type']=='invite' for m in self.sender.messages))

    def test_signed_payload_encryption_and_no_paid_poc_adapter(self):
        ciphertext=transport.encrypt('sensitive-fixture-token')
        self.assertNotIn('sensitive-fixture-token',ciphertext)
        self.assertEqual(transport.decrypt(ciphertext),'sensitive-fixture-token')
        packet=transport.sign({'type':'invite','id':'fixture','device_id':self.device_id,'generation':'fixture-generation','iat':self.at,'exp':self.at+30})
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        key=serialization.load_der_public_key(base64.b64decode(transport.public_key()))
        key.verify(base64.b64decode(packet['signature']),packet['body'].encode(),padding.PKCS1v15(),hashes.SHA256())
        self.assertEqual(json.loads(packet['body'])['v'],2)
        with self.assertRaises(PermissionError):transport.FcmTransport().send(self.bound,{'exp':self.at+30})

    def test_default_overnight_quiet_defers_to_morning_without_stale_call(self):
        service.save_preferences(self.user['id'],{'blocked':[{'days':list(range(7)),'start':1320,'end':480}]})
        # Arrange an ordinary reminder at 18:00; the task becomes overdue at midnight.
        self.at=BASE-6*3600+60
        task=task_store.create_task({'title':'Morning escalation fixture','due_date':'2026-12-16'},user_id=self.user['id'])
        cycle=service.arm(self.user['id'],task['id'],minute=1080)
        worker.tick(at=self.at,transport=self.sender)
        service.posted(self.bound,self.sender.messages[0]['payload']['id'],self.at)
        morning=int(datetime(2026,12,17,8,0,tzinfo=timezone.utc).timestamp())
        with database.connection() as db:
            self.assertEqual(db.execute("SELECT run_at FROM reminder_jobs WHERE kind='call'").fetchone()['run_at'],morning)
            self.assertEqual(service.eligibility(db,cycle,morning,calling=True)[0],'eligible')
            self.assertEqual(service.eligibility(db,cycle,morning+7201,calling=True)[0],'stale')

    def test_call_kill_switch_preserves_normal_reminder(self):
        task,cycle=self.cycle();service.set_mode('normal_only')
        worker.tick(at=self.at,transport=self.sender)
        self.assertEqual(self.sender.messages[-1]['payload']['type'],'reminder')
        service.posted(self.bound,self.sender.messages[-1]['payload']['id'],self.at)
        self.at+=61;worker.tick(at=self.at,transport=self.sender)
        self.assertFalse(any(m['payload']['type']=='invite' for m in self.sender.messages))

    def test_history_pruning_does_not_restore_task_budget(self):
        task,cycle,invite=self.invitation()
        service.invitation_action(self.bound,invite,'answer',self.at)
        self.at+=31*86400
        self.assertEqual(service.prune_history(self.user['id']),1)
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT calls_used FROM reminder_task_settings WHERE task_id=?',(task['id'],)).fetchone()['calls_used'],1)
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations').fetchone()['n'],0)
        fresh=service.arm(self.user['id'],task['id'],snooze=self.at+60)
        self.at+=60;worker.tick(at=self.at,transport=self.sender)
        packet=next(m['payload'] for m in reversed(self.sender.messages) if m['payload']['type']=='reminder')
        service.posted(self.bound,packet['id'],self.at);self.at+=60
        self.assertIn('quota_or_cooldown',worker.tick(at=self.at,transport=self.sender)['reasons'])

    def test_late_answer_allows_full_recording_without_unbounded_renewal(self):
        task,cycle,invite=self.invitation()
        issued=self.at;self.at=issued+29
        service.invitation_action(self.bound,invite,'answer',self.at)
        self.at+=4
        self.assertEqual(service.invitation_action(self.bound,invite,'renew',self.at)['state'],'answered')
        self.assertEqual(service.invitation_action(self.bound,invite,'answer',self.at)['state'],'answered')
        with self.assertRaises(ValueError):service.invitation_action(self.bound,invite,'renew',issued+49)

    def test_immediate_user_stop_preserves_normal_job_and_requires_new_consent(self):
        task,cycle=self.cycle()
        response=self.client.post('/api/reminders/calls/off',json={})
        self.assertEqual(response.status_code,200)
        worker.tick(at=self.at,transport=self.sender)
        self.assertEqual(self.sender.messages[-1]['payload']['type'],'reminder')
        with self.assertRaises(ValueError):service.save_preferences(self.user['id'],{'calls_enabled':True})

    def test_native_call_auth_and_action_share_one_transaction(self):
        _,_,invite=self.invitation()
        original=database.connection
        statements=[]; checkouts=[]
        class Measured:
            def __init__(self,db):self.db=db
            def execute(self,sql,args=()):
                statements.append(sql)
                return self.db.execute(sql,args)
        @contextmanager
        def measured():
            checkouts.append(True)
            with original() as db:yield Measured(db)
        # The route must not fall back to the old authenticate/second transaction.
        with patch('database.connection',measured),patch('reminders.service.authenticate',side_effect=AssertionError('extra auth transaction')):
            response=app.app.test_client().post('/api/reminders/native/invitations/'+invite+'/prepare',
                headers={'Authorization':'Bearer '+self.native_token},json={})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json,{'state':'ringing','lease_until':self.at+5})
        self.assertEqual(len(checkouts),1)
        # SQLite BEGIN + authenticated device + one context read + mutation.
        self.assertEqual(len(statements),4)

    def test_native_call_cookie_cannot_replace_device_bearer(self):
        _,_,invite=self.invitation()
        path='/api/reminders/native/invitations/'+invite+'/prepare'
        self.assertEqual(self.client.post(path,json={}).status_code,401)
        self.assertEqual(self.client.post(path,headers={'Authorization':'Bearer '+service.uid()},json={}).status_code,401)
        self.assertEqual(self.client.post('/api/reminders/native/invitations/unavailable/prepare',headers={'Authorization':'Bearer '+self.native_token},json={}).status_code,404)
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT state FROM reminder_invitations WHERE id=?',(invite,)).fetchone()['state'],'sent')

    def test_native_call_uses_fresh_clock_after_snapshot_not_request_entry(self):
        _,_,invite=self.invitation()
        snapshot=service.call_snapshot
        def delayed(*args):
            result=snapshot(*args);self.at+=3;return result
        with patch('reminders.service.call_snapshot',side_effect=delayed):
            result=service.native_invitation_action(self.native_token,invite,'prepare')
        self.assertEqual(result['lease_until'],self.at+5)
        self.at+=27
        with self.assertRaises(ValueError):service.native_invitation_action(self.native_token,invite,'prepare')

    def test_native_snapshot_preserves_existing_eligibility_and_selected_device(self):
        _,cycle,invite=self.invitation()
        with service.transaction(self.user['id']) as db:
            row,info,selected=service.call_snapshot(db,self.bound,invite)
            self.assertEqual(selected,self.device_id)
            self.assertEqual(service.eligibility_snapshot(info,True,row['runtime'],self.at,calling=True)[0],
                             service.eligibility(db,cycle,self.at,calling=True)[0])
        # A newer installation supersedes the old one even if both rows remain.
        with service.transaction() as db:
            db.execute('INSERT INTO reminder_devices(id,user_id,token_hash,fcm,auth_version,generation,capabilities,created_at,last_seen) SELECT ?,user_id,?,fcm,auth_version,?,capabilities,?,last_seen FROM reminder_devices WHERE id=?',
                ('new-device',service.digest(service.uid()),'new-generation',self.at+1,self.device_id))
        with self.assertRaises(ValueError):service.native_invitation_action(self.native_token,invite,'prepare')

    def test_native_snapshot_rechecks_revocation_auth_version_and_consent(self):
        _,_,invite=self.invitation()
        service.native_invitation_action(self.native_token,invite,'prepare')
        service.disable_calls(self.user['id'])
        with self.assertRaises(ValueError):service.native_invitation_action(self.native_token,invite,'renew')
        with database.connection() as db:
            db.execute('UPDATE users SET auth_version=auth_version+1 WHERE id=?',(self.user['id'],))
        with self.assertRaises(PermissionError):service.native_invitation_action(self.native_token,invite,'answer')

    def test_native_snapshot_scopes_invitation_owner_and_rejects_bad_token_early(self):
        _,_,invite=self.invitation()
        with patch('database.connection',side_effect=AssertionError('malformed token reached DB')):
            for token in (None,'short','x'*129):
                with self.assertRaises(PermissionError):service.native_invitation_action(token,invite,'prepare')
        with database.connection() as db:
            db.execute('UPDATE reminder_invitations SET user_id=? WHERE id=?',(self.other['id'],invite))
        with self.assertRaises(LookupError):service.native_invitation_action(self.native_token,invite,'prepare')

    def test_native_call_latency_log_omits_identifiers_and_untrusted_action(self):
        _,_,invite=self.invitation()
        with self.assertLogs(app.app.logger,level='WARNING') as captured:
            response=app.app.test_client().post('/api/reminders/native/invitations/'+invite+'/private-action-marker',
                headers={'Authorization':'Bearer '+self.native_token},json={})
        self.assertEqual(response.status_code,409)
        log='\n'.join(captured.output)
        self.assertIn('action=invalid outcome=error duration_ms=',log)
        for secret in (self.native_token,invite,self.device_id,self.user['id'],'private-action-marker'):
            self.assertNotIn(secret,log)

    def owner_test_call(self, *, delivery=None, owner=None, sender_validator=None, overrides=None):
        migrations.apply('003_reminder_public')
        gates = {'ENNOIC_REMINDERS_ENABLED':'true', 'ENNOIC_REMINDER_CALLS_ENABLED':'true',
            'ENNOIC_REMINDER_SEND_APPROVED':'true', 'ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT':'true',
            'ENNOIC_REMINDER_ACCOUNT_IDS':self.user['id'], 'ENNOIC_REMINDER_ORIGIN':'https://ennoic.onrender.com',
            'ENNOIC_REMINDER_OWNER_PILOT_FIREBASE_PROJECT':'ennoic-test',
            'ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS':'fixture-sender.json', 'ENNOIC_REMINDER_V2':'false'}
        gates.update(overrides or {})
        with patch.dict(os.environ, gates):
            return reminder_pilot.execute_test_call(owner or self.user['id'], at=self.at,
                delivery=delivery, sender_validator=sender_validator or (lambda _device:'ennoic-test'))

    def test_owner_test_call_rejects_wrong_account_without_sending(self):
        with self.assertRaisesRegex(reminder_pilot.TestCallRejected,'owner_scope_mismatch'):
            self.owner_test_call(owner=self.other['id'],delivery=self.sender)
        self.assertEqual(self.sender.messages,[])

    def test_owner_test_call_rejects_multiple_call_devices(self):
        with service.transaction(self.user['id']) as db:
            db.execute('INSERT INTO reminder_devices(id,user_id,token_hash,fcm,auth_version,generation,capabilities,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?)',
                (service.uid(),self.user['id'],service.digest(service.uid()),transport.encrypt('second-fixture-token'),0,'second-generation',json.dumps({'notifications':True,'telecom':True,'calls':True}),BASE,BASE))
        with self.assertRaisesRegex(reminder_pilot.TestCallRejected,'call_device_count_not_one'):
            self.owner_test_call(delivery=self.sender)
        self.assertEqual(self.sender.messages,[])

    def test_owner_test_call_requires_existing_consent_and_call_gate(self):
        service.save_preferences(self.user['id'],{'calls_enabled':False})
        with self.assertRaisesRegex(reminder_pilot.TestCallRejected,'call_consent_missing'):
            self.owner_test_call(delivery=self.sender)
        self.assertEqual(self.sender.messages,[])
        service.save_preferences(self.user['id'],{'calls_enabled':True,'consent':policy.consent()})
        with self.assertRaisesRegex(reminder_pilot.TestCallRejected,'delivery_gates_disabled'):
            self.owner_test_call(delivery=self.sender,overrides={'ENNOIC_REMINDER_CALLS_ENABLED':'false'})
        self.assertEqual(self.sender.messages,[])

    def test_owner_test_call_rejects_wrong_sender_project_before_marker(self):
        with self.assertRaisesRegex(reminder_pilot.TestCallRejected,'sender_project_mismatch'):
            self.owner_test_call(delivery=self.sender,sender_validator=lambda _device:'wrong-project')
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_events WHERE id=?',(reminder_pilot.MARKER_ID,)).fetchone()['n'],0)
        self.assertEqual(self.sender.messages,[])

    def test_owner_test_call_is_single_use_and_keeps_audit_marker(self):
        result=self.owner_test_call(delivery=self.sender)
        self.assertEqual(result,{'result':'sent','reserved':True})
        self.assertEqual(len(self.sender.messages),1)
        self.assertEqual(self.sender.messages[0]['payload']['type'],'invite')
        with database.connection() as db:
            marker=db.execute('SELECT kind,published,text FROM reminder_events WHERE id=?',(reminder_pilot.MARKER_ID,)).fetchone()
            self.assertEqual((marker['kind'],marker['published']),('owner_pilot_test_sent',0))
            self.assertIn('sent',marker['text'])
            self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM tasks WHERE title='Temporary owner-pilot call test'").fetchone()['n'],0)
            self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM reminder_cycles WHERE id LIKE 'owner-pilot-test-cycle:%'").fetchone()['n'],0)
        self.assertEqual(self.owner_test_call(delivery=self.sender),{'result':'rejected','reserved':False,'reason':'already_used'})
        self.assertEqual(len(self.sender.messages),1)

    def test_owner_test_call_leaves_unrelated_queued_jobs_untouched(self):
        _task,cycle=self.cycle('Unrelated queued reminder')
        with database.connection() as db:
            before=db.execute('SELECT state,run_at FROM reminder_jobs WHERE cycle_id=?',(cycle,)).fetchone()
        result=self.owner_test_call(delivery=self.sender)
        with database.connection() as db:
            after=db.execute('SELECT state,run_at FROM reminder_jobs WHERE cycle_id=?',(cycle,)).fetchone()
        self.assertEqual(result['result'],'sent')
        self.assertEqual(tuple(before),tuple(after))
        self.assertEqual(len(self.sender.messages),1)
        self.assertEqual(self.sender.messages[0]['payload']['type'],'invite')

    def test_owner_test_call_uncertain_delivery_is_not_retried(self):
        class UncertainTransport:
            def __init__(self): self.attempts=0
            def send(self,*_args):
                self.attempts+=1
                raise TimeoutError('provider outcome unknown')
        sender=UncertainTransport()
        self.assertEqual(self.owner_test_call(delivery=sender),{'result':'uncertain','reserved':True})
        with database.connection() as db:
            marker=db.execute('SELECT kind FROM reminder_events WHERE id=?',(reminder_pilot.MARKER_ID,)).fetchone()
            self.assertEqual(marker['kind'],'owner_pilot_test_uncertain')
            self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations').fetchone()['n'],0)
        self.assertEqual(self.owner_test_call(delivery=sender),{'result':'rejected','reserved':False,'reason':'already_used'})
        self.assertEqual(sender.attempts,1)


if __name__=='__main__':unittest.main()
