"""Transactional reminder state. All delivery is performed outside transactions."""
from contextlib import contextmanager
import hashlib
import json
import secrets
import time
import database
from . import policy


def now():
    return int(time.time())


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def uid():
    return secrets.token_urlsafe(24)


def lock_account(db, user_id):
    db.execute("BEGIN IMMEDIATE")
    if database.uses_postgres():
        # One lock order for global kill, worker and browser/device mutations.
        db.execute("SELECT id FROM reminder_control WHERE id=1 FOR UPDATE").fetchone()
        if user_id:
            db.execute("SELECT id FROM users WHERE id=? FOR UPDATE", (user_id,)).fetchone()


@contextmanager
def transaction(user_id=None):
    with database.connection() as db:
        lock_account(db, user_id)
        yield db


def mode(db):
    return db.execute("SELECT mode FROM reminder_control WHERE id=1").fetchone()["mode"]


def account(db, user_id):
    row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(row) if row and row["email_verified"] and not row["deleted_at"] and policy.allowed(user_id) else None


def preferences(db, user_id):
    row = db.execute("SELECT * FROM reminder_preferences WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else {"user_id": user_id, "enabled": 0, "calls_enabled": 0,
        "consent_version": None, "consent_at": None, "zone": "UTC", "minute": 1080,
        "delay_seconds": 1800, "blocked_json": "[]", "busy_until": 0, "version": 0}


def cancel(db, user_id, cycle_id=None, reason="disabled"):
    where, args = "user_id=?", [user_id]
    if cycle_id:
        where += " AND id=?"
        args.append(cycle_id)
    db.execute(f"UPDATE reminder_cycles SET state='cancelled' WHERE {where} AND state NOT IN ('acked','cancelled')", args)
    db.execute(f"UPDATE reminder_jobs SET state='cancelled',reason=? WHERE cycle_id IN (SELECT id FROM reminder_cycles WHERE {where}) AND state IN ('pending','leased')", [reason] + args)
    inv_where = "user_id=?" + (" AND cycle_id=?" if cycle_id else "")
    db.execute(f"UPDATE reminder_invitations SET state='cancelled',cancel_pending=1,lease_until=0 WHERE {inv_where} AND state IN ('reserved','sent','unknown','ringing','answered')", args)


def set_mode(value):
    if value not in policy.MODES:
        raise ValueError("Unknown reminder mode.")
    with transaction() as db:
        db.execute("UPDATE reminder_control SET mode=?,version=version+1 WHERE id=1", (value,))
        if value == "normal_only":
            db.execute("UPDATE reminder_invitations SET state='cancelled',cancel_pending=1,lease_until=0 WHERE state IN ('reserved','sent','unknown','ringing','answered')")
            db.execute("UPDATE reminder_jobs SET state='cancelled',reason='call_kill_switch' WHERE kind='call' AND state IN ('pending','leased')")
        if value in {"off", "shadow"}:
            for row in db.execute("SELECT user_id FROM reminder_preferences").fetchall():
                cancel(db, row["user_id"], reason="kill_switch")
                db.execute("UPDATE reminder_task_settings SET armed=0 WHERE user_id=?", (row["user_id"],))


def save_preferences(user_id, data):
    keys = {"enabled", "calls_enabled", "consent", "zone", "minute", "delay_seconds", "blocked", "busy_until"}
    if not isinstance(data, dict) or set(data) - keys:
        raise ValueError("Unsupported reminder setting.")
    with transaction(user_id) as db:
        if not account(db, user_id):
            raise PermissionError()
        old = preferences(db, user_id)
        value = {**old}
        for key in ("enabled", "calls_enabled"):
            if key in data:
                if type(data[key]) is not bool:
                    raise ValueError("Switches must be true or false.")
                value[key] = int(data[key])
        if value["calls_enabled"] and (not old["calls_enabled"] or old["consent_version"] != policy.CONSENT):
            if data.get("consent") != policy.CONSENT or not value["enabled"]:
                raise ValueError("Explicit current call consent and normal reminders are required.")
            value["consent_version"], value["consent_at"] = policy.CONSENT, now()
        if not value["enabled"]:
            value["calls_enabled"] = 0
        if "zone" in data:
            policy.zone(data["zone"])
            value["zone"] = data["zone"]
        for key, low, high in (("minute", 0, 1439), ("delay_seconds", 60, 86400), ("busy_until", 0, now() + 31*86400)):
            if key in data:
                value[key] = policy.integer(data[key], low, high, key)
        if "blocked" in data:
            value["blocked_json"] = json.dumps(policy.intervals(data["blocked"]), separators=(",", ":"))
        if value["enabled"] and not old["enabled"] and "blocked" not in data:
            value["blocked_json"] = json.dumps([{"days": list(range(7)), "start": 1320, "end": 480}])
        # Every schedule/consent change cancels old work. User must rearm explicitly.
        cancel(db, user_id, reason="preferences_changed")
        db.execute("UPDATE reminder_task_settings SET armed=0 WHERE user_id=?", (user_id,))
        columns = ["enabled", "calls_enabled", "consent_version", "consent_at", "zone", "minute", "delay_seconds", "blocked_json", "busy_until"]
        db.execute("INSERT INTO reminder_preferences(user_id) VALUES(?) ON CONFLICT(user_id) DO NOTHING", (user_id,))
        db.execute("UPDATE reminder_preferences SET " + ",".join(f"{key}=?" for key in columns) + ",version=version+1 WHERE user_id=?", [value[key] for key in columns] + [user_id])
        return preferences(db, user_id)


