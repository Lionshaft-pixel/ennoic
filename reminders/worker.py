"""Bounded, restart-safe worker tick. No scheduler thread runs in Flask."""
import os
import database
from . import policy, service
from .transport import FcmTransport, InvalidDevice


def shadow(at=None):
    """Read-only aggregate decisions. Never leases/reserves or returns account IDs."""
    if not policy.enabled():
        return {"mode": "off", "evaluated": 0}
    at = service.now() if at is None else at
    counts = {}
    with database.connection() as db:
        current_mode = service.mode(db)
        if current_mode != "shadow":
            return {"mode": current_mode, "evaluated": 0}
        for job in db.execute("SELECT * FROM reminder_jobs WHERE state='pending' AND run_at<=? LIMIT 1000", (at,)).fetchall():
            reason, _ = service.eligibility(db, job["cycle_id"], at, calling=job["kind"] == "call", shadow=True)
            counts[reason] = counts.get(reason, 0) + 1
    return {"mode": "shadow", "evaluated": sum(counts.values()), "reasons": counts}


def claim(at, owner):
    with service.transaction() as db:
        # Lease only planning jobs. An external-send reservation is never replayed.
        row = db.execute("SELECT * FROM reminder_jobs WHERE run_at<=? AND (state='pending' OR (state='leased' AND lease_until<=?)) ORDER BY run_at,id LIMIT 1", (at, at)).fetchone()
        if not row:
            return None
        db.execute("UPDATE reminder_jobs SET state='leased',lease_owner=?,lease_until=?,fence=fence+1,attempts=attempts+1 WHERE id=?", (owner, at+30, row["id"]))
        return dict(db.execute("SELECT * FROM reminder_jobs WHERE id=?", (row["id"],)).fetchone())


def complete(db, job, reason, *, retry_at=None):
    db.execute("UPDATE reminder_jobs SET state=?,reason=?,run_at=?,lease_until=0 WHERE id=? AND lease_owner=? AND fence=? AND state='leased'", (
        "pending" if retry_at is not None else "done", reason, retry_at if retry_at is not None else job["run_at"], job["id"], job["lease_owner"], job["fence"]))


