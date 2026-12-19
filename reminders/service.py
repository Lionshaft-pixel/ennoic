"""Transactional reminder state. All delivery is performed outside transactions."""
from contextlib import contextmanager, nullcontext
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


def lock_account(db, user_id, *, shared_runtime=False):
    db.execute("BEGIN IMMEDIATE")
    if database.uses_postgres():
        # One lock order for global kill, worker and browser/device mutations.
        runtime_lock="SHARE" if policy.v2() and (user_id or shared_runtime) else "UPDATE"
        db.execute("SELECT id FROM reminder_control WHERE id=1 FOR "+runtime_lock).fetchone()
        if user_id:
            db.execute("SELECT id FROM users WHERE id=? FOR UPDATE", (user_id,)).fetchone()


@contextmanager
def transaction(user_id=None, *, shared_runtime=False):
    with database.connection() as db:
        lock_account(db, user_id,shared_runtime=shared_runtime)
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
        "delay_seconds": 1800, "blocked_json": "[]", "busy_until": 0, "version": 0, **({"intensity":"balanced"} if policy.v2() else {})}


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


def save_preferences(user_id, data, *, _db=None):
    keys = {"enabled", "calls_enabled", "consent", "zone", "minute", "delay_seconds", "blocked", "busy_until"} | ({"intensity"} if policy.v2() else set())
    if not isinstance(data, dict) or set(data) - keys:
        raise ValueError("Unsupported reminder setting.")
    with (nullcontext(_db) if _db is not None else transaction(user_id)) as db:
        if not account(db, user_id):
            raise PermissionError()
        old = preferences(db, user_id)
        value = {**old}
        for key in ("enabled", "calls_enabled"):
            if key in data:
                if type(data[key]) is not bool:
                    raise ValueError("Switches must be true or false.")
                value[key] = int(data[key])
        if value["calls_enabled"] and (not old["calls_enabled"] or old["consent_version"] != policy.consent()):
            if data.get("consent") != policy.consent() or not value["enabled"]:
                raise ValueError("Explicit current call consent and normal reminders are required.")
            value["consent_version"], value["consent_at"] = policy.consent(), now()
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
        if policy.v2() and "intensity" in data:
            if data["intensity"] not in {"gentle","balanced","persistent"}:
                raise ValueError("Choose Gentle, Balanced or Persistent.")
            value["intensity"]=data["intensity"]
        # Every schedule/consent change cancels old work. User must rearm explicitly.
        cancel(db, user_id, reason="preferences_changed")
        db.execute("UPDATE reminder_task_settings SET armed=0 WHERE user_id=?", (user_id,))
        columns = ["enabled", "calls_enabled", "consent_version", "consent_at", "zone", "minute", "delay_seconds", "blocked_json", "busy_until"] + (["intensity"] if policy.v2() else [])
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