def disable_calls(user_id):
    """Immediate account call stop that preserves ordinary reminder work."""
    with transaction(user_id) as db:
        if not account(db, user_id):
            raise PermissionError()
        db.execute("UPDATE reminder_preferences SET calls_enabled=0,consent_version=NULL,consent_at=NULL,version=version+1 WHERE user_id=?", (user_id,))
        version = preferences(db, user_id)["version"]
        db.execute("UPDATE reminder_cycles SET pref_version=? WHERE user_id=? AND state IN ('planned','notified')", (version, user_id))
        db.execute("UPDATE reminder_jobs SET state='cancelled',reason='consent_revoked' WHERE kind='call' AND state IN ('pending','leased') AND cycle_id IN (SELECT id FROM reminder_cycles WHERE user_id=?)", (user_id,))
        db.execute("UPDATE reminder_invitations SET state='cancelled',cancel_pending=1,lease_until=0 WHERE user_id=? AND state IN ('reserved','sent','unknown','ringing','answered')", (user_id,))


def arm(user_id, task_id, *, minute=None, snooze=0):
    with transaction(user_id) as db:
        user, pref = account(db, user_id), preferences(db, user_id)
        task = db.execute("SELECT * FROM tasks WHERE id=? AND user_id=?", (task_id, user_id)).fetchone()
        if not user or not task:
            raise LookupError("Task not found.")
        if not pref["enabled"] or task["status"] != "open" or not task["due_date"]:
            raise ValueError("Enable reminders and choose an open task with a deadline.")
        minute = pref["minute"] if minute is None else policy.integer(minute, 0, 1439, "Reminder minute")
        remind_at, due_at = policy.schedule(task["due_date"], minute, pref["zone"], snooze)
        remind_at = policy.next_allowed(pref, remind_at)
        if remind_at < now() - 7200 and not snooze:
            raise ValueError("This reminder time is stale; choose Remind later to schedule a fresh reminder.")
        cancel_ids = db.execute("SELECT id FROM reminder_cycles WHERE user_id=? AND task_ref=?", (user_id, task_id)).fetchall()
        if db.execute("SELECT COUNT(*) AS n FROM reminder_cycles WHERE user_id=?", (user_id,)).fetchone()["n"] >= 1000:
            raise ValueError("Reminder storage safety limit reached. Remove old reminder history before rearming.")
        for row in cancel_ids:
            cancel(db, user_id, row["id"], "rearmed")
        db.execute("INSERT INTO reminder_task_settings(task_id,user_id) VALUES(?,?) ON CONFLICT(task_id) DO NOTHING", (task_id, user_id))
        db.execute("UPDATE reminder_task_settings SET armed=1,minute=?,snoozed_until=?,generation=generation+1 WHERE task_id=? AND user_id=?", (minute, snooze, task_id, user_id))
        generation = db.execute("SELECT generation FROM reminder_task_settings WHERE task_id=?", (task_id,)).fetchone()["generation"]
        cycle_id = uid()
        db.execute("INSERT INTO reminder_cycles(id,user_id,task_id,task_ref,revision,generation,pref_version,remind_at,due_at) VALUES(?,?,?,?,?,?,?,?,?)", (cycle_id, user_id, task_id, task_id, task["reminder_revision"], generation, pref["version"], remind_at, due_at))
        db.execute("INSERT INTO reminder_jobs(id,cycle_id,kind,run_at) VALUES(?,?,'normal',?)", ("normal:" + cycle_id, cycle_id, remind_at))
        return cycle_id


