"""Preserve memory prose while anchoring common relative dates at creation."""
import re
from datetime import timedelta
from calendar_context import today


def resolve_relative_dates(content):
    date = today()
    offsets = {"today": 0, "tomorrow": 1, "yesterday": -1}
    content = re.sub(r"\b(today|tomorrow|yesterday)\b", lambda m: (date + timedelta(days=offsets[m[0].lower()])).isoformat(), content, flags=re.I)
    content = re.sub(r"\bin (\d{1,4}) days?\b", lambda m: (date + timedelta(days=int(m[1]))).isoformat(), content, flags=re.I)
    weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    def weekday(match):
        delta = (weekdays.index(match[1].lower()) - date.weekday()) % 7
        return (date + timedelta(days=delta or 7)).isoformat()
    return re.sub(r"\bnext (Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", weekday, content, flags=re.I)