def arm(user_id, task_id, *, minute=None, snooze=0, automatic=False, _db=None):
    with (nullcontext(_db) if _db is not None else transaction(user_id)) as db:
        user, pref = account(db, user_id), preferences(db, user_id)
        task = db.execute("SELECT * FROM tasks WHERE id=? AND user_id=?", (task_id, user_id)).fetchone()
        if not user or not task:
            raise LookupError("Task not found.")
        if not pref["enabled"] or task["status"] != "open" or not task["due_date"]:
            raise ValueError("Enable reminders and choose an open task with a deadline.")
        if policy.v2() and automatic:
            existing=db.execute("SELECT id FROM reminder_cycles WHERE user_id=? AND task_ref=? AND revision=? AND (state IN ('acked','consumed') OR pref_version=? AND state IN ('planned','notified')) LIMIT 1",(user_id,task_id,task["reminder_revision"],pref["version"])).fetchone()
            if existing:
                return existing["id"]
        minute = pref["minute"] if minute is None else policy.integer(minute, 0, 1439, "Reminder minute")
        remind_at, due_at = policy.schedule(task["due_date"], minute, pref["zone"], snooze,dict(task).get("due_time") if policy.v2() else None)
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
        if policy.v2():
            db.execute("UPDATE reminder_task_settings SET opt_out=0 WHERE task_id=? AND user_id=?",(task_id,user_id))
            episode_key=str(task["due_date"])+"T"+(dict(task).get("due_time") or "date-only")
            previous=db.execute("SELECT 1 FROM reminder_episodes WHERE user_id=? AND task_ref=? LIMIT 1",(user_id,task_id)).fetchone()
            used=db.execute("SELECT calls_used FROM reminder_task_settings WHERE task_id=? AND user_id=?",(task_id,user_id)).fetchone()["calls_used"]
            db.execute("INSERT INTO reminder_episodes(user_id,task_ref,episode_key,calls_used) VALUES(?,?,?,?) ON CONFLICT(user_id,task_ref,episode_key) DO NOTHING",(user_id,task_id,episode_key,0 if previous else used))
        cycle_id = uid()
        db.execute("INSERT INTO reminder_cycles(id,user_id,task_id,task_ref,revision,generation,pref_version,remind_at,due_at) VALUES(?,?,?,?,?,?,?,?,?)", (cycle_id, user_id, task_id, task_id, task["reminder_revision"], generation, pref["version"], remind_at, due_at))
        if policy.v2():
            db.execute("UPDATE reminder_cycles SET episode_key=? WHERE id=?",(episode_key,cycle_id))
            origin=db.execute("SELECT conversation_id FROM reminder_task_origins WHERE task_id=? AND user_id=?",(task_id,user_id)).fetchone()
            if origin:
                db.execute("UPDATE reminder_cycles SET conversation_id=? WHERE id=?",(origin["conversation_id"],cycle_id))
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
    return eligibility_snapshot(info, account(db, info[0]["user_id"]), mode(db), at,
                                calling=calling, answered=answered, shadow=shadow)


def eligibility_snapshot(info, user, runtime, at, *, calling=False, answered=False, shadow=False):
    """The same policy for ordinary reads and the locked native call snapshot."""
    cycle, pref, task, settings = info
    if not user:
        return "account_disabled", info
    if runtime not in {"normal_only", "owner_pilot", "limited"} and not (shadow and runtime == "shadow"):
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
    if runtime == "normal_only":
        return "calls_disabled", info
    import os
    if os.environ.get("ENNOIC_REMINDER_CALLS_ENABLED") != "true" or not pref["calls_enabled"] or pref["consent_version"] != policy.consent():
        return "calls_disabled", info
    if policy.v2():
        if not cycle.get("escalation_allowed",1):
            return "not_recommended",info
        if not cycle.get("warning_posted_at"):
            return "warning_not_posted",info
        earliest=cycle.get("next_call_at")
        if not earliest:
            return "too_early",info
        return ("too_early" if at<earliest else "stale" if at>earliest+7200 else "eligible"),info
    if not cycle["posted_at"]:
        return "normal_not_posted", info
    earliest = policy.next_allowed(pref, max(cycle["due_at"], cycle["posted_at"] + pref["delay_seconds"]))
    return ("too_early" if at < earliest else "stale" if at > earliest + 7200 else "eligible"), info


def active_device(db, user_id, *, calling=False):
    rows = db.execute("SELECT d.* FROM reminder_devices d JOIN users u ON u.id=d.user_id WHERE d.user_id=? AND d.revoked=0 AND d.auth_version=u.auth_version AND u.deleted_at IS NULL ORDER BY d.created_at DESC", (user_id,)).fetchall()
    for row in rows:
        caps = json.loads(row["capabilities"])
        if policy.v2() and caps.get("protocol")!=2:continue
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
        if policy.v2():
            from . import public
            public.posted(db,dict(row),cycle,pref,at)
            return cycle["id"]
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


def validate_device_token(token):
    if not isinstance(token, str) or not 32 <= len(token) <= 128:
        raise PermissionError()


def authenticate_locked(db, token, *, lock_user=False):
    validate_device_token(token)
    sql = "SELECT d.* FROM reminder_devices d JOIN users u ON u.id=d.user_id WHERE d.token_hash=? AND d.revoked=0 AND u.auth_version=d.auth_version AND u.email_verified=1 AND u.deleted_at IS NULL"
    if lock_user and database.uses_postgres():
        sql += " FOR UPDATE OF u"
    row = db.execute(sql, (digest(token),)).fetchone()
    if not row or not policy.allowed(row["user_id"]):
        raise PermissionError()
    return dict(row)


