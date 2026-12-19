"""Browser session/CSRF APIs and separate bearer-only native APIs."""
import json
import secrets
import os
import time
from flask import Blueprint, abort, jsonify, request, render_template, current_app
from flask_login import current_user, login_required, user_logged_out
import database
from . import policy, service, transport

bp = Blueprint("reminders", __name__, url_prefix="/api/reminders")


def visible():
    return current_user.is_authenticated and policy.allowed(current_user.id)


def data():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ValueError("Provide a JSON object.")
    return value


def device_token():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise PermissionError()
    return header[7:]


def device():
    return service.authenticate(device_token())


def capabilities(value):
    keys = {"notifications", "telecom", "calls", "full_screen"}
    if policy.v2() and isinstance(value,dict) and "protocol" in value:
        if type(value["protocol"]) is not int or value["protocol"]!=2:
            raise ValueError("Update the Ennoic app to connect reminders.")
        keys=keys|{"protocol"}
    if not isinstance(value, dict) or set(value) != keys or any(type(v) is not bool for k,v in value.items() if k!="protocol"):
        raise ValueError("Provide current notification and calling capabilities.")
    return json.dumps(value, separators=(",", ":"))


@bp.before_request
def guard():
    if not policy.enabled():
        abort(404)
    # Native endpoints are independently authenticated and never accept session cookies.
    if not request.path.startswith("/api/reminders/native/") and not visible():
        abort(404)


@bp.after_request
def private(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


@bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 409


@bp.errorhandler(LookupError)
def missing(error):
    return jsonify(error="Reminder or task unavailable."), 404


@bp.errorhandler(PermissionError)
def denied(error):
    return jsonify(error="Device authorization unavailable."), 401


@bp.get("/settings")
@login_required
def settings():
    with database.connection() as db:
        pref = service.preferences(db, current_user.id)
        pref["blocked"] = json.loads(pref.pop("blocked_json"))
        devices = [dict(r) for r in db.execute("SELECT id,revoked,capabilities,last_seen FROM reminder_devices WHERE user_id=? ORDER BY created_at DESC", (current_user.id,)).fetchall()]
        tasks = [dict(r) for r in db.execute("SELECT t.id,t.title,t.due_date,t.status,COALESCE(s.armed,0) AS armed FROM tasks t LEFT JOIN reminder_task_settings s ON s.task_id=t.id AND s.user_id=t.user_id WHERE t.user_id=? ORDER BY t.due_date,t.created_at", (current_user.id,)).fetchall()]
        cycles = [dict(r) for r in db.execute("SELECT id,task_ref,state,remind_at,posted_at,ack_at FROM reminder_cycles WHERE user_id=? ORDER BY remind_at DESC LIMIT 50", (current_user.id,)).fetchall()]
        if policy.v2():
            return jsonify(preferences=pref, devices=[{"id":d["id"],"connected":not bool(d["revoked"])} for d in devices],consent=policy.consent(),public_ui=True)
        return jsonify(preferences=pref, devices=devices, tasks=tasks, reminders=cycles,
                       mode=service.mode(db), consent=policy.consent(), limits=policy.limits(),
                       delivery_approved=os.environ.get("ENNOIC_REMINDER_SEND_APPROVED") == "true",
                       calls_server_enabled=os.environ.get("ENNOIC_REMINDER_CALLS_ENABLED") == "true")


@bp.post("/settings")
@login_required
def save_settings():
    service.save_preferences(current_user.id, data())
    return jsonify(saved=True, message="Reminder preferences saved." if policy.v2() else "Settings saved. Existing pending reminders were cancelled; rearm selected tasks.")


@bp.post("/calls/off")
@login_required
def calls_off():
    service.disable_calls(current_user.id)
    return jsonify(disabled=True)


@bp.post("/tasks/<task_id>")
@login_required
def configure_task(task_id):
    value = data()
    if set(value) - {"armed", "minute", "snooze_seconds"} or type(value.get("armed")) is not bool:
        raise ValueError("Choose whether to arm this task reminder.")
    if value["armed"]:
        snooze = service.now() + policy.integer(value["snooze_seconds"], 60, 7*86400, "Snooze seconds") if "snooze_seconds" in value else 0
        cycle = service.arm(current_user.id, task_id, minute=value.get("minute"), snooze=snooze)
        return jsonify(cycle_id=cycle)
    with service.transaction(current_user.id) as db:
        row = db.execute("SELECT id FROM tasks WHERE id=? AND user_id=?", (task_id, current_user.id)).fetchone()
        if not row:
            raise LookupError()
        for row in db.execute("SELECT id FROM reminder_cycles WHERE task_ref=? AND user_id=?", (task_id, current_user.id)).fetchall():
            service.cancel(db, current_user.id, row["id"], "task_disarmed")
        db.execute("UPDATE reminder_task_settings SET armed=0 WHERE task_id=? AND user_id=?", (task_id, current_user.id))
        if policy.v2():
            db.execute("UPDATE reminder_task_settings SET opt_out=1 WHERE task_id=? AND user_id=?",(task_id,current_user.id))
    return jsonify(disabled=True)


@bp.post("/cycles/<cycle_id>/ack")
@login_required
def ack(cycle_id):
    with service.transaction(current_user.id) as db:
        service.acknowledge(db, current_user.id, cycle_id, service.now())
    return jsonify(acknowledged=True)


@bp.post("/cycles/<cycle_id>/snooze")
@login_required
def snooze(cycle_id):
    seconds = policy.integer(data().get("seconds"), 60, 7*86400, "Snooze seconds")
    with database.connection() as db:
        cycle = db.execute("SELECT task_id FROM reminder_cycles WHERE id=? AND user_id=?", (cycle_id, current_user.id)).fetchone()
    if not cycle or not cycle["task_id"]:
        raise LookupError()
    return jsonify(cycle_id=service.arm(current_user.id, cycle["task_id"], snooze=service.now()+seconds))


@bp.post("/devices/<device_id>/revoke")
@login_required
def revoke(device_id):
    with database.connection() as db:
        if not db.execute("SELECT id FROM reminder_devices WHERE id=? AND user_id=?", (device_id, current_user.id)).fetchone():
            raise LookupError()
    service.revoke_user(current_user.id)
    return jsonify(disabled=True)


@bp.post("/history/prune")
@login_required
def prune_history():
    return jsonify(removed=service.prune_history(current_user.id))


@bp.route("/pair", methods=["GET", "POST"])
@login_required
def approve_pair():
    if not visible():
        abort(404)
    message, success = "", False
    if request.method == "POST":
        code = request.form.get("code", "").strip().upper()
        if request.form.get("approve") != "yes":
            raise ValueError("Explicit device approval is required.")
        with service.transaction(current_user.id) as db:
            user = service.account(db, current_user.id)
            row = db.execute("SELECT * FROM reminder_pairs WHERE code_hash=? AND expires>?", (service.digest(code), service.now())).fetchone()
            if not user or not row or row["user_id"] not in {None, current_user.id}:
                message = "Code expired or unavailable. Generate one fresh code on this device."
            else:
                db.execute("UPDATE reminder_pairs SET user_id=?,auth_version=?,approved=1 WHERE id=?", (current_user.id, user["auth_version"], row["id"]))
                message, success = "Approval saved. Return to Ennoic Reminders on Android and tap Finish pairing.", True
    return render_template("reminder_pair.html", message=message, success=success)


@bp.post("/native/pair/start")
def pair_start():
    value = data()
    token = value.get("fcm_token")
    if not isinstance(token, str) or not 20 <= len(token) <= 4096:
        raise ValueError("Invalid device token.")
    # Validate configuration before accepting any installation identifiers.
    transport.origin()
    encrypted, secret, pair_id = transport.encrypt(token), service.uid(), service.uid()
    # Wire contract with the installed Android pairing/clipboard validator:
    # ten unambiguous base-32 characters (50 bits), not eight hex characters.
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(10))
    with service.transaction() as db:
        at = service.now()
        expires = at + 300
        db.execute("DELETE FROM reminder_pairs WHERE expires<=?", (at,))
        if db.execute("SELECT COUNT(*) AS n FROM reminder_pairs").fetchone()["n"] >= 100:
            abort(429)
        db.execute("INSERT INTO reminder_pairs(id,code_hash,secret_hash,fcm,expires) VALUES(?,?,?,?,?)", (pair_id, service.digest(code), service.digest(secret), encrypted, expires))
    return jsonify(pair_id=pair_id, code=code, claim_secret=secret, expires=expires)


