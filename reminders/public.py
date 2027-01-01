"""Public release orchestration. Only called behind the V2 feature gate.

No model can execute an action. All effects use existing transaction/eligibility
locks; model text/timing are advisory and generated outside those locks.
"""
import json
import os
from datetime import datetime, timezone
import database
from . import policy, service


def event(db, cycle, kind, text, key):
    conversation_id=cycle.get("conversation_id")
    if not conversation_id:
        recent=db.execute("SELECT id FROM conversations WHERE user_id=? ORDER BY updated_at DESC,id LIMIT 1",(cycle["user_id"],)).fetchone()
        conversation_id=recent["id"] if recent else "reminders:"+cycle["user_id"]
        if not recent:
            stamp=datetime.now(timezone.utc).isoformat()
            db.execute("INSERT INTO conversations(id,user_id,title,pinned,messages_json,created_at,updated_at) VALUES(?,?,?,0,'[]',?,?) ON CONFLICT(id) DO NOTHING",(conversation_id,cycle["user_id"],"Ennoic reminders",stamp,stamp))
        db.execute("UPDATE reminder_cycles SET conversation_id=COALESCE(conversation_id,?) WHERE id=?",(conversation_id,cycle["id"]))
    db.execute("INSERT INTO reminder_events(id,user_id,cycle_id,conversation_id,kind,text,created_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
               (key, cycle["user_id"], cycle["id"], conversation_id, kind, text[:600], service.now()))


def flush_events(limit=50):
    # Publish with the same user-row lock used by append_conversation_turn.
    # Crash between append and published flag cannot duplicate a chat entry.
    with database.connection() as db:
        pending=[dict(r) for r in db.execute("SELECT * FROM reminder_events WHERE published=0 AND kind NOT IN ('owner_pilot_test_call','owner_pilot_test_sent','owner_pilot_test_uncertain') ORDER BY created_at,id LIMIT ?", (limit,)).fetchall()]
    for item in pending:
        with service.transaction(item["user_id"]) as db:
            row=db.execute("SELECT * FROM reminder_events WHERE id=? AND published=0", (item["id"],)).fetchone()
            if not row:
                continue
            conversation=None
            if row["conversation_id"]:
                conversation=db.execute("SELECT * FROM conversations WHERE id=? AND user_id=?", (row["conversation_id"],row["user_id"])).fetchone()
                # Deleted relevant history stays deleted; do not recreate it.
                if not conversation:
                    db.execute("UPDATE reminder_events SET published=1 WHERE id=?",(row["id"],));continue
            if not conversation:
                conversation=db.execute("SELECT * FROM conversations WHERE user_id=? ORDER BY updated_at DESC,id LIMIT 1",(row["user_id"],)).fetchone()
            if not conversation:
                cid="reminders:"+row["user_id"]
                stamp=datetime.fromtimestamp(row["created_at"],timezone.utc).isoformat()
                db.execute("INSERT INTO conversations(id,user_id,title,pinned,messages_json,created_at,updated_at) VALUES(?,?,?,0,'[]',?,?) ON CONFLICT(id) DO NOTHING",(cid,row["user_id"],"Ennoic reminders",stamp,stamp))
                conversation=db.execute("SELECT * FROM conversations WHERE id=? AND user_id=?",(cid,row["user_id"])).fetchone()
            messages=json.loads(conversation["messages_json"])
            if not any(m.get("event_id")==row["id"] for m in messages):
                # Do not grow a chat indefinitely; retain audit separately at cap.
                if len(messages)<2000:
                    messages.append({"role":"assistant" if row["kind"]=="assistant_reminder" else "system","kind":"reminder_message" if row["kind"]=="assistant_reminder" else "reminder_event","event_id":row["id"],"event":row["kind"],"text":row["text"],"created_at":row["created_at"]})
                    db.execute("UPDATE conversations SET messages_json=?,updated_at=? WHERE id=? AND user_id=?",(json.dumps(messages),datetime.now(timezone.utc).isoformat(),conversation["id"],row["user_id"]))
            db.execute("UPDATE reminder_events SET published=1,conversation_id=? WHERE id=?",(conversation["id"],row["id"]))
            db.execute("UPDATE reminder_cycles SET conversation_id=COALESCE(conversation_id,?) WHERE id=?",(conversation["id"],row["cycle_id"]))


