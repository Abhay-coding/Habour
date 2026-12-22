"""Energy use and cost. Measured readings and estimates are never mixed."""

import time
from datetime import date, timedelta
from statistics import mean

from flask import abort

TYPICAL = (
    12,
    45,
)  # Idle and busy watts of an ordinary laptop, until the owner enters real ones.
PROFILES = {
    # Largest extra time accepted for a more efficient computer: share, seconds.
    "balanced": dict(label="Balanced", share=1.15, seconds=60, threads=None),
    "performance": dict(label="Performance", share=1, seconds=0, threads=None),
    "saver": dict(label="Energy Saver", share=1.5, seconds=300, threads=1),
}
DEFAULTS = dict(idle=None, busy=None, price=None, currency="", cheapStart=0, cheapEnd=0)


def profile(state):
    return PROFILES.get(state.get("profile"), PROFILES["balanced"])


def settings(state):
    return {**DEFAULTS, **state.get("power", {})}


def change(q, data):
    """Validate the owner's power figures and profile."""
    chosen = data.get("profile")
    if chosen not in PROFILES:
        abort(400, "Choose a power profile.")
    idle, busy, price = data.get("idle"), data.get("busy"), data.get("price")
    if (idle is None) != (busy is None):
        abort(400, "Enter both idle and busy power, or neither.")
    if idle is not None and (
        type(idle) not in (int, float)
        or type(busy) not in (int, float)
        or not 1 <= idle <= busy <= 5000
    ):
        abort(400, "Busy power must be at least idle power.")
    if price is not None and (
        type(price) not in (int, float) or not 0 < price <= 100000
    ):
        abort(400, "Enter a price for each kWh.")
    currency = data.get("currency", "")
    if not isinstance(currency, str) or len(currency) > 4:
        abort(400, "Use a short currency symbol.")
    hours = [data.get(k, 0) for k in ("cheapStart", "cheapEnd")]
    if any(type(h) is not int or not 0 <= h <= 23 for h in hours):
        abort(400, "Enter hours from 0 to 23.")
    with q.lock:
        q.state["profile"] = chosen
        q.state["power"] = dict(
            idle=idle,
            busy=busy,
            price=price,
            currency=currency.strip(),
            cheapStart=hours[0],
            cheapEnd=hours[1],
        )
        q.save("Energy settings updated")


def waits(state, now):
    """Report whether flexible work should wait for the cheaper hours."""
    p = settings(state)
    a, b = p["cheapStart"], p["cheapEnd"]
    if a == b or state.get("profile") == "performance":
        return False
    return (time.localtime(now).tm_hour - a) % 24 >= (b - a) % 24


def watts(p, load):
    idle, busy = (p["idle"], p["busy"]) if p["idle"] is not None else TYPICAL
    return idle + (busy - idle) * max(0, min(100, load)) / 100


def period(rows, p, now, days):
    """Add up observed time only. Hours without readings are not filled in."""
    oldest = (date.fromtimestamp(now) - timedelta(days=days - 1)).isoformat()
    today = date.fromtimestamp(now).isoformat()
    chosen = [r["stats"] for r in rows if oldest <= r["date"] <= today and r["stats"]]
    chosen = [
        s for s in chosen if s.get("load") is not None or s.get("cpu") is not None
    ]
    hours = sum(s["samples"] for s in chosen) / 12
    if hours < 1:
        return dict(days=days, hours=round(hours, 1), wh=None, cost=None, measured=None)
    wh = sum(
        s["samples"]
        / 12
        * watts(p, s["load"] if s.get("load") is not None else s["cpu"])
        for s in chosen
    )
    seen = [s for s in chosen if s.get("watts")]
    measured = None
    if seen:
        time_on = sum(s["wattSlots"] for s in seen) / 12
        used = sum(s["watts"] * s["wattSlots"] for s in seen) / 12
        measured = dict(
            wh=round(used), hours=round(time_on, 1), watts=round(used / time_on, 1)
        )
    return dict(
        days=days,
        hours=round(hours, 1),
        wh=round(wh),
        cost=round(wh / 1000 * p["price"], 2) if p["price"] else None,
        measured=measured,
    )


def by_app(items, p, cores):
    """Estimate only the processor energy an app adds, never a share of idle power."""
    if not cores:
        return []
    span = watts(p, 100) - watts(p, 0)
    result = []
    for item in items:
        if not item["learned"]:
            continue
        monthly = span * min(1, item["meanCpu"] / 100 / cores) * 24 * 30
        result.append(
            dict(
                name=item["name"],
                wh=round(monthly),
                cost=round(monthly / 1000 * p["price"], 2) if p["price"] else None,
            )
        )
    return sorted(result, key=lambda r: -r["wh"])


def overview(q, rows, items, now):
    p = settings(q.state)
    recent = [
        m for m in (r["stats"] for r in rows[-7:]) if m and m.get("load") is not None
    ]
    return dict(
        profile=q.state.get("profile", "balanced"),
        profiles=[dict(key=k, label=v["label"]) for k, v in PROFILES.items()],
        settings=p,
        configured=p["idle"] is not None,
        now=round(watts(p, q.metrics["cpu"]), 1)
        if q.metrics.get("cpu") is not None
        else None,
        measuredNow=q.metrics.get("watts"),
        average=round(mean(watts(p, m["load"]) for m in recent), 1) if recent else None,
        periods=[period(rows, p, now, d) for d in (1, 7, 30)],
        apps=by_app(items, p, q.metrics.get("cores"))[:12],
    )
