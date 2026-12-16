"""Shared Firebase is an explicitly scoped exception, never a staging-key reuse."""
from contextlib import contextmanager
import os
import unittest
from unittest.mock import patch, Mock
from reminders import transport


class PilotProviderTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            'ENNOIC_REMINDER_FIREBASE_PROJECT':'ennoic-test',
            'ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT':'true',
            'ENNOIC_REMINDERS_ENABLED':'true',
            'ENNOIC_REMINDER_ACCOUNT_IDS':'owner-id',
            'ENNOIC_REMINDER_ORIGIN':'https://ennoic.onrender.com',
        })
        self.env.start(); self.addCleanup(self.env.stop)
        @contextmanager
        def connection(): yield object()
        self.connection=patch('database.connection',connection);self.connection.start();self.addCleanup(self.connection.stop)
        self.mode=patch('reminders.service.mode',return_value='owner_pilot');self.mode.start();self.addCleanup(self.mode.stop)

    def test_only_explicit_single_owner_pilot_can_use_shared_broker(self):
        self.assertEqual(transport.firebase_project({'user_id':'owner-id'}),'ennoic-test')
        for device in ({'user_id':'other-id'},{}):
            with self.assertRaises(PermissionError):transport.firebase_project(device)
        for key,value in (('ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT','false'),('ENNOIC_REMINDERS_ENABLED','false'),
                          ('ENNOIC_REMINDER_ACCOUNT_IDS','owner-id,other-id'),('ENNOIC_REMINDER_ACCOUNT_IDS',''),
                          ('ENNOIC_REMINDER_ORIGIN','https://lionshaft.pythonanywhere.com')):
            with self.subTest(key=key,value=value),patch.dict(os.environ,{key:value}):
                with self.assertRaises(PermissionError):transport.firebase_project({'user_id':'owner-id'})

    def test_every_other_mode_refuses_shared_project(self):
        for mode in ('off','shadow','normal_only','limited'):
            with self.subTest(mode=mode),patch('reminders.service.mode',return_value=mode):
                with self.assertRaises(PermissionError):transport.firebase_project({'user_id':'owner-id'})

    def test_staging_credential_cannot_reach_fcm(self):
        credential=Mock(project_id='ennoic-test',service_account_email='firebase-adminsdk-fixture@ennoic-test.iam.gserviceaccount.com')
        with patch.dict(os.environ,{'ENNOIC_REMINDER_SEND_APPROVED':'true','ENNOIC_REMINDER_FCM_CREDENTIALS':'fixture-not-opened'}), \
                patch('google.oauth2.service_account.Credentials.from_service_account_file',return_value=credential), \
                patch('google.auth.transport.requests.AuthorizedSession') as network:
            with self.assertRaises(PermissionError):transport.FcmTransport().send({'user_id':'owner-id'},{'exp':2**40})
            network.assert_not_called()

    def test_dedicated_sender_still_requires_send_approval(self):
        with patch.dict(os.environ,{'ENNOIC_REMINDER_SEND_APPROVED':'false'}),patch('google.auth.transport.requests.AuthorizedSession') as network:
            with self.assertRaises(PermissionError):transport.FcmTransport().send({'user_id':'owner-id'},{'exp':2**40})
            network.assert_not_called()

    def test_dedicated_sender_uses_signed_device_target_without_task_content(self):
        credential=Mock(project_id='ennoic-test',service_account_email='ennoic-owner-pilot@ennoic-test.iam.gserviceaccount.com')
        with patch.dict(os.environ,{'ENNOIC_REMINDER_SEND_APPROVED':'true','ENNOIC_REMINDER_FCM_CREDENTIALS':'fixture-not-opened'}), \
                patch('google.oauth2.service_account.Credentials.from_service_account_file',return_value=credential), \
                patch('google.auth.transport.requests.AuthorizedSession') as network, \
                patch('reminders.transport.sign',return_value={'body':'signed-fixture','signature':'fixture'}), \
                patch('reminders.transport.decrypt',return_value='fixture-token'):
            network.return_value.__enter__.return_value.post.return_value.status_code=200
            transport.FcmTransport().send({'user_id':'owner-id','fcm':'fixture'},{'exp':2**40,'iat':2**40-30,'type':'invite'})
            request=network.return_value.__enter__.return_value.post.call_args
            self.assertEqual(request.kwargs['json']['message']['token'],'fixture-token')
            self.assertEqual(request.kwargs['json']['message']['android']['ttl'],'30s')
            self.assertNotIn('notification',request.kwargs['json']['message'])

    def test_invalid_project_never_opens_credential(self):
        with patch.dict(os.environ,{'ENNOIC_REMINDER_FIREBASE_PROJECT':'../bad'}):
            with self.assertRaises(RuntimeError):transport.firebase_project({'user_id':'owner-id'})


if __name__=='__main__':unittest.main()