def timing(db, cycle, pref):
    default=policy.public_timing(pref.get("intensity","balanced"))
    row=db.execute("SELECT followup_seconds,call_seconds FROM reminder_content WHERE cycle_id=? AND state='ready'",(cycle["id"],)).fetchone()
    return (row["followup_seconds"],row["call_seconds"]) if row else default


def posted(db, row, cycle, pref, at):
    stage=row["stage"]
    # A duplicate posting receipt does not move either timer or reserve a job twice.
    if stage==0:
        db.execute("UPDATE reminder_cycles SET state='notified',posted_at=COALESCE(posted_at,?) WHERE id=?",(at,cycle["id"]))
        first=db.execute("SELECT posted_at FROM reminder_cycles WHERE id=?",(cycle["id"],)).fetchone()["posted_at"]
        wait,_=timing(db,cycle,pref)
        planned=policy.available_after(pref,first,wait)
        db.execute("INSERT INTO reminder_jobs(id,cycle_id,kind,run_at,stage) VALUES(?,?,'normal',?,1) ON CONFLICT(id) DO NOTHING",("warning:"+cycle["id"],cycle["id"],planned))
        text="Ennoic sent a gentle task reminder. Delivery does not mean it was read."
    else:
        db.execute("UPDATE reminder_cycles SET warning_posted_at=COALESCE(warning_posted_at,?) WHERE id=?",(at,cycle["id"]))
        warning=db.execute("SELECT warning_posted_at FROM reminder_cycles WHERE id=?",(cycle["id"],)).fetchone()["warning_posted_at"]
        _,wait=timing(db,cycle,pref)
        planned=policy.next_allowed(pref,max(cycle["due_at"],policy.available_after(pref,warning,wait)))
        db.execute("UPDATE reminder_cycles SET next_call_at=COALESCE(next_call_at,?) WHERE id=?",(planned,cycle["id"]))
        db.execute("INSERT INTO reminder_jobs(id,cycle_id,kind,run_at) VALUES(?,?,'call',?) ON CONFLICT(id) DO NOTHING",("call:"+cycle["id"],cycle["id"],planned))
        text="Ennoic sent a follow-up: a reminder call may follow if this overdue task remains unacknowledged."
    event(db,cycle,"reminder_posted",text,"posted:"+row["id"])
    title=db.execute("SELECT title FROM tasks WHERE id=? AND user_id=?",(cycle["task_id"],cycle["user_id"])).fetchone()
    if title:
        reminder=("Just a heads-up about your task: " if stage==0 else "Your task still needs attention. A reminder call may follow if it is overdue: ")+title["title"][:200]
        event(db,cycle,"assistant_reminder",reminder,"message:"+row["id"])