def reserve(job, at):
    with service.transaction() as db:
        current = db.execute("SELECT * FROM reminder_jobs WHERE id=?", (job["id"],)).fetchone()
        if not current or current["state"] != "leased" or current["fence"] != job["fence"] or current["lease_owner"] != job["lease_owner"] or current["lease_until"] <= at:
            return None, "lease_lost"
        reason, info = service.eligibility(db, job["cycle_id"], at, calling=job["kind"] == "call")
        if reason != "eligible":
            retry = at + 60 if reason in {"quiet_or_busy", "too_early"} else None
            complete(db, job, reason, retry_at=retry)
            return None, reason
        cycle = info[0]
        device = service.active_device(db, cycle["user_id"], calling=job["kind"] == "call")
        if not device:
            if policy.v2() and job["kind"]=="normal":
                from . import public
                recent=db.execute("SELECT COUNT(*) AS n FROM reminder_events WHERE user_id=? AND kind='assistant_reminder' AND created_at>?",(cycle["user_id"],at-86400)).fetchone()["n"]
                if recent<10:
                    public.event(db,cycle,"assistant_reminder","A task deadline needs your attention: "+info[2]["title"][:200],"in-app:"+cycle["id"])
                db.execute("UPDATE reminder_cycles SET state='consumed' WHERE id=?",(cycle["id"],))
                complete(db,job,"in_app_only")
                return None,"in_app_only"
            complete(db, job, "no_permitted_device")
            return None, "no_permitted_device"
        if job["kind"] == "call":
            limits = policy.limits()
            recent = db.execute("SELECT COUNT(*) AS n,MAX(issued) AS last FROM reminder_invitations WHERE user_id=? AND issued>?", (cycle["user_id"], at-86400)).fetchone()
            if policy.v2():
                episode=db.execute("SELECT calls_used,declined FROM reminder_episodes WHERE user_id=? AND task_ref=? AND episode_key=?",(cycle["user_id"],cycle["task_ref"],cycle["episode_key"])).fetchone()
                if not episode or episode["declined"] or episode["calls_used"]>=policy.episode_limit():
                    complete(db,job,"episode_stopped");return None,"episode_stopped"
            per_task = db.execute("SELECT calls_used FROM reminder_task_settings WHERE user_id=? AND task_id=?", (cycle["user_id"], cycle["task_ref"])).fetchone()["calls_used"]
            if recent["n"] >= limits["daily"] or (not policy.v2() and per_task >= limits["task"]) or recent["last"] is not None and at-recent["last"] < limits["cooldown"]:
                if policy.v2():
                    # Leave quota accounting intact. Plan the next permissible
                    # instant rather than lose a job to a temporary cooldown.
                    earliest=at+60
                    if recent["n"]>=limits["daily"]:
                        oldest=db.execute("SELECT MIN(issued) AS first FROM reminder_invitations WHERE user_id=? AND issued>?",(cycle["user_id"],at-86400)).fetchone()["first"]
                        earliest=max(earliest,oldest+86401)
                    elif recent["last"] is not None:
                        earliest=max(earliest,recent["last"]+limits["cooldown"])
                    complete(db,job,"quota_or_cooldown",retry_at=earliest)
                    return None,"quota_or_cooldown"
                complete(db, job, "quota_or_cooldown")
                return None, "quota_or_cooldown"
            duplicate = db.execute("SELECT id FROM reminder_invitations WHERE cycle_id=?"+(" AND attempt=?" if policy.v2() else ""), (cycle["id"],job["attempt"]) if policy.v2() else (cycle["id"],)).fetchone()
            if duplicate:
                complete(db, job, "already_reserved")
                return None, "already_reserved"
            invitation_id, expires = service.uid(), at+30
            if policy.v2():
                db.execute("INSERT INTO reminder_invitations(id,cycle_id,user_id,device_id,task_ref,issued,expires,attempt) VALUES(?,?,?,?,?,?,?,?)",(invitation_id,cycle["id"],cycle["user_id"],device["id"],cycle["task_ref"],at,expires,job["attempt"]))
            else:
                db.execute("INSERT INTO reminder_invitations(id,cycle_id,user_id,device_id,task_ref,issued,expires) VALUES(?,?,?,?,?,?,?)", (invitation_id, cycle["id"], cycle["user_id"], device["id"], cycle["task_ref"], at, expires))
            if policy.v2():
                db.execute("UPDATE reminder_invitations SET attempt=? WHERE id=?",(job["attempt"],invitation_id))
                db.execute("UPDATE reminder_episodes SET calls_used=calls_used+1 WHERE user_id=? AND task_ref=? AND episode_key=?",(cycle["user_id"],cycle["task_ref"],cycle["episode_key"]))
                from . import public
                public.event(db,cycle,"call_attempt","Ennoic attempted a reminder call.",invitation_id+":attempt")
            db.execute("UPDATE reminder_task_settings SET calls_used=calls_used+1 WHERE task_id=? AND user_id=?", (cycle["task_ref"], cycle["user_id"]))
            table, packet_type = "reminder_invitations", "invite"
        else:
            if policy.v2():
                recent_normal=db.execute("SELECT COUNT(*) AS n FROM reminder_deliveries WHERE user_id=? AND issued>?",(cycle["user_id"],at-86400)).fetchone()["n"]
                if recent_normal>=10:
                    complete(db,job,"notification_daily_cap",retry_at=at+3600);return None,"notification_daily_cap"
            duplicate = db.execute("SELECT id FROM reminder_deliveries WHERE cycle_id=? AND device_id=?"+(" AND stage=?" if policy.v2() else ""), (cycle["id"],device["id"],job["stage"]) if policy.v2() else (cycle["id"],device["id"])).fetchone()
            if duplicate:
                complete(db, job, "already_reserved")
                return None, "already_reserved"
            invitation_id, expires = service.uid(), at+300
            if policy.v2():
                db.execute("INSERT INTO reminder_deliveries(id,cycle_id,user_id,device_id,issued,expires,stage) VALUES(?,?,?,?,?,?,?)",(invitation_id,cycle["id"],cycle["user_id"],device["id"],at,expires,job["stage"]))
            else:
                db.execute("INSERT INTO reminder_deliveries(id,cycle_id,user_id,device_id,issued,expires) VALUES(?,?,?,?,?,?)", (invitation_id, cycle["id"], cycle["user_id"], device["id"], at, expires))
            table, packet_type = "reminder_deliveries", "reminder"
        complete(db, job, "reserved")
        return {"id": invitation_id, "table": table, "device": device, "cycle": cycle["id"],
                "payload": {"id": invitation_id, "cycle_id": cycle["id"], "type": packet_type,
                            "device_id": device["id"], "generation": device["generation"], "iat": at, "exp": expires}}, "reserved"


