"""Optional hardware readings. Never block the scheduler on firmware or WMI."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path


def parse_report(data):
    batteries = ET.fromstring(data).findall("./{*}Batteries/{*}Battery")
    if not batteries:
        return None
    design = full = 0
    for battery in batteries:
        try:
            original = int(battery.findtext("{*}DesignCapacity") or 0)
            charged = int(battery.findtext("{*}FullChargeCapacity") or 0)
        except ValueError:
            return None
        if not 0 < original < 0xFFFFFFFF or not 0 < charged <= original * 1.25:
            return None
        design += original
        full += charged
    cycles = batteries[0].findtext("{*}CycleCount") or ""
    count = int(cycles) if len(batteries) == 1 and cycles.isdecimal() else 0
    return dict(
        design=design,
        full=full,
        health=round(100 * full / design),
        cycles=count if 0 < count < 65535 else None,
    )


def windows_tool(name, *args, timeout=20):
    return subprocess.run(
        [str(Path(os.environ["SystemRoot"]) / "System32" / name), *args],
        check=True,
        capture_output=True,
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout


def battery_health():
    with tempfile.TemporaryDirectory(prefix="harbor-power-") as folder:
        report = Path(folder) / "battery.xml"
        windows_tool(
            "powercfg.exe",
            "/batteryreport",
            "/output",
            str(report),
            "/xml",
            timeout=150,
        )
        return parse_report(report.read_bytes())


def windows_temperature():
    # Optional local sensor providers. Do not request elevation or start drivers.
    script = """
    foreach ($provider in 'LibreHardwareMonitor','OpenHardwareMonitor') {
        $values = Get-CimInstance -Namespace ('root/' + $provider) -ClassName Sensor -Filter "SensorType='Temperature'" -ErrorAction SilentlyContinue |
            Where-Object { $_.Identifier -match 'cpu|gpu' -and $_.Value -gt 0 -and $_.Value -le 150 } |
            Measure-Object -Property Value -Maximum
        if ($values.Count) { $values.Maximum | ConvertTo-Json -Compress; break }
    }
    """
    raw = windows_tool(
        "WindowsPowerShell/v1.0/powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        script,
    )
    value = json.loads(raw) if raw.strip() else None
    return round(value, 1) if type(value) in (float, int) and 0 < value <= 150 else None


def discharge_watts(root=Path("/sys/class/power_supply")):
    """Measure what the whole laptop draws. Only possible while on battery."""
    total = 0
    if sys.platform == "win32":
        raw = windows_tool(
            "WindowsPowerShell/v1.0/powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Get-CimInstance -Namespace root/wmi -ClassName BatteryStatus -ErrorAction Stop |"
            " Where-Object { $_.Discharging } | Measure-Object DischargeRate -Sum |"
            " ForEach-Object { $_.Sum } | ConvertTo-Json -Compress",
        )
        value = json.loads(raw) if raw.strip() else None
        total = value / 1000 if type(value) in (int, float) else 0
    else:
        for battery in root.glob("BAT*"):
            try:
                if (battery / "status").read_text().strip() != "Discharging":
                    continue
                if (battery / "power_now").exists():
                    total += abs(int((battery / "power_now").read_text())) / 1e6
                else:
                    amps = abs(int((battery / "current_now").read_text())) / 1e6
                    total += amps * int((battery / "voltage_now").read_text()) / 1e6
            except (OSError, ValueError):
                continue
    return round(total, 1) if 0.5 <= total <= 1000 else None


class Hardware:
    def __init__(self):
        self.draw = (0, None)
        self.next_draw = 0
        self.draw_worker = None
        self.health = None
        self.thermal = (0, None)
        self.next_temp = self.next_health = 0
        self.temp_worker = self.health_worker = None

    def read_heat(self):
        try:
            temp = windows_temperature()
        except (OSError, ValueError, subprocess.SubprocessError):
            temp = None
        self.thermal = (time.monotonic(), temp)
        self.next_temp = time.monotonic() + (15 if temp is not None else 600)

    def read_health(self):
        try:
            self.health = battery_health()
        except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError):
            self.health = None
        self.next_health = time.monotonic() + (21600 if self.health else 1800)

    def read_draw(self):
        try:
            value = discharge_watts()
        except (OSError, ValueError, subprocess.SubprocessError):
            value = None
        self.draw = (time.monotonic(), value)
        self.next_draw = time.monotonic() + (240 if value else 1800)

    def enrich(self, readings):
        now = time.monotonic()
        if readings.get("battery"):
            if now >= self.next_draw and not (
                self.draw_worker and self.draw_worker.is_alive()
            ):
                self.draw_worker = threading.Thread(target=self.read_draw, daemon=True)
                self.draw_worker.start()
            if self.draw[1] and now - self.draw[0] < 600:
                readings["watts"] = self.draw[1]
        if sys.platform != "win32":
            return
        if now >= self.next_temp and not (
            self.temp_worker and self.temp_worker.is_alive()
        ):
            self.temp_worker = threading.Thread(target=self.read_heat, daemon=True)
            self.temp_worker.start()
        if (
            readings.get("battery") is not None
            and now >= self.next_health
            and not (self.health_worker and self.health_worker.is_alive())
        ):
            self.health_worker = threading.Thread(target=self.read_health, daemon=True)
            self.health_worker.start()
        sampled, temp = self.thermal
        if readings.get("temp") is None and now - sampled < 40:
            readings["temp"] = temp
        readings["batteryHealth"] = self.health
        readings["checkingBattery"] = bool(
            self.health_worker and self.health_worker.is_alive()
        )
