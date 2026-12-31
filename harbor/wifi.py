"""Let paired phones reach Harbor over a home network the owner approved.

A second listener offers only pairing and phone actions. It is encrypted with a
key of its own, and phones trust that key because it is part of the code they scan.
"""

import base64
import collections
import ctypes
import datetime
import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import quote

import psutil

PORT = 8788
PAGE = "https://abhay-coding.github.io/Habour/"
CODE = 900
# Set by Harbor's own listeners. Callers can only add names that begin with HTTP_.
ROUTE = "harbor.route"
PHONE = re.compile(
    r"/api/v1/(status|manage|metrics|camera|transfers|clipboard|links|sync|receive|inbox/[a-f0-9]+"
    r"|photos|photo/[^/]+|albums|family|family/send|family/photo/[^/]+|library|library/file|send|ask|note|laptop)"
)
ASK, REPLY = b"harbor? ", b"harbor! "

LOOK = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$up=@{}
Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | ForEach-Object { $up[[int]$_.ifIndex]=1 }
$found=foreach($r in Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' | Sort-Object {$_.RouteMetric+$_.InterfaceMetric}) {
  if(!$up[[int]$r.ifIndex]) { continue }
  $p=Get-NetConnectionProfile -InterfaceIndex $r.ifIndex -ErrorAction SilentlyContinue
  $a=Get-NetIPAddress -InterfaceIndex $r.ifIndex -AddressFamily IPv4 | Where-Object AddressState -eq 'Preferred' | Select-Object -First 1
  if($p -and $a) { @{id=$p.InstanceID;name=$p.Name;alias=$p.InterfaceAlias;address=$a.IPAddress;gateway=$r.NextHop} }
}
$admin=[bool](& "$env:SystemRoot\System32\whoami.exe" /groups /fo csv /nh | Select-String 'S-1-5-32-544' -SimpleMatch)
ConvertTo-Json @{networks=@($found);admin=$admin} -Compress -Depth 4
"""
# 0 is a block, 1 is an allow. Only rules for this exact program count.
FIREWALL = """
$ErrorActionPreference='Stop'
$rules=(New-Object -ComObject HNetCfg.FwPolicy2).Rules | Where-Object { $_.Enabled -and $_.Direction -eq 1 -and $_.ApplicationName -eq $env:HARBOR_PROGRAM }
ConvertTo-Json @($rules | ForEach-Object { [int]$_.Action }) -Compress
"""


def available():
    """The two extra libraries are optional, so older installs keep working."""
    return all(importlib.util.find_spec(name) for name in ("cheroot", "cryptography"))


def powershell(script, **env):
    # Windows PowerShell must build its own module path when Harbor runs from PowerShell 7.
    child_env = {key: value for key, value in dict(os.environ, **env).items()
                 if key.upper() != "PSMODULEPATH"}
    result = subprocess.run(
        [
            Path(os.environ["SystemRoot"], "System32/WindowsPowerShell/v1.0/powershell.exe"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        capture_output=True,
        check=True,
        timeout=40,
        stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env=child_env,
    )
    return json.loads(result.stdout.decode("utf8", "replace") or "null")


def look():
    """Name the network this computer uses, as Windows recognizes it."""
    found = powershell(LOOK)
    for network in found["networks"]:
        address = ipaddress.ip_address(network["address"])
        if address.is_private and not address.is_link_local:
            return dict(network, admin=found["admin"])
    return None


def router(address, gateway):
    """Read the router's hardware address, which differs between networks."""
    if sys.platform != "win32":
        return None
    try:
        target, source = (
            int.from_bytes(socket.inet_aton(x), sys.byteorder) for x in (gateway, address)
        )
        found, size = ctypes.create_string_buffer(8), ctypes.c_ulong(8)
        if ctypes.windll.iphlpapi.SendARP(target, source, found, ctypes.byref(size)):
            return None
        return found.raw[: size.value].hex()
    except (OSError, ValueError):
        return None


def mark(network):
    """A cheap reading that changes when the computer moves to another network."""
    states = psutil.net_if_stats()
    addresses = {
        name: sorted(x.address for x in items if x.family == socket.AF_INET)
        for name, items in psutil.net_if_addrs().items()
        if name in states and states[name].isup
    }
    if network is None:
        return addresses, None
    mine = addresses.get(network["alias"])
    return mine, router(network["address"], network["gateway"]) if mine else None


