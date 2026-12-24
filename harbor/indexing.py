"""Measure local indexing speed without changing files or host settings."""

NORMAL = 64
FAST = 96
GENTLE = 16
SAMPLES = 5
MAX_SECONDS = 0.100
GAIN = 1.15


class Pace:
    """One scan at a time. Never carry a speed decision to another library."""

    def __init__(self):
        self.job = None
        self.reset()

    def reset(self):
        self.phase = "Measuring"
        self.previous = None
        self.files = self.seconds = self.count = 0
        self.baseline = self.rate = 0

    def choose(self, q, job, now):
        if self.job != job["id"] or self.phase == "Inactive":
            self.job = job["id"]
            self.reset()
        if (
            not job.get("background") or job["priority"] >= 3
            or not q.state["care"] or not q.state.get("predictive", True)
            or q.state.get("learningPaused") or q.suspended()
            or q.care.limit or q.care.reason or q.reserve_until > now
            or q.metrics.get("battery") or q.metrics.get("busy")
            or not 0 <= now - q.metrics.get("at", -60) <= 20
            or q.metrics["cpu"] >= min(35, q.state["prefs"]["cpu"] / 2)
            or q.metrics["ram"] >= min(75, q.state["prefs"]["ram"] * 0.8)
        ):
            self.reset()
            self.phase = "Inactive"
            return GENTLE if q.care.limit else NORMAL
        return FAST if self.phase in ("Testing", "Faster") else NORMAL

    def record(self, files, finished, elapsed):
        """Measure completed files per wall second, including scheduler waits."""
        if self.phase in ("Inactive", "Standard"):
            return
        if elapsed >= MAX_SECONDS:
            self.rate = 0
            self.phase = "Standard"
            return
        previous, self.previous = self.previous, finished
        if previous is None:
            return
        gap = finished - previous
        if not 0 < gap <= 3 or files <= 0:
            self.reset()
            return
        self.files += files
        self.seconds += gap
        self.count += 1
        if self.count < SAMPLES:
            return
        rate = self.files / self.seconds
        self.files = self.seconds = self.count = 0
        if self.phase == "Measuring":
            self.baseline = rate
            self.phase = "Testing"
        else:
            self.rate = rate
            self.phase = "Faster" if rate >= self.baseline * GAIN else "Standard"

    def summary(self, q):
        if not self.baseline and self.phase != "Standard":
            return None
        if not any(
            job["id"] == self.job and job["state"] == "Running" and job.get("background")
            for job in q.jobs
        ):
            return None
        return dict(
            phase=self.phase, baseline=round(self.baseline), rate=round(self.rate),
            batch=FAST if self.phase in ("Testing", "Faster") else NORMAL,
        )