def authenticate(token):
    validate_device_token(token)
    with transaction() as db:
        return authenticate_locked(db, token)


def recheck_device(db, device):
    row = db.execute("SELECT * FROM reminder_devices WHERE id=? AND user_id=? AND revoked=0 AND token_hash=?", (device["id"], device["user_id"], device["token_hash"])).fetchone()
    user = account(db, device["user_id"])
    if not row or not user or row["auth_version"] != user["auth_version"]:
        raise PermissionError()


def call_snapshot(db, device, invitation_id):
    """One fresh joined read under the runtime/account locks, with no auth cache.

    Candidate devices are ordered exactly as active_device(); capabilities remain
    parsed in Python so SQLite and PostgreSQL use identical selection rules.
    """
    columns = {"c": ("id", "user_id", "task_id", "task_ref", "revision", "generation",
                      "pref_version", "remind_at", "due_at", "state", "posted_at", "ack_at"),
               "p": ("enabled", "calls_enabled", "consent_version", "zone", "delay_seconds",
                      "blocked_json", "busy_until", "version"),
               "t": ("id", "status", "reminder_revision"),
               "s": ("task_id", "armed", "generation", "snoozed_until")}
    if policy.v2():
        columns["c"] += ("warning_posted_at","next_call_at","conversation_id","episode_key","escalation_allowed")
        columns["p"] += ("intensity",)
    selected = ",".join(f"{alias}.{key} AS {alias}_{key}" for alias, keys in columns.items() for key in keys)
    rows = db.execute("""SELECT i.*, r.mode AS runtime, candidate.id AS candidate_id,
        candidate.capabilities AS candidate_capabilities, """ + selected + """
        FROM reminder_devices d JOIN users u ON u.id=d.user_id
        JOIN reminder_control r ON r.id=1
        LEFT JOIN reminder_invitations i ON i.device_id=d.id AND i.user_id=d.user_id AND i.id=?
        LEFT JOIN reminder_cycles c ON c.id=i.cycle_id AND c.user_id=d.user_id
        LEFT JOIN reminder_preferences p ON p.user_id=d.user_id
        LEFT JOIN tasks t ON t.id=c.task_id AND t.user_id=d.user_id
        LEFT JOIN reminder_task_settings s ON s.task_id=c.task_id AND s.user_id=d.user_id
        LEFT JOIN reminder_devices candidate ON candidate.user_id=d.user_id AND candidate.revoked=0 AND candidate.auth_version=u.auth_version
        WHERE d.id=? AND d.user_id=? AND d.token_hash=? AND d.revoked=0
          AND u.auth_version=d.auth_version AND u.email_verified=1 AND u.deleted_at IS NULL
        ORDER BY candidate.created_at DESC""", (invitation_id, device["id"], device["user_id"], device["token_hash"])).fetchall()
    if not rows or not policy.allowed(device["user_id"]):
        raise PermissionError()
    row = dict(rows[0])
    if row["id"] is None or row["c_id"] is None:
        raise LookupError("Invitation unavailable.")
    info = tuple({key: row[f"{alias}_{key}"] for key in keys} for alias, keys in columns.items())
    # Missing joined rows must fail closed rather than fabricate eligible state.
    info = (info[0], info[1], info[2] if row["t_id"] else None, info[3] if row["s_task_id"] else None)
    candidate_id = None
    for candidate in rows:
        if candidate["candidate_id"] is None:
            continue
        caps = json.loads(candidate["candidate_capabilities"])
        if policy.v2() and caps.get("protocol")!=2:continue
        if caps.get("notifications") is True and caps.get("telecom") is True and caps.get("calls") is True:
            candidate_id = candidate["candidate_id"]
            break
    return row, info, candidate_id


def native_invitation_action(token, invitation_id, action, *, expected_zone=None):
    # Authenticate and act within ONE transaction, always runtime then user lock.
    # Releasing/reacquiring those locks used to double the network round trips.
    validate_device_token(token)
    with transaction(shared_runtime=True) as db:
        device = authenticate_locked(db, token, lock_user=True)
        return apply_invitation_action(db, device, invitation_id, action, expected_zone=expected_zone)


