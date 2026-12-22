"""Official Harbor releases: detection, verification, installation and rollback."""

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from harbor import VERSION, points, probe
from harbor.engine import checksum, write

REPO = "Abhay-coding/Habour"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
POLICIES = ("manual", "scheduled", "automatic")
DAY = 86400
LIMIT = 200 * 1024**2
RESTART = 75  # The launcher installs a verified update after this exit code.
TAG = re.compile(r"v(\d{1,4})\.(\d{1,4})\.(\d{1,4})")
SHA = re.compile("[0-9a-f]{64}")
SYSTEM = Path("/var/lib/harbor-update")
JOBS = "Waiting for current jobs, including other computers"
DRAIN = 900  # New jobs wait this long at most, then get at least an hour to run.
REST = 3600


class Rejected(ValueError):
    """The release cannot be trusted or installed. The message is for the owner."""


def number(version):
    """Order versions. A preview comes before the release with the same number."""
    match = TAG.fullmatch("v" + version.removeprefix("v").split("-")[0])
    if not match:
        raise Rejected("Unrecognized version")
    return (*map(int, match.groups()), 0 if "-" in version else 1)


def trusted(url):
    link = urlsplit(url)
    host = link.hostname or ""
    return (
        link.scheme == "https"
        and link.username is None
        and link.port in (None, 443)
        and (
            host in ("github.com", "api.github.com")
            or host.endswith(".githubusercontent.com")
        )
    )


class OfficialHosts(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted(newurl):
            raise Rejected("The download was redirected to an unexpected site")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, output=None, limit=1024**2):
    """Read a small document, or stream a package to a file."""
    if not trusted(url):
        raise Rejected("Unexpected download address")
    # Send no details about this server beyond an ordinary web request.
    request = Request(url, headers={"User-Agent": "Harbor"})
    with build_opener(OfficialHosts).open(request, timeout=30) as response:
        if output is None:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise Rejected("Release information is too large")
            return data
        received = 0
        with output.open("wb") as stream:
            while chunk := response.read(1024**2):
                received += len(chunk)
                if received > limit:
                    raise Rejected("Release package is larger than expected")
                stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())


def package():
    return "Harbor.exe" if os.name == "nt" else "harbor-linux.tar.gz"


def latest(name=None):
    """Return the newest official release after cross-checking both checksums."""
    name = name or package()
    try:
        release = json.loads(fetch(API))
        tag = release["tag_name"]
        if not TAG.fullmatch(tag) or release["draft"] or release["prerelease"]:
            raise Rejected("The latest release is not a stable version")
        assets = {item["name"]: item for item in release["assets"]}
        base = f"https://github.com/{REPO}/releases/download/{tag}/"
        info = dict(version=tag, notes=f"https://github.com/{REPO}/releases/tag/{tag}")
        if name not in assets or name + ".sha256" not in assets:
            return dict(info, sha256=None)
        asset = assets[name]
        if any(
            assets[n]["browser_download_url"] != base + n for n in (name, name + ".sha256")
        ):
            raise Rejected("Release files are not hosted with the project")
        published = asset["digest"].removeprefix("sha256:")
        listed = fetch(base + name + ".sha256").decode("ascii").split()
        if (
            not SHA.fullmatch(published)
            or len(listed) != 2
            or listed[0].lower() != published
            or listed[1].lstrip("*") != name
        ):
            raise Rejected("The published checksums do not agree")
        if type(asset["size"]) is not int or not 0 < asset["size"] <= LIMIT:
            raise Rejected("Unexpected package size")
        return dict(info, sha256=published, size=asset["size"])
    except Rejected:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise Rejected("Release information could not be read") from error


def download(info, folder):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / package()
    if target.is_file() and checksum(target) == info["sha256"]:
        return target
    partial = folder / "download.part"
    url = f"https://github.com/{REPO}/releases/download/{info['version']}/{target.name}"
    try:
        fetch(url, partial, info["size"])
        if checksum(partial) != info["sha256"]:
            raise Rejected("The downloaded package failed its checksum")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def fresh_environment():
    # A packaged process must not hand its unpacked files to a different build.
    return dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")