def context(db, cycle_id):
    cycle = db.execute("SELECT * FROM reminder_cycles WHERE id=?", (cycle_id,)).fetchone()
    if not cycle:
        return None
    cycle = dict(cycle)
    pref = preferences(db, cycle["user_id"])
    task = db.execute("SELECT * FROM tasks WHERE id=? AND user_id=?", (cycle["task_id"], cycle["user_id"])).fetchone()
    settings = db.execute("SELECT * FROM reminder_task_settings WHERE task_id=? AND user_id=?", (cycle["task_id"], cycle["user_id"])).fetchone()
    return cycle, pref, dict(task) if task else None, dict(settings) if settings else None


def eligibility(db, cycle_id, at, *, calling=False, answered=False, shadow=False):
    info = context(db, cycle_id)
    if not info:
        return "missing", None
    cycle, pref, task, settings = info
    if not account(db, cycle["user_id"]):
        return "account_disabled", info
    if mode(db) not in {"normal_only", "owner_pilot", "limited"} and not (shadow and mode(db) == "shadow"):
        return "mode_disabled", info
    if cycle["state"] in {"cancelled", "consumed"} or not answered and (cycle["state"] == "acked" or cycle["ack_at"]):
        return "acknowledged_or_cancelled", info
    if not task or task["status"] != "open":
        return "task_unavailable", info
    if not settings or not settings["armed"] or settings["generation"] != cycle["generation"] or task["reminder_revision"] != cycle["revision"]:
        return "task_changed", info
    if not pref["enabled"] or pref["version"] != cycle["pref_version"]:
        return "preferences_changed", info
    if at < settings["snoozed_until"] or policy.blocked(pref, at):
        return "quiet_or_busy", info
    if not calling:
        return ("too_early" if at < cycle["remind_at"] else "stale" if at > cycle["remind_at"] + 7200 else "eligible"), info
    if mode(db) == "normal_only":
        return "calls_disabled", info
    import os
    if os.environ.get("ENNOIC_REMINDER_CALLS_ENABLED") != "true" or not pref["calls_enabled"] or pref["consent_version"] != policy.CONSENT:
        return "calls_disabled", info
    if not cycle["posted_at"]:
        return "normal_not_posted", info
    earliest = policy.next_allowed(pref, max(cycle["due_at"], cycle["posted_at"] + pref["delay_seconds"]))
    return ("too_early" if at < earliest else "stale" if at > earliest + 7200 else "eligible"), info


def active_device(db, user_id, *, calling=False):
    rows = db.execute("SELECT d.* FROM reminder_devices d JOIN users u ON u.id=d.user_id WHERE d.user_id=? AND d.revoked=0 AND d.auth_version=u.auth_version AND u.deleted_at IS NULL ORDER BY d.created_at DESC", (user_id,)).fetchall()
    for row in rows:
        caps = json.loads(row["capabilities"])
        if caps.get("notifications") is True and (not calling or caps.get("telecom") is True and caps.get("calls") is True):
            return dict(row)
    return None


def acknowledge(db, user_id, cycle_id, at):
    row = db.execute("SELECT * FROM reminder_cycles WHERE id=? AND user_id=?", (cycle_id, user_id)).fetchone()
    if not row:
        raise LookupError("Reminder not found.")
    cancel(db, user_id, cycle_id, "acknowledged")
    db.execute("UPDATE reminder_cycles SET state='acked',ack_at=COALESCE(ack_at,?) WHERE id=?", (at, cycle_id))


def posted(device, delivery_id, at):
    with transaction(device["user_id"]) as db:
        recheck_device(db, device)
        row = db.execute("SELECT * FROM reminder_deliveries WHERE id=? AND user_id=? AND device_id=?", (delivery_id, device["user_id"], device["id"])).fetchone()
        if not row or row["expires"] <= at:
            raise LookupError("Reminder delivery expired or unavailable.")
        reason, info = eligibility(db, row["cycle_id"], at)
        if reason != "eligible":
            raise ValueError("Reminder is no longer eligible.")
        cycle, pref, _, _ = info
        db.execute("UPDATE reminder_cycles SET state='notified',posted_at=COALESCE(posted_at,?) WHERE id=?", (at, cycle["id"]))
        posted_at = db.execute("SELECT posted_at FROM reminder_cycles WHERE id=?", (cycle["id"],)).fetchone()["posted_at"]
        planned = policy.next_allowed(pref, max(cycle["due_at"], posted_at + pref["delay_seconds"]))
        db.execute("INSERT INTO reminder_jobs(id,cycle_id,kind,run_at) VALUES(?,?,'call',?) ON CONFLICT(id) DO NOTHING", ("call:"+cycle["id"], cycle["id"], planned))
        return cycle["id"]


