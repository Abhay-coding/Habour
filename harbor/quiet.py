"""Bounded local counters and optional per-phone morning summaries."""

import time
from datetime import date, timedelta


def day(now):
    return date.fromtimestamp(now).isoformat()


def bump(state, now, **counts):
    days = state.setdefault("careDays", {})
    cutoff = (date.fromtimestamp(now) - timedelta(days=6)).isoformat()
    for key in list(days):
        if key < cutoff or key > day(now):
            del days[key]
    row = days.setdefault(day(now), {})
    for key, amount in counts.items():
        row[key] = row.get(key, 0) + amount
    return row


def summary(queue, incidents, now):
    with queue.lock:
        days = queue.state.get("careDays", {})
        today = date.fromtimestamp(now)
        rows = []
        for offset in range(7):
            key = (today - timedelta(days=offset)).isoformat()
            if key in days:
                rows.append(dict(days[key], date=key))
        return dict(
            days=rows,
            at=int(now),
            waiting=sum(j["state"] == "Waiting" for j in queue.jobs),
            risks=len(incidents),
        )


def due(phone, now):
    return (
        phone.get("digest")
        and time.localtime(now).tm_hour >= 8
        and phone.get("digestDay", "") < day(now)
        and now >= phone.get("digestRetry", 0)
    )


def week(now):
    year, number, _ = date.fromtimestamp(now).isocalendar()
    return f"{year}-{number:02}"


def weekly_due(phone, now):
    return (
        phone.get("weekly")
        and time.localtime(now).tm_hour >= 8
        and phone.get("weeklyWeek", "") < week(now)
        and now >= phone.get("digestRetry", 0)
    )


def muted(phone, now):
    return phone.get("quiet") and time.localtime(now).tm_hour not in range(7, 22)
