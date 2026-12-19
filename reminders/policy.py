"""Pure reminder policy; all execution times are UTC Unix seconds."""
import json
import os
from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CONSENT = "ennoic-reminder-calls-v1"
MODES = {"off", "shadow", "normal_only", "owner_pilot", "limited"}


def enabled():
    return os.environ.get("ENNOIC_REMINDERS_ENABLED") == "true"


def consent():
    return "ennoic-reminder-calls-v2" if v2() else CONSENT


def public_release():
    return os.environ.get("ENNOIC_REMINDER_PUBLIC_RELEASE") == "true"


def v2():
    return os.environ.get("ENNOIC_REMINDER_V2") == "true"


def allowed(user_id):
    if enabled() and v2() and public_release():
        return bool(user_id)
    return enabled() and user_id in {
        v.strip() for v in os.environ.get("ENNOIC_REMINDER_ACCOUNT_IDS", "").split(",") if v.strip()
    }


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}.")
    return value


def zone(value):
    if not isinstance(value, str) or len(value) > 80:
        raise ValueError("Choose a valid IANA time zone.")
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("Choose a valid IANA time zone.") from error


def intervals(value):
    if not isinstance(value, list) or len(value) > 28:
        raise ValueError("Provide at most 28 quiet/busy intervals.")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != {"days", "start", "end"}:
            raise ValueError("Each interval needs days, start and end minutes.")
        days = entry["days"]
        if not isinstance(days, list) or not days or len(days) > 7:
            raise ValueError("Choose weekdays 0 (Monday) through 6 (Sunday).")
        days = sorted({integer(d, 0, 6, "Weekday") for d in days})
        result.append({"days": days, "start": integer(entry["start"], 0, 1439, "Start"),
                       "end": integer(entry["end"], 0, 1439, "End")})
    return result


def blocked(preferences, now):
    if preferences["busy_until"] > now:
        return True
    local = datetime.fromtimestamp(now, timezone.utc).astimezone(zone(preferences["zone"]))
    minute, day = local.hour * 60 + local.minute, local.weekday()
    for item in json.loads(preferences["blocked_json"]):
        start, end, days = item["start"], item["end"], item["days"]
        if start == end and day in days:  # Explicit all-day block.
            return True
        if start < end and day in days and start <= minute < end:
            return True
        if start > end and ((day in days and minute >= start) or ((day - 1) % 7 in days and minute < end)):
            return True
    return False


def local_timestamp(day, minute, tz):
    """First fold for overlap; advance through a DST gap to next valid minute."""
    naive = datetime.combine(day, time()) + timedelta(minutes=minute)
    for _ in range(1441):
        candidate = naive.replace(tzinfo=tz, fold=0)
        if datetime.fromtimestamp(candidate.timestamp(), tz).replace(tzinfo=None) == naive:
            return int(candidate.timestamp())
        naive += timedelta(minutes=1)
    raise ValueError("No valid local scheduling time.")


def next_allowed(preferences, earliest):
    """Defer to an intended allowed period, never to the time a worker restarts."""
    candidate = max(earliest, preferences["busy_until"])
    for _ in range(7 * 1440 + 1):
        if not blocked(preferences, candidate):
            return candidate
        candidate = (candidate // 60 + 1) * 60
    raise ValueError("No allowed reminder time in the next week. Adjust quiet/busy hours.")


def schedule(due_date, minute, zone_name, snooze=0, due_time=None):
    day, tz = date.fromisoformat(due_date), zone(zone_name)
    if due_time:
        hour,minute_due=map(int,due_time.split(":"))
        due=local_timestamp(day,hour*60+minute_due,tz)
        return max(due-1800,snooze),due
    return (max(local_timestamp(day, minute, tz), snooze),
            local_timestamp(day + timedelta(days=1), 0, tz))


def limits():
    # Safety policy, not subscription entitlements. Invalid configuration fails closed.
    return {
        "daily": integer(int(os.environ.get("ENNOIC_REMINDER_CALLS_PER_DAY", "6")), 1, 100, "Daily cap"),
        "cooldown": integer(int(os.environ.get("ENNOIC_REMINDER_CALL_COOLDOWN", "1800")), 60, 86400, "Cooldown"),
        "task": integer(int(os.environ.get("ENNOIC_REMINDER_CALLS_PER_TASK", "1")), 1, 3, "Task cap"),
    }


def available_after(preferences, start, seconds):
    """Count only permitted wall-clock seconds, including DST/overnight changes.

    Bound the horizon to 31 days. Fully blocked schedules fail closed. Count in
    real seconds to avoid counting a repeated DST hour twice or inventing a gap.
    """
    integer(seconds, 0, 7*86400, "Available waiting seconds")
    cursor, remaining, horizon = start, seconds, start + 31*86400
    while cursor <= horizon:
        if remaining == 0:
            return next_allowed(preferences, cursor)
        if preferences["busy_until"] > cursor:
            cursor = preferences["busy_until"]
            continue
        step = min(remaining, 60 - cursor % 60)
        if not blocked(preferences, cursor):
            remaining -= step
        cursor += step
    raise ValueError("No available reminder interval within 31 days.")


def public_timing(intensity):
    return {"gentle": (2400, 1800), "balanced": (1800, 900),
            "persistent": (1200, 600)}[intensity]


def episode_limit():
    return integer(int(os.environ.get("ENNOIC_REMINDER_EPISODE_CALLS", "2")), 1, 2, "Episode call cap")
