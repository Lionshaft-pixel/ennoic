"""The supervised runner must stay read-only unless every delivery gate is met."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

file=Path(__file__).resolve().parents[1]/'scripts/reminder_pilot.py'
spec=importlib.util.spec_from_file_location('reminder_pilot_runner',file)
runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)


class PilotRunnerTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.values={'DATABASE_URL':'postgresql://fixture:fixture@ep-fixture.neon.tech/fixture?sslmode=require',
            'ENNOIC_REMINDER_ORIGIN':'https://ennoic.onrender.com','ENNOIC_REMINDER_ACCOUNT_IDS':'owner-id',
            'ENNOIC_REMINDER_SIGNING_KEY':str(self.root/'sign.pem'),
            'ENNOIC_REMINDER_FCM_CREDENTIALS':str(self.root/'normal-sender.json'),
            'ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS':str(self.root/'owner-pilot-sender.json'),
            'ENNOIC_REMINDER_OWNER_PILOT_FIREBASE_PROJECT':'ennoic-test'}
        self.path=self.root/'pilot.json'

    def load(self):
        self.path.write_text(json.dumps(self.values));return runner.load(self.path)

    def test_external_owner_configuration_and_default_inspect_only(self):
        self.assertEqual(self.load(),self.values)
        with patch.object(runner,'inspect',return_value={'mode':'off'}) as inspect, \
                patch.object(runner,'require_live') as live, \
                patch('sys.argv',['runner','--config',str(self.path)]):
            runner.main();inspect.assert_called_once();live.assert_not_called()

    def test_staging_database_other_account_and_extra_environment_are_refused(self):
        for name,value in (('DATABASE_URL','sqlite:///staging.sqlite3'),
                ('DATABASE_URL','postgresql://fixture:fixture@ep-fixture.neon.tech/fixture?sslmode=disable'),
                ('ENNOIC_REMINDER_ORIGIN','https://lionshaft.pythonanywhere.com'),
                ('ENNOIC_REMINDER_ACCOUNT_IDS','owner-id,other-id'),('ENNOIC_TASK_DB','staging.sqlite3')):
            with self.subTest(name=name),patch.dict(self.values,{name:value}):
                with self.assertRaises(ValueError):self.load()

    def test_owner_pilot_sender_project_and_file_are_required(self):
        for name,value in (('ENNOIC_REMINDER_OWNER_PILOT_FIREBASE_PROJECT','wrong-project'),
                ('ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS','')):
            with self.subTest(name=name),patch.dict(self.values,{name:value}):
                with self.assertRaises(ValueError):self.load()

    def test_all_flags_mode_and_dedicated_file_are_independent_gates(self):
        flags=('ENNOIC_REMINDERS_ENABLED','ENNOIC_REMINDER_CALLS_ENABLED','ENNOIC_REMINDER_SEND_APPROVED','ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT')
        values={key:'true' for key in flags}
        state={'mode':'owner_pilot','dedicated_sender_file_present':True}
        runner.require_live(values,state)
        for flag in flags:
            with self.subTest(flag=flag),patch.dict(values,{flag:'false'}):
                with self.assertRaises(PermissionError):runner.require_live(values,state)
        for change in ({'mode':'limited'},{'mode':'off'},{'dedicated_sender_file_present':False}):
            with patch.dict(state,change):
                with self.assertRaises(PermissionError):runner.require_live(values,state)


if __name__=='__main__':unittest.main()