def terminal(db, invitation, info, target, at):
    cycle,pref,_,_=info
    event(db,cycle,"call_"+target,{"declined":"Reminder call declined. No more calls for this overdue episode.","missed":"Reminder call was not answered. No voice conversation took place.","ended":"Reminder call ended.","answered":"Reminder call answered; a short one-way recording was offered."}[target],invitation["id"]+":"+target)
    if target=="declined":
        db.execute("UPDATE reminder_episodes SET declined=1 WHERE user_id=? AND task_ref=? AND episode_key=?",(cycle["user_id"],cycle["task_ref"],cycle["episode_key"]))
    if target=="missed" and invitation["attempt"]<policy.episode_limit() and not cycle["ack_at"]:
        wait=policy.integer(int(os.environ.get("ENNOIC_REMINDER_REPEAT_AVAILABLE_SECONDS","10800")),10800,7*86400,"Repeat wait")
        planned=policy.available_after(pref,at,wait)
        db.execute("UPDATE reminder_cycles SET next_call_at=? WHERE id=?",(planned,cycle["id"]))
        db.execute("INSERT INTO reminder_jobs(id,cycle_id,kind,run_at,attempt) VALUES(?,?,'call',?,?) ON CONFLICT(id) DO NOTHING",("repeat:"+cycle["id"],cycle["id"],planned,invitation["attempt"]+1))
        return
    if target!="answered":
        db.execute("UPDATE reminder_cycles SET state='consumed' WHERE id=? AND state NOT IN ('acked','cancelled')",(cycle["id"],))


def maintenance(at):
    """Recover expired reservations without replaying any uncertain send."""
    with service.transaction() as db:
        rows=db.execute("SELECT * FROM reminder_invitations WHERE state IN ('reserved','sent','unknown','ringing','answered') AND CASE WHEN state='answered' THEN playback_until ELSE expires END <= ? ORDER BY issued LIMIT 50",(at,)).fetchall()
        for raw in rows:
            row=dict(raw);info=service.context(db,row["cycle_id"])
            target="ended" if row["state"]=="answered" else "missed"
            db.execute("UPDATE reminder_invitations SET state=?,lease_until=0,cancel_pending=1 WHERE id=?",(target,row["id"]))
            if info:
                terminal(db,row,info,target,at)
        # Retention is bounded and does not discard rolling call accounting.
        db.execute("DELETE FROM reminder_enrollments WHERE expires<?",(at-600,))
        db.execute("DELETE FROM reminder_preference_proposals WHERE expires<?",(at-86400,))
        db.execute("DELETE FROM reminder_content WHERE created_at<?",(at-7*86400,))
        db.execute("DELETE FROM reminder_generation_budget WHERE day<?",(datetime.fromtimestamp(at-32*86400,timezone.utc).date().isoformat(),))
        db.execute("DELETE FROM reminder_events WHERE published=1 AND created_at<?",(at-30*86400,))