@bp.post("/native/pair/claim")
def pair_claim():
    value, at = data(), service.now()
    if value.get("native_consent") is not True:
        raise ValueError("Confirm installation notification/call consent.")
    caps = capabilities(value.get("capabilities"))
    pair_id, secret = value.get("pair_id"), value.get("claim_secret")
    if not isinstance(pair_id, str) or not isinstance(secret, str):
        raise PermissionError()
    # All pairing mutations share the runtime lock, including replacement/revoke.
    with service.transaction() as db:
        pair = db.execute("SELECT * FROM reminder_pairs WHERE id=? AND secret_hash=? AND expires>?", (pair_id, service.digest(secret), at)).fetchone()
        if not pair:
            raise LookupError()
        if not pair["approved"]:
            return jsonify(state="awaiting_approval"), 202
        user = service.account(db, pair["user_id"])
        if not user or user["auth_version"] != pair["auth_version"]:
            raise PermissionError()
        key = transport.public_key()
        service.cancel(db, user["id"], reason="device_replaced")
        db.execute("UPDATE reminder_devices SET revoked=1 WHERE user_id=?", (user["id"],))
        device_id, token, generation = service.uid(), service.uid(), service.uid()
        db.execute("INSERT INTO reminder_devices(id,user_id,token_hash,fcm,auth_version,generation,capabilities,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?)", (device_id, user["id"], service.digest(token), pair["fcm"], user["auth_version"], generation, caps, at, at))
        db.execute("DELETE FROM reminder_pairs WHERE user_id=?", (user["id"],))
        return jsonify(device_id=device_id, device_token=token, generation=generation, public_key=key,
                       origin=transport.origin(), consent=True, zone=service.preferences(db, user["id"])["zone"])


