"""Exercise the complete workflow in a temporary DB, blocking every HTTP send."""
from pathlib import Path
import json
import sys
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'tests')]
from test_reminders import ReminderTests
from reminders import service,worker
import task_store


def main():
    fixture=ReminderTests()
    with patch('requests.sessions.Session.request',side_effect=AssertionError('Network is forbidden in simulation')):
        try:
            fixture.setUp()
            task,cycle,invitation=fixture.invitation()
            prepared=service.invitation_action(fixture.bound,invitation,'prepare',fixture.at)
            answered=service.invitation_action(fixture.bound,invitation,'answer',fixture.at)
            preserved=task_store.get_task(task['id'],user_id=fixture.user['id'])['status']=='open'
            task_store.update_task(task['id'],{'due_date':'2026-12-20'},user_id=fixture.user['id'])
            cancelled=False
            try:service.invitation_action(fixture.bound,invitation,'renew',fixture.at)
            except ValueError:cancelled=True
            worker.tick(at=fixture.at,transport=fixture.sender)
            print(json.dumps({'database':'temporary; deleted on exit','network':'blocked','packet_types':[m['payload']['type'] for m in fixture.sender.messages],
                'prepare':prepared['state'],'answer':answered['state'],'answer_preserves_task':preserved,'postponement_cancels_lease':cancelled,
                'real_calls':0,'real_notifications':0},indent=2))
        finally:fixture.doCleanups()


if __name__=='__main__':main()