def invitation_action(device, invitation_id, action, at):
    with transaction(device["user_id"]) as db:
        return apply_invitation_action(db, device, invitation_id, action, at)


def apply_invitation_action(db, device, invitation_id, action, at=None, *, expected_zone=None):
    row, info, selected_id = call_snapshot(db, device, invitation_id)
    # Do not spend the online lease while waiting for locks/snapshot reads.
    # All eligibility/deadline checks use this same fresh instant.
    at = now() if at is None else at
    if action in {"decline", "missed", "ended"}:
        target = {"decline": "declined", "missed": "missed", "ended": "ended"}[action]
        if row["state"] == target:
            return {"state": target}
        if row["state"] in {"cancelled", "declined", "missed", "ended"} or action == "ended" and row["state"] != "answered":
            raise ValueError("Invitation is no longer active.")
        if action in {"decline", "missed"} and row["state"] == "answered":
            raise ValueError("An answered call can only end.")
        db.execute("UPDATE reminder_invitations SET state=?,lease_until=0 WHERE id=?", (target, invitation_id))
        if policy.v2():
            from . import public
            public.terminal(db,row,info,target,at)
        else:
            db.execute("UPDATE reminder_cycles SET state='consumed' WHERE id=? AND state NOT IN ('acked','cancelled')", (row["cycle_id"],))
        return {"state": target}
    if policy.v2() and expected_zone is not None and info[1]["zone"]!=expected_zone:
        raise ValueError("Device time zone changed. Refresh reminder availability first.")
    if action not in {"prepare", "renew", "answer"}:
        raise ValueError("Unknown call action.")
    reason, _ = eligibility_snapshot(info, True, row["runtime"], at, calling=True, answered=row["state"] == "answered")
    deadline = row["playback_until"] if row["state"] == "answered" else row["expires"]
    if reason != "eligible" or selected_id != device["id"] or deadline <= at or row["state"] not in {"reserved", "sent", "unknown", "ringing", "answered"}:
        raise ValueError("Call no longer authorized.")
    if action == "answer" and row["state"] != "answered":
        # Invitation expiry limits ringing, not an already authorized recording.
        # A repeated Answer must never extend this bounded playback deadline.
        deadline = at + 20
        row["playback_until"] = deadline
    lease = min(at + 5, deadline)
    state = "answered" if action == "answer" or row["state"] == "answered" else "ringing"
    db.execute("UPDATE reminder_invitations SET state=?,lease_until=?,playback_until=? WHERE id=?", (state, lease, row["playback_until"], invitation_id))
    if action == "answer":
        if policy.v2():
            from . import public
            public.terminal(db,row,info,"answered",at)
        # Do not call acknowledge(), which cancels this invitation's own playback.
        db.execute("UPDATE reminder_cycles SET state='acked',ack_at=? WHERE id=?", (at, row["cycle_id"]))
        db.execute("UPDATE reminder_jobs SET state='cancelled',reason='answered' WHERE cycle_id=? AND state IN ('pending','leased')",(row["cycle_id"],))
    return {"state": state, "lease_until": lease}


def snooze_delivery(device,delivery_id,at):
    with transaction(device["user_id"]) as db:
        recheck_device(db,device)
        row=db.execute("SELECT c.task_id,c.state FROM reminder_deliveries d JOIN reminder_cycles c ON c.id=d.cycle_id WHERE d.id=? AND d.device_id=? AND d.user_id=?",(delivery_id,device["id"],device["user_id"])).fetchone()
        if not row or not row["task_id"]:raise LookupError()
        prior=db.execute("SELECT cycle_id FROM reminder_snoozes WHERE delivery_id=?",(delivery_id,)).fetchone()
        if prior:return prior["cycle_id"]
        if row["state"] not in {"planned","notified"}:
            raise ValueError("This reminder is no longer pending. Open Ennoic to reschedule it.")
        cycle=arm(device["user_id"],row["task_id"],snooze=at+900,_db=db)
        db.execute("INSERT INTO reminder_snoozes(delivery_id,cycle_id) VALUES(?,?)",(delivery_id,cycle))
        return cycle