@bp.post("/native/device/sync")
def sync_device():
    bound, value = device(), data()
    caps = capabilities(value.get("capabilities"))
    with service.transaction(bound["user_id"]) as db:
        service.recheck_device(db, bound)
        if "fcm_token" in value:
            token = value["fcm_token"]
            if not isinstance(token, str) or not 20 <= len(token) <= 4096:
                raise ValueError("Invalid device token.")
            db.execute("UPDATE reminder_devices SET fcm=? WHERE id=?", (transport.encrypt(token), bound["id"]))
            if policy.v2():
                db.execute("UPDATE reminder_devices SET fcm_hash=? WHERE id=?",(service.digest(token),bound["id"]))
        db.execute("UPDATE reminder_devices SET capabilities=?,last_seen=? WHERE id=?", (caps, service.now(), bound["id"]))
        if policy.v2() and "zone" in value:
            policy.zone(value["zone"])
            if service.preferences(db,bound["user_id"])["zone"]!=value["zone"]:
                service.save_preferences(bound["user_id"],{"zone":value["zone"]},_db=db)
        pref = service.preferences(db, bound["user_id"])
        return jsonify(state="paired", zone=pref["zone"], calls_enabled=bool(pref["calls_enabled"]))


@bp.post("/native/device/revoke")
def revoke_native():
    bound = device()
    service.revoke_user(bound["user_id"])
    return jsonify(disabled=True)


@bp.post("/native/deliveries/<delivery_id>/<action>")
def delivery_action(delivery_id, action):
    bound, at = device(), service.now()
    if action == "posted":
        return jsonify(cycle_id=service.posted(bound, delivery_id, at), state="posted")
    if action == "snooze" and policy.v2():
        return jsonify(cycle_id=service.snooze_delivery(bound,delivery_id,at))
    with service.transaction(bound["user_id"]) as db:
        service.recheck_device(db, bound)
        row = db.execute("SELECT * FROM reminder_deliveries WHERE id=? AND device_id=? AND user_id=?", (delivery_id, bound["id"], bound["user_id"])).fetchone()
        if not row:
            raise LookupError()
        if action == "ack":
            service.acknowledge(db, bound["user_id"], row["cycle_id"], at)
            return jsonify(acknowledged=True)
        if action == "validate":
            if policy.v2():
                expected=data().get("device_zone");policy.zone(expected)
                if service.preferences(db,bound["user_id"])["zone"]!=expected:
                    raise ValueError("Device time zone changed. Refresh reminders first.")
            if row["expires"] <= at:
                raise LookupError()
            reason, _ = service.eligibility(db, row["cycle_id"], at)
            if reason != "eligible":
                raise ValueError("Reminder no longer eligible.")
            return jsonify(state="valid",warning=bool(policy.v2() and row["stage"]==1))
        raise ValueError("Unknown delivery action.")


@bp.post("/native/invitations/<invitation_id>/<action>")
def call_action(invitation_id, action):
    started, outcome = time.perf_counter(), "error"
    try:
        expected=None
        if policy.v2() and action in {"prepare","renew","answer"}:
            expected=data().get("device_zone");policy.zone(expected)
        result = service.native_invitation_action(device_token(), invitation_id, action,expected_zone=expected)
        outcome = "ok"
        return jsonify(result)
    finally:
        # Controlled action name/timing only: no tokens, IDs, payloads or errors.
        safe_action = action if action in {"prepare", "renew", "answer", "decline", "missed", "ended"} else "invalid"
        duration = round((time.perf_counter()-started)*1000)
        log = current_app.logger.warning if duration >= 1000 or outcome != "ok" else current_app.logger.info
        log("reminder_call_action action=%s outcome=%s duration_ms=%d", safe_action, outcome, duration)


def register(app, csrf, limiter):
    from .public_routes import install
    native_public,browser_public=install(bp)
    app.register_blueprint(bp)
    # Browser entry outside /api/ gets the existing login redirect behavior.
    app.add_url_rule("/reminders/pair", "reminder_pair_page", approve_pair, methods=["GET", "POST"])
    for view in (pair_start, pair_claim, sync_device, revoke_native, delivery_action, call_action, *native_public):
        csrf.exempt(view)
        app.view_functions["reminders."+view.__name__] = limiter.limit("5 per minute" if view is pair_start or view.__name__=="enroll_start" else "120 per minute")(view)
    for view in (save_settings, configure_task, ack, snooze, revoke, approve_pair, prune_history, calls_off, *browser_public):
        app.view_functions["reminders."+view.__name__] = limiter.limit("30 per minute")(view)
    # The browser-friendly alias must use the same authenticated, rate-limited
    # approval handler as the API-prefixed page.
    app.view_functions["reminder_pair_page"] = app.view_functions["reminders.approve_pair"]

    def on_logout(sender, user):
        if user.is_authenticated:
            service.revoke_user(user.get_id())
    user_logged_out.connect(on_logout, app, weak=False)