def upgrade_legacy_cycles(at, limit=50):
    with database.connection() as db:
        rows=[dict(r) for r in db.execute("""SELECT c.id,c.user_id FROM reminder_cycles c
            JOIN tasks t ON t.id=c.task_id AND t.user_id=c.user_id
            JOIN reminder_preferences p ON p.user_id=c.user_id
            WHERE c.state IN ('planned','notified') AND c.episode_key IS NULL
              AND t.status='open' AND p.enabled=1
              AND c.revision=t.reminder_revision AND c.pref_version=p.version
            ORDER BY c.user_id,c.id LIMIT ?""",(limit,)).fetchall()]
    for candidate in rows:
        user_id,cycle_id=candidate["user_id"],candidate["id"]
        if not policy.allowed(user_id):
            continue
        with service.transaction(user_id) as db:
            raw=db.execute("""SELECT c.*,t.due_date,t.due_time,t.status AS task_status,
                    t.reminder_revision,p.version AS current_pref_version
                FROM reminder_cycles c
                JOIN tasks t ON t.id=c.task_id AND t.user_id=c.user_id
                JOIN reminder_preferences p ON p.user_id=c.user_id
                WHERE c.id=? AND c.user_id=?""",(cycle_id,user_id)).fetchone()
            if not raw:
                continue
            cycle=dict(raw)
            pref=service.preferences(db,user_id)
            if (cycle["state"] not in {"planned","notified"} or cycle["episode_key"] is not None
                    or cycle["task_status"]!="open" or not pref["enabled"]
                    or cycle["revision"]!=cycle["reminder_revision"]
                    or cycle["pref_version"]!=cycle["current_pref_version"]):
                continue
            if cycle["remind_at"]<at-7200 or cycle["state"]=="notified" and not cycle["posted_at"]:
                service.cancel(db,user_id,cycle_id,"legacy_cycle_replanned")
                continue
            episode_key=str(cycle["due_date"])+"T"+(cycle["due_time"] or "date-only")
            setting=db.execute("SELECT calls_used FROM reminder_task_settings WHERE task_id=? AND user_id=?",(cycle["task_id"],user_id)).fetchone()
            used=setting["calls_used"] if setting else 0
            declined=db.execute("""SELECT 1 FROM reminder_invitations i
                JOIN reminder_cycles c ON c.id=i.cycle_id
                WHERE c.user_id=? AND c.task_ref=? AND c.revision=? AND i.state='declined' LIMIT 1""",
                (user_id,cycle["task_ref"],cycle["revision"])).fetchone()
            db.execute("INSERT INTO reminder_episodes(user_id,task_ref,episode_key,calls_used,declined) VALUES(?,?,?,?,?) ON CONFLICT(user_id,task_ref,episode_key) DO NOTHING",
                (user_id,cycle["task_ref"],episode_key,used,int(bool(declined))))
            db.execute("UPDATE reminder_cycles SET episode_key=? WHERE id=? AND episode_key IS NULL",(episode_key,cycle_id))
            if cycle["state"]=="notified" and not cycle["warning_posted_at"]:
                warning_id="warning:"+cycle_id
                existing=db.execute("SELECT id FROM reminder_jobs WHERE id=?",(warning_id,)).fetchone()
                if not existing:
                    old_call=db.execute("SELECT id FROM reminder_jobs WHERE id=? AND cycle_id=?",("call:"+cycle_id,cycle_id)).fetchone()
                    if old_call:
                        db.execute("UPDATE reminder_jobs SET id=?,state='cancelled',reason='v2_warning_required',lease_owner=NULL,lease_until=0 WHERE id=?",
                            ("legacy-call:"+cycle_id,old_call["id"]))
                    followup,_=timing(db,cycle,pref)
                    planned=policy.available_after(pref,cycle["posted_at"],followup)
                    db.execute("INSERT INTO reminder_jobs(id,cycle_id,kind,run_at,stage) VALUES(?,?,'normal',?,1) ON CONFLICT(id) DO NOTHING",
                        (warning_id,cycle_id,planned))


def reconcile(at, limit=50):
    """Bounded automatic enrollment. No timer thread and no model invocation.

    Cancelled work from a task revision/zone change can be safely replanned.
    Acknowledged work for the current task revision never silently rearms.
    """
    upgrade_legacy_cycles(at,limit)
    with database.connection() as db:
        rows=[dict(r) for r in db.execute("""SELECT t.id,t.user_id,t.due_date,p.minute,p.zone,t.due_time FROM tasks t
            JOIN reminder_preferences p ON p.user_id=t.user_id
            LEFT JOIN reminder_task_settings s ON s.task_id=t.id AND s.user_id=t.user_id
            WHERE t.status='open' AND t.due_date IS NOT NULL AND p.enabled=1
            AND COALESCE(s.opt_out,0)=0
            AND NOT EXISTS (SELECT 1 FROM reminder_cycles c WHERE c.task_ref=t.id AND c.user_id=t.user_id
              AND c.revision=t.reminder_revision AND (c.state IN ('acked','consumed') OR c.pref_version=p.version AND c.state IN ('planned','notified')))
            ORDER BY t.user_id,t.id LIMIT ?""",(limit,)).fetchall()]
    for row in rows:
        if not policy.allowed(row["user_id"]):
            continue
        try:
            scheduled,_=policy.schedule(str(row["due_date"]),row["minute"],row["zone"],due_time=row.get("due_time"))
            service.arm(row["user_id"],row["id"],snooze=max(at,scheduled),automatic=True)
        except (ValueError,LookupError,PermissionError):
            continue