def self_test(exe):
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        result = subprocess.run(
            [str(exe), "--self-test"], timeout=120, env=fresh_environment(), **flags
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise OSError("The new version did not finish its startup check") from error
    if result.returncode:
        raise Rejected("The new version failed its startup check")


def read(path):
    try:
        data = json.loads(path.read_text("utf8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def valid(request, now, age):
    return (
        isinstance(request.get("version"), str)
        and TAG.fullmatch(request["version"])
        and isinstance(request.get("sha256"), str)
        and SHA.fullmatch(request["sha256"])
        and type(request.get("at")) is int
        and 0 <= now - request["at"] <= age
    )


def conclude(path, request, outcome, detail, **extra):
    """Save the result. A failed build stays blocked until a newer one appears."""
    failed = read(path).get("failed", [])
    if outcome in ("Rolled back", "Failed", "Review required"):
        failed = [f for f in failed if f["sha256"] != request["sha256"]][-9:]
        failed.append(
            dict(version=request["version"], sha256=request["sha256"], reason=detail)
        )
    write(
        path,
        dict(
            version=request["version"],
            sha256=request["sha256"],
            at=int(time.time()),
            outcome=outcome,
            detail=detail,
            failed=failed,
            **extra,
        ),
    )


class Swap:
    """Replace a running Windows package. The launcher keeps the old build in memory."""

    def __init__(self, home, live, test=self_test):
        self.home, self.live, self.test = home, live, test
        self.request = home / "update-request.json"
        self.pending = home / "update-trial.json"
        self.result = home / "update-result.json"
        self.fresh = False

    @property
    def trial(self):
        data = read(self.pending)
        # Without the retained copy the swap never happened, so nothing is on trial.
        if data.get("previous") and self.live.with_name(data["previous"]).is_file():
            return data
        return None

    def begin(self):
        request = read(self.request)
        self.request.unlink(missing_ok=True)
        if not valid(request, time.time(), 600):
            return False
        candidate = self.home / "updates" / "Harbor.exe"
        staged = self.live.with_name("Harbor.update.exe")
        previous = self.live.with_name(f"Harbor.previous-{VERSION}.exe")
        try:
            shutil.copyfile(candidate, staged)
            if checksum(staged) != request["sha256"]:
                raise Rejected("The package changed after verification")
            for old in self.live.parent.glob("Harbor.previous-*.exe"):
                try:
                    old.unlink()
                except OSError:
                    pass  # An earlier build can still be running this launcher.
            if previous.exists():
                previous = previous.with_name(
                    f"Harbor.previous-{VERSION}-{int(time.time())}.exe"
                )
            write(
                self.pending,
                dict(
                    request,
                    previous=previous.name,
                    original=checksum(self.live),
                    old=VERSION,
                ),
            )
            self.live.rename(previous)
            try:
                staged.rename(self.live)
            except OSError:
                previous.rename(self.live)
                raise
        except (OSError, ValueError) as error:
            self.pending.unlink(missing_ok=True)
            staged.unlink(missing_ok=True)
            detail = (
                str(error)
                if isinstance(error, Rejected)
                else "Windows could not replace Harbor.exe"
            )
            conclude(self.result, request, "Failed", detail + ". Nothing was changed.")
            return False
        self.fresh = True
        return True

    def commit(self):
        trial = self.trial
        conclude(
            self.result,
            trial,
            "Installed",
            f"Replaced {trial['old']} and passed the startup check.",
            previous=trial["previous"],
            original=trial["original"],
        )
        self.pending.unlink(missing_ok=True)

    def rollback(self, reason, trial=None):
        """Restore the retained build. Refuse a copy that is not the original."""
        trial = trial or self.trial
        previous = self.live.with_name(trial["previous"])
        failed = self.live.with_name("Harbor.failed.exe")
        try:
            if checksum(previous) != trial["original"]:
                raise OSError
            failed.unlink(missing_ok=True)
            self.live.rename(failed)
            try:
                previous.rename(self.live)
            except OSError:
                failed.rename(self.live)
                raise
        except OSError:
            conclude(
                self.result,
                trial,
                "Review required",
                reason + f". Could not restore {previous.name} automatically.",
            )
            self.pending.unlink(missing_ok=True)
            return False
        try:
            failed.unlink()
        except OSError:
            pass
        conclude(
            self.result, trial, "Rolled back", reason + ". The previous version is back."
        )
        self.pending.unlink(missing_ok=True)
        self.fresh = True
        return True

    def undo_recent(self, reason):
        """A build that exhausts its restarts on the first day is not healthy."""
        done = read(self.result)
        if (
            done.get("outcome") != "Installed"
            or not done.get("previous")
            or not 0 <= time.time() - done["at"] < DAY
            or not self.live.with_name(done["previous"]).is_file()
        ):
            return False
        return self.rollback(reason, dict(done, old=VERSION))


def linux_ready():
    if not Path("/etc/systemd/system/harbor-update.path").is_file():
        return False
    try:
        return (
            subprocess.run(
                ["systemctl", "is-enabled", "--quiet", "harbor-update.path"], timeout=5
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


class Updater:
    def __init__(self, base, q, app):
        self.base, self.q, self.app = base, q, app
        self.lock = threading.RLock()
        self.file = base / "updates.json"
        self.state = dict(policy="manual", checked=0, retry=0)
        self.state.update(read(self.file))
        # Permission to interrupt private access lasts for one install only.
        self.state.pop("attended", None)
        self.attended = None
        self.rest = 0
        if self.state["policy"] not in POLICIES:
            self.state["policy"] = "manual"
        self.stage = ""
        self.worker = None
        self.linux = None

    def save(self):
        write(self.file, self.state)

    def result(self):
        own = read(self.base / "update-result.json")
        system = read(SYSTEM / "result.json") if os.name == "posix" else {}
        return max((own, system), key=lambda r: r.get("at", 0))

    def failures(self):
        files = [self.base / "update-result.json"]
        if os.name == "posix":
            files.append(SYSTEM / "result.json")
        return {f.get("sha256") for path in files for f in read(path).get("failed", [])}

    def blocked(self, info):
        """Explain why this release cannot be installed, or return an empty string."""
        if not info:
            return "No newer release"
        try:
            if number(info["version"]) <= number(VERSION):
                return "No newer release"
        except Rejected as error:
            return str(error)
        if not info.get("sha256"):
            return "This release has no package for this system"
        if info["sha256"] in self.failures():
            return "This version failed here before. Waiting for a newer release"
        return ""

    def support(self):
        if self.app.config.get("RESTART"):
            return ""
        if os.name == "posix":
            if self.linux is None or time.monotonic() - self.linux[0] > 300:
                self.linux = time.monotonic(), linux_ready()
            if self.linux[1]:
                return ""
            return "Turn on the Harbor update service on this computer first"
        return "This copy runs from source. Update it from the repository"

    def busy(self):
        return bool(self.worker and self.worker.is_alive())

    def view(self):
        with self.lock:
            info = self.state.get("info")
            reason = self.blocked(info)
            result = self.result()
            return dict(
                version=VERSION,
                policy=self.state["policy"],
                checked=self.state["checked"] or None,
                error=self.state.get("error", ""),
                available=None if reason == "No newer release" else info,
                blocked="" if reason == "No newer release" else reason,
                approved=bool(info and self.state.get("approved") == info.get("sha256")),
                support=self.support(),
                stage=self.stage,
                busy=self.busy(),
                waiting=self.state.get("waiting", ""),
                last={
                    k: result.get(k) for k in ("version", "at", "outcome", "detail")
                }
                if result
                else None,
            )

    def policy(self, value):
        if value not in POLICIES:
            raise Rejected("Choose manual, scheduled or automatic updates")
        with self.lock:
            self.state["policy"] = value
            self.state["retry"] = self.state["pauseUntil"] = 0
            self.attended = None
            if value == "manual":
                self.state.pop("approved", None)
                self.state.pop("waiting", None)
                self.q.draining = 0
                # Withdraw a request the installer has not picked up yet.
                (self.base / "update-request.json").unlink(missing_ok=True)
            self.save()

    def check(self, now):
        try:
            info, error = latest(), ""
        except Rejected as failure:
            info, error = None, str(failure)
        except OSError:
            info, error = None, "Could not reach GitHub. Harbor will try again later"
        with self.lock:
            self.state.update(error=error, retry=int(now + (3600 if error else DAY)))
            if info:
                before = self.state.get("info") or {}
                self.state.update(info=info, checked=int(now))
                if (
                    not self.blocked(info)
                    and before.get("sha256") != info["sha256"]
                    and self.state["policy"] != "manual"
                ):
                    self.q.explain(
                        "Updates",
                        f"Harbor {info['version']} is available",
                        "Both published checksums agree.",
                        "Info",
                        now=now,
                    )
            self.save()
        return not error

    def chosen(self, sha256):
        info = self.state.get("info")
        if not info or info.get("sha256") != sha256:
            raise Rejected("Check for updates again before approving")
        if reason := self.blocked(info) or self.support():
            raise Rejected(reason)

    def approve(self, sha256):
        with self.lock:
            self.chosen(sha256)
            self.state["approved"] = sha256
            self.state.pop("waiting", None)
            self.save()

    def install_now(self, sha256):
        """An attended install skips the idle wait but keeps every safety check."""
        with self.lock:
            self.chosen(sha256)
            if self.busy():
                raise Rejected("An update check is already running")
            if reason := self.reserve(time.time(), True):
                raise Rejected(reason)
            self.attended = sha256
            self.start(self.install, time.time())

    def permitted(self, info):
        """The owner's latest choice decides, also after a long download."""
        policy = self.state["policy"]
        return (
            self.attended == info["sha256"]
            or policy == "automatic"
            or policy == "scheduled"
            and self.state.get("approved") == info["sha256"]
        )

    def reserve(self, now, attended=False):
        """Claim the server for one install, or explain what comes first."""
        with self.q.lock:
            reason = self.obstacle(now, attended)
            if not reason:
                self.q.updating = math.inf
            return reason

    def obstacle(self, now, attended=False):
        """Return the safety reason that keeps an update waiting."""
        q = self.q
        with q.lock:
            if q.state.get("paused"):
                return "Automation is paused"
            if not q.metrics or not 0 <= now - q.metrics.get("at", 0) <= 60:
                return "Waiting for fresh host readings"
            if q.care.reason:
                return q.care.reason
            if q.metrics.get("battery"):
                return "Waiting for AC power"
            if q.playing > now:
                return "Waiting for playback to finish"
            if any(j["state"] in ("Running", "Remote", "Assigned") for j in q.jobs):
                return JOBS
            if q.drilling:
                return "Waiting for the recovery drill to finish"
        if self.app.config.get("PRIVATE_SESSION") and not attended:
            return "Waiting. A restart would end the private access session"
        return ""

    def step(self, now, ready):
        """Called by the monitor. Never blocks on the network."""
        self.absorb(now)
        if self.q.state.get("paused") or self.busy():
            return
        with self.lock:
            policy = self.state["policy"]
            due = policy != "manual" and now >= self.state["retry"]
            info = self.state.get("info")
            install = (
                info
                and info.get("sha256")
                and policy != "manual"
                and self.permitted(info)
                and not self.blocked(info)
                and not self.support()
                and now >= self.state.get("pauseUntil", 0)
            )
        if due:
            self.start(self.check, now)
        elif install:
            reason = self.obstacle(now)
            if not reason and not ready:
                reason = "Waiting for an idle window"
            self.drain(now, ready, reason)
            if reason:
                self.wait(reason)
                return
            with self.lock:
                # An owner's check or install may have started in the meantime.
                if self.busy():
                    return
                if reason := self.reserve(now):
                    self.wait(reason)
                else:
                    self.start(self.install, now)
        else:
            self.q.draining = 0
            self.wait("")

    def drain(self, now, ready, reason):
        """Hold new jobs only when finishing the current ones allows the update."""
        if reason != JOBS:
            self.q.draining = 0
        elif ready and now >= self.rest:
            self.q.draining = now + DRAIN
            self.rest = now + DRAIN + REST

    def wait(self, reason):
        with self.lock:
            if self.state.get("waiting", "") != reason:
                self.state["waiting"] = reason
                self.save()

    def start(self, target, *args):
        with self.lock:
            if self.busy():
                raise Rejected("An update check is already running")
            self.worker = threading.Thread(target=self.guarded, args=(target, *args))
            self.worker.daemon = True
            self.worker.start()

    def guarded(self, target, *args):
        try:
            target(*args)
        except Exception as error:  # A failed update must never stop the server.
            self.app.logger.warning("Update step failed: %s", type(error).__name__)
        finally:
            self.stage = ""

    def install(self, now):
        handed = False
        try:
            handed = self.prepare(now)
        finally:
            with self.lock:
                self.attended = None
            self.q.draining = 0
            # After the handover, leave room for the restart before other work.
            self.q.updating = time.time() + 1800 if handed else 0

    def prepare(self, now):
        """Return True once the verified package is handed to the installer."""
        info = self.state["info"]
        folder = self.base / "updates"
        try:
            free = shutil.disk_usage(self.base).free
            if free < info["size"] * 4 + 512 * 1024**2:
                raise OSError("Free some space before updating")
            self.stage = "Downloading"
            file = download(info, folder)
            if os.name == "nt":
                self.stage = "Checking the new version"
                self.test(file)
            self.stage = "Saving a recovery point"
            points.capture(self.base, "Before " + info["version"], now, force=True)
        except Rejected as error:
            # The same bytes would fail again, so remember them.
            conclude(
                self.base / "update-result.json",
                info,
                "Failed",
                f"{error}. Nothing was changed.",
            )
            return False
        except (OSError, ValueError) as error:
            text = (
                str(error)
                if type(error) is OSError and error.errno is None
                else "The update was interrupted. Harbor will try again later"
            )
            with self.lock:
                tries = self.state.get("tries", {}).get(info["sha256"], 0) + 1
                self.state.update(
                    error=text,
                    tries={info["sha256"]: tries},
                    pauseUntil=int(now + 3600 * 2 ** min(tries, 5)),
                )
                self.save()
            if tries >= 8:
                conclude(self.base / "update-result.json", info, "Failed", text)
            return False
        # Conditions and the owner's choice can change during a download. The lock
        # keeps a policy change from slipping between this check and the request.
        with self.lock:
            if self.permitted(info):
                reason = self.obstacle(time.time(), self.attended == info["sha256"])
            else:
                reason = "You changed the update policy"
            if reason:
                self.wait(reason if self.permitted(info) else "")
                self.q.explain(
                    "Updates",
                    f"Stopped installing Harbor {info['version']}",
                    reason + ". Nothing was changed.",
                    "Waiting",
                )
                return False
            self.state["pauseUntil"] = int(time.time() + 1800)
            self.save()
            self.stage = "Restarting"
            self.q.explain(
                "Updates",
                f"Installing Harbor {info['version']}",
                "Package verified and a recovery point saved.",
                "Info",
            )
            write(
                self.base / "update-request.json",
                dict(
                    version=info["version"], sha256=info["sha256"], at=int(time.time())
                ),
            )
            if restart := self.app.config.get("RESTART"):
                restart()
            return True

    test = staticmethod(self_test)

    def absorb(self, now):
        """Explain each finished attempt once, after the server is back."""
        result = self.result()
        with self.lock:
            if not result.get("at") or self.state.get("seen") == result["at"]:
                return
            self.state["seen"] = result["at"]
            for key in ("approved", "waiting"):
                self.state.pop(key, None)
            self.save()
        good = result["outcome"] == "Installed"
        if not self.busy():
            self.q.draining = self.q.updating = 0
        self.q.explain(
            "Updates",
            f"Harbor {result['version']} "
            + ("installed" if good else result["outcome"].lower()),
            result["detail"],
            "Done" if good else "Failed",
            now=now,
        )

    def problem(self):
        result = self.result()
        if result.get("outcome") == "Review required":
            return result["detail"]
        if (
            result.get("outcome") in ("Rolled back", "Failed")
            and time.time() - result.get("at", 0) < 3 * DAY
        ):
            return f"Harbor {result['version']} was not installed · {result['detail']}"
        return ""


class Service:
    """Check for ourselves which service runs after the installer reports a problem."""

    def __init__(
        self, port, unit=Path("/etc/systemd/system/harbor.service"), run=subprocess.run
    ):
        self.port, self.unit, self.run = port, unit, run
        self.before = self.definition()
        self.instance = self.answer()

    def definition(self):
        try:
            return self.unit.read_bytes()
        except OSError:
            return None

    def answer(self):
        try:
            return probe.sample(self.port)
        except (OSError, ValueError, HTTPException):
            return None

    def kept(self):
        """Return "unchanged" or "restored" once proven, otherwise an empty string."""
        if not self.before or self.definition() != self.before:
            return ""
        try:
            active = self.run(
                ["systemctl", "is-active", "--quiet", "harbor"], timeout=10
            ).returncode
            if active != 0:
                return ""
            probe.observe(self.port, 4, 2, retries=10)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return ""
        current = self.answer()
        if not current:
            return ""
        if self.instance == current:
            return "unchanged"
        # A server that lost its owner account has not been restored.
        if current[1] and not (self.instance and self.instance[1]):
            return ""
        return "restored"


def apply_linux(home, root=SYSTEM, run=subprocess.run, service=None):
    """Privileged half. Trust only the release site, never the requesting account."""
    now = time.time()
    descriptor = os.open(
        home / "update-request.json", os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    )
    with os.fdopen(descriptor, "r", encoding="utf8") as stream:
        request = json.loads(stream.read(4096))
    if not isinstance(request, dict) or not valid(request, now, 900):
        print("No current update request")
        return
    root.mkdir(mode=0o755, exist_ok=True)
    result = root / "result.json"

    def finish(outcome, detail):
        conclude(result, request, outcome, detail)
        result.chmod(0o644)
        print(outcome, "·", detail)

    if any(f["sha256"] == request["sha256"] for f in read(result).get("failed", [])):
        print("This build failed before")
        return
    if number(request["version"]) <= number(VERSION):
        print("Already up to date")
        return
    info = latest("harbor-linux.tar.gz")
    if any(info.get(k) != request[k] for k in ("version", "sha256")):
        print("The request does not match the current official release")
        return
    with tempfile.TemporaryDirectory(dir=root, prefix="stage-") as folder:
        stage = Path(folder)
        try:
            archive = download(info, stage)
            with tarfile.open(archive) as bundle:
                bundle.extractall(stage / "source", filter="data")
            source = stage / "source" / "harbor"
            if not (source / "deploy" / "install.sh").is_file():
                raise Rejected("The package has no installer")
        except (Rejected, tarfile.TarError) as error:
            finish("Failed", f"{error}. Nothing was changed.")
            return
        # The installer checks the new service and tries to restore the old one. Its
        # exit code is the same whether or not that worked, so look at the result.
        service = service or Service(int(os.getenv("PORT") or 8787))
        try:
            code = run(
                ["sh", "deploy/install.sh"], cwd=source, timeout=1800
            ).returncode
        except (OSError, subprocess.SubprocessError):
            code = None
    if code == 0:
        finish("Installed", f"Replaced {VERSION} and passed the startup check.")
        return
    state = service.kept()
    if state == "restored":
        finish(
            "Rolled back",
            "The new version was not healthy. The previous service is back and answering.",
        )
    elif state == "unchanged":
        finish(
            "Failed",
            "The installer stopped early. The previous service never stopped.",
        )
    else:
        finish(
            "Review required",
            "The update failed and Harbor could not confirm a working previous version. "
            "Run sudo journalctl -u harbor, then sudo sh deploy/install.sh rollback.",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "apply"])
    parser.add_argument(
        "--home", type=Path, default=Path(os.getenv("HARBOR_HOME", ".harbor"))
    )
    args = parser.parse_args()
    try:
        if args.action == "check":
            info = latest()
            newer = number(info["version"]) > number(VERSION)
            print(info["version"], "available" if newer else "· no newer release")
        elif sys.platform != "linux":
            parser.error("Windows updates are installed by the Harbor launcher")
        else:
            apply_linux(args.home)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