def put(path, data):
    """Write a private file completely or not at all."""
    tmp = path.with_suffix(".new")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def identity(folder):
    """Make the server's key once. Return its files and fingerprint."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key_file, cert_file = Path(folder) / "wifi.key", Path(folder) / "wifi.crt"
    try:
        key = serialization.load_pem_private_key(key_file.read_bytes(), None)
    except FileNotFoundError:
        key = ec.generate_private_key(ec.SECP256R1())
        put(
            key_file,
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
    public = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    # The certificate only carries the key, so a lost one can be made again.
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Harbor")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc))
        .not_valid_after(now + datetime.timedelta(days=36500))
        .sign(key, hashes.SHA256())
    )
    put(cert_file, cert.public_bytes(serialization.Encoding.PEM))
    pin = base64.urlsafe_b64encode(hashlib.sha256(public).digest()).rstrip(b"=").decode()
    return key_file, cert_file, pin


def tag(pin):
    """What a phone asks for when it looks for this server on the network."""
    return hashlib.sha256(b"harbor find " + pin.encode()).hexdigest()[:32].encode()


def marked(app, route):
    """Tell Harbor which listener a request came through."""

    def inner(environ, start):
        environ[ROUTE] = route
        # Phones use keys. Browser sessions have no place on these listeners.
        environ.pop("HTTP_COOKIE", None)
        return app(environ, start)

    return inner


class Attempts:
    """Count wrong codes or keys per caller, with a fixed amount of memory."""

    def __init__(self, limit=10, window=60, callers=256):
        self.limit, self.window, self.callers = limit, window, callers
        self.seen = collections.OrderedDict()

    def full(self, caller, now):
        times = self.seen.get(caller)
        if not times:
            return False
        while times and now - times[0] >= self.window:
            times.popleft()
        return len(times) >= self.limit

    def add(self, caller, now):
        times = self.seen.setdefault(caller, collections.deque(maxlen=self.limit))
        times.append(now)
        self.seen.move_to_end(caller)
        while len(self.seen) > self.callers:
            self.seen.popitem(last=False)


class Listener:
    """The encrypted listener, and the answer to phones that lost the address."""

    def __init__(self, app, address, port, folder):
        from cheroot import wsgi
        from cheroot.errors import FatalSSLAlert
        from cheroot.ssl.builtin import BuiltinSSLAdapter

        class Adapter(BuiltinSSLAdapter):
            callers = {}

            def wrap(self, sock):
                caller = sock.getpeername()[0]
                self.callers = {
                    k: alive
                    for k, v in self.callers.items()
                    if (alive := [s for s in v if s.fileno() != -1])
                }
                mine = self.callers.setdefault(caller, [])
                if len(mine) >= 12:
                    sock.close()
                    raise FatalSSLAlert("Too many connections")
                # Finish the handshake in a worker. Doing it here would let one
                # silent caller hold up every phone.
                wrapped = self.context.wrap_socket(
                    sock, server_side=True, do_handshake_on_connect=False
                )
                mine.append(wrapped)
                return wrapped, {"wsgi.url_scheme": "https", "HTTPS": "on"}

        key, cert, self.pin = identity(folder)
        self.address = address
        self.server = wsgi.Server(
            (address, port),
            marked(app, "wifi"),
            numthreads=16,
            timeout=15,
            request_queue_size=32,
            shutdown_timeout=3,
        )
        self.server.max_request_header_size = 32768
        self.server.max_request_body_size = 13 * 1024**2
        # The packaged program has no console to print to.
        self.server.error_log = lambda *args, **kwargs: None
        self.server.ssl_adapter = Adapter(str(cert), str(key))
        self.server.ssl_adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.server.prepare()
        self.port = self.server.bind_addr[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()
        self.finder = None
        try:
            self.finder = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.finder.settimeout(1)
            self.finder.bind((address, self.port))
            threading.Thread(target=self.answer, daemon=True).start()
        except OSError:
            # Only finding a changed address depends on this.
            if self.finder:
                self.finder.close()

    def serve(self):
        try:
            self.server.serve()
        except Exception:  # The monitor notices the ended thread and starts again.
            pass

    def answer(self):
        wanted = ASK + tag(self.pin)
        while not self.stop.is_set():
            try:
                data, caller = self.finder.recvfrom(256)
                if data == wanted:
                    self.finder.sendto(REPLY + str(self.port).encode(), caller)
            except TimeoutError:
                continue
            except OSError:
                # Windows reports an unreachable earlier caller here.
                if self.stop.wait(0.2):
                    return

    def alive(self):
        return self.thread.is_alive()

    def close(self):
        self.stop.set()
        if self.finder:
            self.finder.close()
        self.server.stop()


class Wifi:
    """Follow the network, and listen only where the owner said yes."""

    look, mark = staticmethod(look), staticmethod(mark)
    port = PORT

    def __init__(self, app, base, state, guard, save):
        self.app, self.base, self.state = app, base, state
        self.guard, self.save = guard, save
        self.offered = False
        self.network = None
        self.listener = None
        self.problem = ""
        self.blocked = None
        self.checked = False
        self.wake, self.stopped = threading.Event(), threading.Event()
        self.lock = threading.RLock()

    # Settings

    def settings(self):
        saved = self.state.get("wifi")
        saved = saved if isinstance(saved, dict) else {}
        networks = saved.get("networks")
        return dict(
            on=saved.get("on") is True,
            networks=[
                n
                for n in (networks if isinstance(networks, list) else [])
                if isinstance(n, dict) and isinstance(n.get("id"), str)
            ],
        )

    def approved(self, network):
        return any(n["id"] == network["id"] for n in self.settings()["networks"])

    def allow(self, network_id):
        """Approve the network the owner was just shown, and no other."""
        with self.lock:
            network = self.network
        if not network or network["id"] != network_id:
            return False
        with self.guard:
            saved = self.settings()
            others = [n for n in saved["networks"] if n["id"] != network_id][-9:]
            name = str(network["name"])[:64]
            self.state["wifi"] = dict(
                on=True, networks=[*others, dict(id=network_id, name=name)]
            )
            self.save("Wi-Fi access allowed · " + name)
        self.wake.set()
        return True

    def switch(self, on):
        with self.guard:
            self.state["wifi"] = dict(self.settings(), on=on)
            self.save("Wi-Fi access turned " + ("on" if on else "off"))
        if not on:
            self.drop()
        self.wake.set()

    # Following the network

    def start(self):
        if available():
            self.offered = True
            threading.Thread(target=self.run, daemon=True).start()

    def close(self):
        self.stopped.set()
        self.wake.set()
        self.drop()

    def drop(self):
        with self.lock:
            listener, self.listener = self.listener, None
        if listener:
            listener.close()

    def run(self):
        seen = None
        while not self.stopped.is_set():
            self.wake.clear()
            try:
                seen = self.follow(seen)
            except Exception:
                self.app.logger.exception("Wi-Fi access check failed")
                self.drop()
                self.problem, seen = "Harbor could not check this network.", None
            self.wake.wait(5 if self.checked else 30)
        self.drop()

    def follow(self, seen):
        """Check once. Return the reading to compare with next time."""
        now = self.mark(self.network)
        moved = (
            seen is None
            or now[0] != seen[0]
            or (None not in (now[1], seen[1]) and now[1] != seen[1])
        )
        if moved:
            # Stop first. This may be somewhere the owner never approved.
            self.checked = False
            with self.lock:
                self.network = None
            self.drop()
            network = self.look()
            with self.lock:
                self.network = network
            self.checked = True
            now = self.mark(network)
        elif now[1] is None:
            now = (now[0], seen[1])
        self.decide()
        return now

    def decide(self):
        network = self.network
        wanted = bool(network and self.settings()["on"] and self.approved(network))
        listener = self.listener
        if listener and wanted and listener.alive():
            return
        self.drop()
        self.problem = ""
        if not wanted or self.stopped.is_set():
            return
        try:
            listener = Listener(self.app, network["address"], self.port, self.base)
        except OSError:
            self.problem = f"Another program may be using port {self.port}."
            return
        except ValueError:
            self.problem = "Harbor’s Wi-Fi key is damaged. Restore wifi.key in the data folder."
            return
        with self.lock:
            self.listener = listener
        # The owner may have switched it off meanwhile.
        if self.stopped.is_set() or not self.settings()["on"]:
            self.drop()

    # For the dashboard

    def firewall(self):
        """Learn in the background whether Windows blocks this program."""

        def check():
            try:
                rules = powershell(FIREWALL, HARBOR_PROGRAM=sys.executable) or []
                rules = rules if isinstance(rules, list) else [rules]
                self.blocked = 0 in rules
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                self.blocked = None

        if sys.platform == "win32":
            threading.Thread(target=check, daemon=True).start()

    def status(self):
        with self.lock:
            network, live = self.network, self.listener is not None
        saved = self.settings()
        return dict(
            offered=self.offered,
            checking=self.offered and not self.checked,
            on=saved["on"],
            live=live,
            approved=bool(network and self.approved(network)),
            network=dict(id=network["id"], name=network["name"]) if network else None,
            admin=network.get("admin", True) if network else True,
            blocked=self.blocked,
            problem=self.problem,
        )

    def link(self, code, name):
        """The address a phone's camera opens. Everything after # stays on the phone."""
        with self.lock:
            if not self.listener:
                return None
            where = f"{self.listener.address}:{self.listener.port}"
            pin = self.listener.pin
        return f"{PAGE}#pair/{where}/{code}/{pin}/{quote(name[:40], safe='')}"