def tick(*, at=None, transport=None, batch=20):
    if not policy.enabled():
        return {"mode": "off", "processed": 0}
    fixed_clock = at is not None
    at = service.now() if at is None else at
    with database.connection() as db:
        mode = service.mode(db)
    if mode not in {"normal_only", "owner_pilot", "limited"}:
        return {"mode": mode, "processed": 0}
    if transport is None:
        if os.environ.get("ENNOIC_REMINDER_SEND_APPROVED") != "true":
            return {"mode": mode, "processed": 0, "reason": "delivery_not_approved"}
        transport = FcmTransport()
    if policy.v2():
        from . import public
        public.maintenance(at)
        public.reconcile(at)
    owner, results = service.uid(), []
    for _ in range(min(100, max(1, batch))):
        if not fixed_clock:
            at = service.now()
        job = claim(at, owner)
        if not job:
            break
        if policy.v2() and job["kind"]=="normal" and job["stage"]==0:
            from . import content
            content.prepare(job["cycle_id"])
            if not fixed_clock:
                at=service.now()
        dispatch, reason = reserve(job, at)
        results.append(reason)
        if dispatch is None:
            continue
        # Final eligibility read after reservation; external I/O never holds a lock.
        with service.transaction(dispatch["device"]["user_id"]) as db:
            reason, _ = service.eligibility(db, dispatch["cycle"], at, calling=dispatch["payload"]["type"] == "invite")
            selected = service.active_device(db, dispatch["device"]["user_id"], calling=dispatch["payload"]["type"] == "invite")
            valid = reason == "eligible" and selected and selected["id"] == dispatch["device"]["id"]
        state = "cancelled"
        if valid:
            try:
                transport.send(dispatch["device"], dispatch["payload"])
                state = "sent"
            except InvalidDevice:
                service.revoke_user(dispatch["device"]["user_id"])
                state = "cancelled"
            except Exception:
                state = "unknown"  # May already have reached FCM. No retry/new identity.
        with service.transaction() as db:
            db.execute(f"UPDATE {dispatch['table']} SET state=? WHERE id=? AND state='reserved'", (state, dispatch["id"]))
    # Cancel pushes are advisory; the online authorization lease is authoritative.
    with database.connection() as db:
        rows = [dict(r) for r in db.execute("SELECT i.*,d.fcm,d.generation FROM reminder_invitations i JOIN reminder_devices d ON d.id=i.device_id WHERE i.cancel_pending=1 LIMIT 100").fetchall()]
    for row in rows:
        with service.transaction() as db:
            changed = db.execute("UPDATE reminder_invitations SET cancel_pending=0 WHERE id=? AND cancel_pending=1", (row["id"],)).rowcount
        if changed:
            try:
                transport.send({"id": row["device_id"], "user_id": row["user_id"], "fcm": row["fcm"]}, {"id": row["id"], "device_id": row["device_id"], "generation": row["generation"], "type": "cancel", "iat": at, "exp": at+30})
            except Exception:
                pass  # No silent urgent retry loop. Device lease expires within 5 s.
    if policy.v2():
        public.flush_events()
    return {"mode": mode, "processed": len(results), "reasons": results}
