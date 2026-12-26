"""Where a phone can download the Harbor app, and passing a pairing on to it."""

import json
import secrets
import threading
import time

from harbor import VERSION, updates
from harbor.workers import digest

NAME = "Harbor.apk"
TICKET = 900


class Release:
    """Remember whether this version's release includes the Android app."""

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.url = None
        self.next = 0
        self.lock = threading.Lock()

    def link(self):
        """Answer at once. Look for the app in the background when due."""
        if self.enabled and self.lock.acquire(blocking=False):
            try:
                due = time.monotonic() >= self.next
                if due:
                    self.next = time.monotonic() + 600
            finally:
                self.lock.release()
            if due:
                threading.Thread(target=self.look, daemon=True).start()
        return self.url

    def look(self):
        tag = "v" + VERSION
        base = f"https://github.com/{updates.REPO}/releases/download/{tag}/"
        try:
            found = json.loads(
                updates.fetch(f"https://api.github.com/repos/{updates.REPO}/releases/tags/{tag}")
            )
            links = [a["browser_download_url"] for a in found["assets"] if a["name"] == NAME]
        except (OSError, ValueError, KeyError, TypeError):
            return  # Offline or unreadable. Keep the last answer and ask again later.
        self.url = base + NAME if links == [base + NAME] else None
        self.next = time.monotonic() + (86400 if self.url else 3600)


class Tickets:
    """One-time tickets that move a paired browser's place to an app."""

    def __init__(self):
        self.open = {}

    def issue(self, holder, origin, now):
        ticket = secrets.token_urlsafe(32)
        self.open = {
            k: v
            for k, v in self.open.items()
            if v["holder"] != holder and v["until"] > now
        }
        self.open[digest(ticket)] = dict(holder=holder, origin=origin, until=now + TICKET)
        return ticket

    def redeem(self, ticket, origin, now):
        """Return the paired browser this ticket stands for, once."""
        if not isinstance(ticket, str):
            return None
        entry = self.open.pop(digest(ticket), None)
        if not entry or entry["until"] <= now or entry["origin"] != origin:
            return None
        return entry["holder"]
