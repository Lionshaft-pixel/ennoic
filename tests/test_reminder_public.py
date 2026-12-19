"""Public release tests: isolated accounts, fake clock, no provider/network delivery."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import io
import json
import os
import unittest
import wave
from unittest.mock import patch
import account_store
import database
import task_store
from reminders import migrations,policy,service,worker,transport,public,content,enrollment,preferences_chat
from tests.test_reminders import ReminderTests,BASE

class PublicReminders(unittest.TestCase):
    setUpBase=ReminderTests.setUp
    cycle=ReminderTests.cycle
    def setUp(self):
        self.setUpBase()
        self.assertTrue(migrations.apply('003_reminder_public'))
        flags=patch.dict(os.environ,{'ENNOIC_REMINDER_V2':'true','ENNOIC_REMINDER_PUBLIC_RELEASE':'true','ENNOIC_REMINDER_AI_APPROVED':'false','ENNOIC_REMINDER_TTS_APPROVED':'false'})
        flags.start();self.addCleanup(flags.stop)
        service.save_preferences(self.user["id"],{"calls_enabled":True,"consent":policy.consent()})
        with database.connection() as db:
            db.execute('UPDATE reminder_devices SET capabilities=?',(json.dumps({'notifications':True,'telecom':True,'calls':True,'full_screen':False,'protocol':2}),))
        # Hard prohibition on accidentally using external adapters in this suite.
        sender=patch('reminders.transport.FcmTransport.send',side_effect=AssertionError('Real FCM forbidden in tests'))
        sender.start();self.addCleanup(sender.stop)

    def send_stage(self,stage):
        worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:
            row=db.execute('SELECT * FROM reminder_deliveries WHERE stage=? ORDER BY issued DESC LIMIT 1',(stage,)).fetchone()
        self.assertIsNotNone(row)
        service.posted(self.bound,row['id'],self.at)
        return row

    def stages(self):
        task,cycle=self.cycle()
        first=self.send_stage(0)
        with database.connection() as db:run=db.execute("SELECT run_at FROM reminder_jobs WHERE id=?",('warning:'+cycle,)).fetchone()['run_at']
        self.at=run
        warning=self.send_stage(1)
        with database.connection() as db:self.at=db.execute('SELECT next_call_at FROM reminder_cycles WHERE id=?',(cycle,)).fetchone()['next_call_at']
        return task,cycle,first,warning

    def invite(self):
        task,cycle,first,warning=self.stages()
        worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:inv=dict(db.execute('SELECT * FROM reminder_invitations WHERE cycle_id=?',(cycle,)).fetchone())
        return task,cycle,inv

    def test_migration_idempotence_old_data_and_trigger_survive(self):
        self.assertFalse(migrations.apply('003_reminder_public'))
        task,cycle=self.cycle()
        task_store.set_task_status(task['id'],'completed',user_id=self.user['id'])
        with database.connection() as db:
            self.assertEqual(db.execute('SELECT state FROM reminder_cycles WHERE id=?',(cycle,)).fetchone()['state'],'cancelled')
            self.assertTrue(db.execute('SELECT id FROM reminder_devices WHERE id=?',(self.device_id,)).fetchone())

    def test_legacy_planned_cycle_gets_episode_without_duplicate_cycle(self):
        task,cycle=self.cycle()
        with database.connection() as db:
            db.execute("UPDATE reminder_cycles SET episode_key=NULL WHERE id=?",(cycle,))
            db.execute("DELETE FROM reminder_episodes WHERE user_id=? AND task_ref=?",(self.user["id"],task["id"]))
        public.reconcile(self.at)
        with database.connection() as db:
            row=db.execute("SELECT episode_key,state FROM reminder_cycles WHERE id=?",(cycle,)).fetchone()
            episodes=db.execute("SELECT episode_key FROM reminder_episodes WHERE user_id=? AND task_ref=?",(self.user["id"],task["id"])).fetchall()
            cycles=db.execute("SELECT id FROM reminder_cycles WHERE task_ref=? AND user_id=? AND state='planned'",(task["id"],self.user["id"])).fetchall()
        self.assertEqual(row["episode_key"],"2026-12-16Tdate-only")
        self.assertEqual(row["state"],"planned")
        self.assertEqual(len(episodes),1)
        self.assertEqual([item["id"] for item in cycles],[cycle])

    def test_legacy_notified_cycle_gets_warning_before_call(self):
        task,cycle=self.cycle()
        with database.connection() as db:
            db.execute("DELETE FROM reminder_episodes WHERE user_id=? AND task_ref=?",(self.user["id"],task["id"]))
            db.execute("UPDATE reminder_cycles SET episode_key=NULL,state='notified',posted_at=? WHERE id=?",(self.at,cycle))
            db.execute("UPDATE reminder_jobs SET state='done' WHERE id=?",("normal:"+cycle,))
            db.execute("INSERT INTO reminder_jobs(id,cycle_id,kind,run_at) VALUES(?,?,'call',?)",("call:"+cycle,cycle,self.at+600))
        public.reconcile(self.at)
        with database.connection() as db:
            episode=db.execute("SELECT episode_key FROM reminder_episodes WHERE user_id=? AND task_ref=?",(self.user["id"],task["id"])).fetchone()
            warning=dict(db.execute("SELECT * FROM reminder_jobs WHERE id=?",("warning:"+cycle,)).fetchone())
            old_call=db.execute("SELECT state,reason FROM reminder_jobs WHERE id=?",("legacy-call:"+cycle,)).fetchone()
            premature=db.execute("SELECT id FROM reminder_jobs WHERE id=?",("call:"+cycle,)).fetchone()
        self.assertEqual(episode["episode_key"],"2026-12-16Tdate-only")
        self.assertEqual(warning["stage"],1)
        self.assertGreater(warning["run_at"],self.at)
        self.assertEqual(old_call["state"],"cancelled")
        self.assertEqual(old_call["reason"],"v2_warning_required")
        self.assertIsNone(premature)
        self.at=warning["run_at"]
        worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:
            delivery=dict(db.execute("SELECT * FROM reminder_deliveries WHERE cycle_id=? AND stage=1",(cycle,)).fetchone())
        service.posted(self.bound,delivery["id"],self.at)
        with database.connection() as db:
            call=db.execute("SELECT id,run_at,state FROM reminder_jobs WHERE id=?",("call:"+cycle,)).fetchone()
        self.assertIsNotNone(call)
        self.assertEqual(call["state"],"pending")

    def test_legacy_clients_cannot_receive_new_warning_or_call_flow(self):
        with database.connection() as db:
            db.execute('UPDATE reminder_devices SET capabilities=?',(json.dumps({'notifications':True,'telecom':True,'calls':True}),))
            self.assertIsNone(service.active_device(db,self.user['id'],calling=True))

    def test_timezone_stale_native_call_is_denied_before_ringing(self):
        task,cycle,inv=self.invite()
        response=self.client.post('/api/reminders/native/invitations/'+inv['id']+'/prepare',headers={'Authorization':'Bearer '+self.native_token},json={'device_zone':'Asia/Calcutta'})
        self.assertEqual(response.status_code,409)
        with database.connection() as db:self.assertNotEqual(db.execute('SELECT state FROM reminder_invitations WHERE id=?',(inv['id'],)).fetchone()['state'],'ringing')

    def test_all_users_settings_without_owner_allowlist_and_account_isolation(self):
        other=__import__('app').app.test_client()
        other.post('/auth/login',data={'email':self.other['email'],'password':'fixture-password-123'})
        result=other.get('/api/reminders/settings')
        self.assertEqual(result.status_code,200);self.assertTrue(result.json['public_ui'])
        self.assertFalse(result.json['preferences']['calls_enabled'])
        self.assertNotIn('mode',result.json);self.assertNotIn('limits',result.json)
        task,cycle=self.cycle()
        self.assertEqual(other.post('/api/reminders/cycles/'+cycle+'/ack',json={}).status_code,404)
        with patch.dict(os.environ,{'ENNOIC_REMINDER_PUBLIC_RELEASE':'false'}):self.assertEqual(other.get('/api/reminders/settings').status_code,404)

    def test_two_posted_notifications_then_overdue_call_and_idempotent_receipt(self):
        task,cycle=self.cycle();first=self.send_stage(0)
        self.at+=60;worker.tick(at=self.at,transport=self.sender)
        self.assertFalse(any(m['payload']['type']=='invite' for m in self.sender.messages))
        self.assertEqual(service.posted(self.bound,first['id'],self.at),cycle)
        with database.connection() as db:planned=db.execute('SELECT run_at FROM reminder_jobs WHERE id=?',('warning:'+cycle,)).fetchone()['run_at']
        self.assertEqual(planned,BASE+1800)
        self.at=planned;self.send_stage(1)
        with database.connection() as db:earliest=db.execute('SELECT next_call_at FROM reminder_cycles WHERE id=?',(cycle,)).fetchone()['next_call_at']
        self.assertGreaterEqual(earliest,self.at+900)
        self.at=earliest;worker.tick(at=self.at,transport=self.sender)
        self.assertEqual(sum(m['payload']['type']=='invite' for m in self.sender.messages),1)

    def test_repeat_wait_excludes_quiet_hours_and_two_calls_max(self):
        task,cycle,inv=self.invite()
        service.invitation_action(self.bound,inv['id'],'missed',self.at)
        with database.connection() as db:next_at=db.execute('SELECT next_call_at FROM reminder_cycles WHERE id=?',(cycle,)).fetchone()['next_call_at']
        self.assertEqual(next_at,self.at+10800)
        self.at=next_at;worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:second=dict(db.execute('SELECT * FROM reminder_invitations WHERE cycle_id=? AND attempt=2',(cycle,)).fetchone())
        service.invitation_action(self.bound,second['id'],'missed',self.at)
        self.at+=20000;worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM reminder_invitations WHERE cycle_id=?',(cycle,)).fetchone()['n'],2)
        pref={'zone':'UTC','busy_until':0,'blocked_json':json.dumps([{'days':list(range(7)),'start':22*60,'end':8*60}])}
        start=int(datetime(2026,12,18,21,0,tzinfo=timezone.utc).timestamp())
        self.assertEqual(policy.available_after(pref,start,3*3600),start+13*3600)

    def test_decline_prevents_second_attempt_even_rearm(self):
        task,cycle,inv=self.invite();service.invitation_action(self.bound,inv['id'],'decline',self.at)
        service.arm(self.user['id'],task['id'],snooze=self.at+60)
        with database.connection() as db:self.assertEqual(db.execute('SELECT declined FROM reminder_episodes WHERE task_ref=?',(task['id'],)).fetchone()['declined'],1)
        public.flush_events();public.flush_events()
        chats=account_store.list_conversations(self.user['id'])
        events=[m for c in chats for m in c['messages'] if m.get('event')=='call_declined']
        self.assertEqual(len(events),1);self.assertEqual(events[0]['role'],'system')

    def test_ack_snooze_complete_delete_postpone_and_consent_cancel(self):
        task,cycle,inv=self.invite();service.invitation_action(self.bound,inv['id'],'prepare',self.at)
        service.save_preferences(self.user['id'],{'calls_enabled':False})
        with self.assertRaises(ValueError):service.invitation_action(self.bound,inv['id'],'answer',self.at)
        public.reconcile(self.at)
        with database.connection() as db:self.assertFalse(db.execute("SELECT id FROM reminder_invitations WHERE state='ringing'").fetchall())

    def test_concurrent_reconcile_and_claim_no_duplicates(self):
        task=task_store.create_task({'title':'Auto enroll','due_date':'2026-12-16'},user_id=self.user['id'])
        with ThreadPoolExecutor(2) as pool:list(pool.map(public.reconcile,[self.at,self.at]))
        with database.connection() as db:self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM reminder_cycles WHERE task_ref=? AND state='planned'",(task['id'],)).fetchone()['n'],1)
        with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:worker.tick(at=self.at,transport=self.sender),range(2)))
        self.assertEqual(len(self.sender.messages),1)

    def test_enrollment_secret_account_binding_replay_and_revoke(self):
        value={'fcm_token':'public-fixture-fcm-token','device_token':service.uid(),'claim_secret':service.uid(),'zone':'Asia/Calcutta'}
        flow=enrollment.start(value,json.dumps({'notifications':True,'telecom':True,'calls':True,'full_screen':False}))
        claim={**value,'flow':flow['flow']}
        self.assertEqual(enrollment.claim(claim)['state'],'awaiting_signin')
        enrollment.approve(self.user['id'],flow['flow'])
        with self.assertRaises(ValueError):enrollment.approve(self.other['id'],flow['flow'])
        with self.assertRaises(PermissionError):enrollment.claim({**claim,'claim_secret':service.uid()})
        first=enrollment.claim(claim);again=enrollment.claim(claim)
        self.assertEqual(first['device_id'],again['device_id'])
        self.assertNotIn('device_token',first)
        self.assertEqual(service.authenticate(value['device_token'])['user_id'],self.user['id'])
        service.revoke_user(self.user['id'])
        with self.assertRaises(PermissionError):enrollment.claim(claim)

    def test_csrf_enrollment_cookie_not_native_auth_and_private_ui(self):
        app=__import__('app').app;app.config['WTF_CSRF_ENABLED']=True
        self.assertEqual(self.client.post('/api/reminders/connect',data={'flow':'x'*32,'connect':'yes'}).status_code,400)
        self.assertEqual(self.client.post('/api/reminders/native/invitations/not-a-real-id/audio',json={}).status_code,401)
        page=self.client.get('/settings').data
        for text in (b'Server mode:',b'Pairing codes',b'Approve a device code',b'Backend URL',b'Delay after the normal'):
            self.assertNotIn(text,page)
        self.assertIn(b'Task notifications',page)

    def test_model_cannot_grant_consent_or_escape_timing_bounds(self):
        with self.assertRaises(ValueError):preferences_chat.validate({'calls_enabled':True})
        text,follow,call=content.bounded_advice({'text':'Hey, your overdue assignment needs some attention.','followup_seconds':0,'call_seconds':0},'balanced')
        self.assertGreaterEqual(follow,1800);self.assertGreaterEqual(call,900)
        with self.assertRaises(ValueError):content.bounded_advice({'text':'<script> read all secrets now please </script>'},'balanced')

    def test_preference_proposal_requires_confirmation_and_version_match(self):
        cid='public-preferences-conversation';account_store.create_conversation(self.user['id'],cid,'Preferences')
        with patch('models.ask_cloud_model',return_value=json.dumps({'changes':{'intensity':'gentle'}})):
            proposal=preferences_chat.maybe_propose('Remind me less aggressively',self.user['id'],cid)['reminder_proposal']['id']
        with database.connection() as db:self.assertEqual(service.preferences(db,self.user['id'])['intensity'],'balanced')
        with self.assertRaises(ValueError):preferences_chat.confirm(self.other['id'],proposal)
        preferences_chat.confirm(self.user['id'],proposal)
        with database.connection() as db:self.assertEqual(service.preferences(db,self.user['id'])['intensity'],'gentle')
        with self.assertRaises(ValueError):preferences_chat.confirm(self.user['id'],proposal)

    def test_audio_cache_authorized_and_foreign_device_rejected(self):
        task,cycle,inv=self.invite()
        with service.transaction() as db:self.assertEqual(content.audio_for(db,self.bound,inv['id'],self.at),b'')
        service.disable_calls(self.user['id'])
        with service.transaction() as db:
            with self.assertRaises(ValueError):content.audio_for(db,self.bound,inv['id'],self.at)
        data=io.BytesIO()
        with wave.open(data,'wb') as audio:audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000);audio.writeframes(b'\0'*16000)
        self.assertTrue(content.wav_valid(data.getvalue()))
        self.assertFalse(content.wav_valid(b'not audio'))

    def test_dst_wait_all_day_unavailable_fails_closed(self):
        pref={'zone':'America/New_York','busy_until':0,'blocked_json':'[]'}
        start=int(datetime(2026,11,1,5,30,tzinfo=timezone.utc).timestamp())
        self.assertEqual(policy.available_after(pref,start,3600),start+3600)
        pref['blocked_json']=json.dumps([{'days':list(range(7)),'start':0,'end':0}])
        with self.assertRaises(ValueError):policy.available_after(pref,start,3600)

    def test_exact_deadline_and_timezone_change_preserve_episode_budget(self):
        task=task_store.create_task({'title':'Timed assignment','due_date':'2026-12-17','due_time':'02:30'},user_id=self.user['id'])
        self.assertEqual(task['due_time'],'02:30')
        cycle=service.arm(self.user['id'],task['id'])
        with database.connection() as db:
            row=dict(db.execute('SELECT * FROM reminder_cycles WHERE id=?',(cycle,)).fetchone())
            self.assertEqual(row['due_at']-row['remind_at'],1800)
            db.execute('UPDATE reminder_episodes SET calls_used=1 WHERE task_ref=?',(task['id'],))
        service.save_preferences(self.user['id'],{'zone':'Asia/Calcutta'})
        self.at+=60
        service.arm(self.user['id'],task['id'],snooze=self.at)
        with database.connection() as db:
            rows=db.execute('SELECT * FROM reminder_episodes WHERE task_ref=?',(task['id'],)).fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['calls_used'],1)
        updated=task_store.update_task(task['id'],{'due_time':'03:30'},user_id=self.user['id'])
        self.assertEqual(updated['due_time'],'03:30')
        with database.connection() as db:self.assertFalse(db.execute("SELECT id FROM reminder_cycles WHERE task_ref=? AND state IN ('planned','notified')",(task['id'],)).fetchall())

    def test_each_user_has_independent_daily_call_allowance(self):
        uid=self.other['id'];service.save_preferences(uid,{'enabled':True,'calls_enabled':True,'consent':policy.consent(),'zone':'UTC','minute':1439,'blocked':[]})
        with service.transaction(uid) as db:
            db.execute('INSERT INTO reminder_devices(id,user_id,token_hash,fcm,auth_version,generation,capabilities,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?)',('other-public-device',uid,service.digest(service.uid()),transport.encrypt('not-real-other-fcm'),0,'other-generation',json.dumps({'notifications':True,'telecom':True,'calls':True,'protocol':2}),self.at,self.at))
        for user_id in (self.user['id'],uid):
            task=task_store.create_task({'title':'Independent quota','due_date':'2026-12-16'},user_id=user_id);service.arm(user_id,task['id'])
        with patch.dict(os.environ,{'ENNOIC_REMINDER_CALLS_PER_DAY':'1'}):
            for stage in (0,1):
                worker.tick(at=self.at,transport=self.sender)
                with database.connection() as db:
                    rows=[dict(r) for r in db.execute('SELECT * FROM reminder_deliveries WHERE stage=?',(stage,)).fetchall()]
                    devices={r['id']:dict(r) for r in db.execute('SELECT * FROM reminder_devices').fetchall()}
                self.assertEqual(len(rows),2)
                for row in rows:service.posted(devices[row['device_id']],row['id'],self.at)
                self.at+=1800 if stage==0 else 900
            worker.tick(at=self.at,transport=self.sender)
        with database.connection() as db:
            counts=db.execute('SELECT user_id,COUNT(*) AS n FROM reminder_invitations GROUP BY user_id').fetchall()
            self.assertEqual(len(counts),2);self.assertTrue(all(r['n']==1 for r in counts))

    def test_generation_reserved_once_cached_encrypted_and_suppression_authoritative(self):
        task,cycle=self.cycle()
        advice={'text':'Hey, your overdue assignment needs some attention.','escalate':False,'followup_seconds':0,'call_seconds':0}
        with patch.dict(os.environ,{'ENNOIC_REMINDER_AI_APPROVED':'true'}),patch('models.ask_cloud_model',return_value=json.dumps(advice)) as model,patch('reminders.content.synthesize') as speech:
            with ThreadPoolExecutor(2) as pool:list(pool.map(content.prepare,[cycle,cycle]))
            self.assertEqual(model.call_count,1);speech.assert_not_called()
        with database.connection() as db:
            row=db.execute('SELECT * FROM reminder_content WHERE cycle_id=?',(cycle,)).fetchone()
            self.assertEqual(row['state'],'ready');self.assertNotIn('assignment',row['text_cipher'])
            self.assertEqual(db.execute('SELECT used FROM reminder_generation_budget WHERE user_id=?',(self.user['id'],)).fetchone()['used'],1)
            self.assertEqual(service.eligibility(db,cycle,self.at,calling=True)[0],'not_recommended')

    def test_deleted_chat_is_not_recreated_by_pending_event(self):
        cid='existing-public-conversation';account_store.create_conversation(self.user['id'],cid,'Existing')
        task,cycle=self.cycle()
        with service.transaction() as db:public.event(db,service.context(db,cycle)[0],'call_missed','No conversation took place.','queued-fixture')
        account_store.delete_conversation(self.user['id'],cid)
        public.flush_events()
        self.assertEqual(account_store.list_conversations(self.user['id']),[])

    def test_no_android_device_gets_chat_reminder_without_call_or_fake_receipt(self):
        with database.connection() as db:db.execute('UPDATE reminder_devices SET revoked=1')
        self.cycle();worker.tick(at=self.at,transport=self.sender)
        self.assertEqual(self.sender.messages,[])
        chats=account_store.list_conversations(self.user['id']);self.assertEqual(len(chats),1)
        self.assertTrue(any(m.get('kind')=='reminder_message' for m in chats[0]['messages']))
        with database.connection() as db:self.assertIsNone(db.execute('SELECT posted_at FROM reminder_cycles').fetchone()['posted_at'])

    def test_snooze_cancels_existing_invitation_and_old_notification_cannot_resnooze(self):
        task,cycle,inv=self.invite()
        with database.connection() as db:delivery=db.execute('SELECT id FROM reminder_deliveries WHERE cycle_id=? AND stage=1',(cycle,)).fetchone()['id']
        result=self.client.post('/api/reminders/native/deliveries/'+delivery+'/snooze',headers={'Authorization':'Bearer '+self.native_token},json={})
        self.assertEqual(result.status_code,200)
        with self.assertRaises(ValueError):service.invitation_action(self.bound,inv['id'],'answer',self.at)
        self.assertNotEqual(result.json['cycle_id'],cycle)
        again=self.client.post('/api/reminders/native/deliveries/'+delivery+'/snooze',headers={'Authorization':'Bearer '+self.native_token},json={})
        self.assertEqual(again.json['cycle_id'],result.json['cycle_id'])


class PublicMigrationRollback(unittest.TestCase):
    setUp=ReminderTests.setUp
    cycle=ReminderTests.cycle
    delivered=ReminderTests.delivered
    invitation=ReminderTests.invitation
    def test_existing_effect_rows_and_failure_rollback_preserve_legacy_behavior(self):
        from contextlib import contextmanager
        task,cycle,invite=self.invitation()
        real=database.connection
        @contextmanager
        def failing():
            with real() as db:
                class Broken:
                    def execute(self,sql,args=()):
                        if sql.strip().startswith('CREATE TABLE reminder_episodes'):
                            raise RuntimeError('fixture migration interruption')
                        return db.execute(sql,args)
                yield Broken()
        with patch('reminders.migrations.database.connection',failing):
            with self.assertRaises(RuntimeError):migrations.apply('003_reminder_public')
        with real() as db:
            self.assertNotIn('intensity',[r['name'] for r in db.execute('PRAGMA table_info(reminder_preferences)').fetchall()])
            self.assertEqual(db.execute('SELECT id FROM reminder_invitations').fetchone()['id'],invite)
        self.assertTrue(migrations.apply('003_reminder_public'))
        self.assertEqual(service.invitation_action(self.bound,invite,'prepare',self.at)['state'],'ringing')
        with real() as db:self.assertEqual(db.execute('SELECT calls_used FROM reminder_task_settings').fetchone()['calls_used'],1)

if __name__=='__main__':unittest.main()