def revoke_user(user_id):
    if not policy.enabled():
        # A kill flag denies calls, but must not suspend logout revocation and
        # leave a registration usable when the flag is turned back on. Keep
        # unmigrated installations working without creating any reminder schema.
        with database.connection() as db:
            if database.uses_postgres():
                exists = db.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='reminder_control'").fetchone()
            else:
                exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reminder_control'").fetchone()
            if not exists:
                return
    with transaction(user_id) as db:
        cancel(db, user_id)
        db.execute("UPDATE reminder_devices SET revoked=1 WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM reminder_pairs WHERE user_id=?", (user_id,))
        db.execute("UPDATE reminder_preferences SET calls_enabled=0,version=version+1 WHERE user_id=?", (user_id,))
        db.execute("UPDATE reminder_task_settings SET armed=0 WHERE user_id=?", (user_id,))


def prune_history(user_id):
    """Remove terminal history after 30 days; cumulative task budgets survive."""
    with transaction(user_id) as db:
        return db.execute("DELETE FROM reminder_cycles WHERE user_id=? AND remind_at<? AND state IN ('cancelled','acked','consumed') AND NOT EXISTS (SELECT 1 FROM reminder_invitations i WHERE i.cycle_id=reminder_cycles.id AND i.issued>=?)", (user_id, now()-30*86400, now()-30*86400)).rowcount


def authenticate(token):
    if not isinstance(token, str) or not 32 <= len(token) <= 128:
        raise PermissionError()
    with transaction() as db:
        row = db.execute("SELECT d.* FROM reminder_devices d JOIN users u ON u.id=d.user_id WHERE d.token_hash=? AND d.revoked=0 AND u.auth_version=d.auth_version AND u.email_verified=1 AND u.deleted_at IS NULL", (digest(token),)).fetchone()
        if not row or not policy.allowed(row["user_id"]):
            raise PermissionError()
        return dict(row)


def recheck_device(db, device):
    row = db.execute("SELECT * FROM reminder_devices WHERE id=? AND user_id=? AND revoked=0 AND token_hash=?", (device["id"], device["user_id"], device["token_hash"])).fetchone()
    user = account(db, device["user_id"])
    if not row or not user or row["auth_version"] != user["auth_version"]:
        raise PermissionError()


def invitation_action(device, invitation_id, action, at):
    with transaction(device["user_id"]) as db:
        recheck_device(db, device)
        row = db.execute("SELECT * FROM reminder_invitations WHERE id=? AND user_id=? AND device_id=?", (invitation_id, device["user_id"], device["id"])).fetchone()
        if not row:
            raise LookupError("Invitation unavailable.")
        row = dict(row)
        if action in {"decline", "missed", "ended"}:
            target = {"decline": "declined", "missed": "missed", "ended": "ended"}[action]
            if row["state"] == target:
                return {"state": target}
            if row["state"] in {"cancelled", "declined", "missed", "ended"} or action == "ended" and row["state"] != "answered":
                raise ValueError("Invitation is no longer active.")
            if action in {"decline", "missed"} and row["state"] == "answered":
                raise ValueError("An answered call can only end.")
            db.execute("UPDATE reminder_invitations SET state=?,lease_until=0 WHERE id=?", (target, invitation_id))
            db.execute("UPDATE reminder_cycles SET state='consumed' WHERE id=? AND state NOT IN ('acked','cancelled')", (row["cycle_id"],))
            return {"state": target}
        if action not in {"prepare", "renew", "answer"}:
            raise ValueError("Unknown call action.")
        reason, _ = eligibility(db, row["cycle_id"], at, calling=True, answered=row["state"] == "answered")
        selected = active_device(db, device["user_id"], calling=True)
        deadline = row["playback_until"] if row["state"] == "answered" else row["expires"]
        if reason != "eligible" or not selected or selected["id"] != device["id"] or deadline <= at or row["state"] not in {"reserved", "sent", "unknown", "ringing", "answered"}:
            raise ValueError("Call no longer authorized.")
        if action == "answer" and row["state"] != "answered":
            # Invitation expiry limits ringing, not an already authorized recording.
            # A repeated Answer must never extend this bounded playback deadline.
            deadline = at + 20
            db.execute("UPDATE reminder_invitations SET playback_until=? WHERE id=?", (deadline, invitation_id))
        lease = min(at + 5, deadline)
        state = "answered" if action == "answer" or row["state"] == "answered" else "ringing"
        db.execute("UPDATE reminder_invitations SET state=?,lease_until=? WHERE id=?", (state, lease, invitation_id))
        if action == "answer":
            # Do not call acknowledge(), which cancels this invitation's own playback.
            db.execute("UPDATE reminder_cycles SET state='acked',ack_at=? WHERE id=?", (at, row["cycle_id"]))
        return {"state": state, "lease_until": lease}
