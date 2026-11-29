"""Date-only deadlines use the viewer's IANA timezone when one is supplied."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import has_request_context, request


def today():
    zone = timezone.utc
    if has_request_context():
        name = request.headers.get("X-Ennoic-Timezone", "")
        if len(name) <= 80:
            try:
                zone = ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                pass
    return datetime.now(zone).date()
