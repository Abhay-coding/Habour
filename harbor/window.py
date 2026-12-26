"""Show the dashboard in its own window, using a browser already on this PC."""

import subprocess
import webbrowser
from pathlib import Path

from harbor.updates import fresh_environment

CHOICE = (
    r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
)
PATHS = r"Software\Microsoft\Windows\CurrentVersion\App Paths" + "\\"


def read(registry, root, key, name):
    try:
        with registry.OpenKey(root, key) as handle:
            return str(registry.QueryValueEx(handle, name)[0])
    except OSError:
        return ""


def browser(registry):
    """Prefer Chrome when it is the default, so an existing sign-in still works."""
    default = read(registry, registry.HKEY_CURRENT_USER, CHOICE, "ProgId")
    names = ["msedge.exe"]
    if default.startswith("ChromeHTML"):
        names.insert(0, "chrome.exe")
    for name in names:
        for root in (registry.HKEY_LOCAL_MACHINE, registry.HKEY_CURRENT_USER):
            path = Path(read(registry, root, PATHS + name, "").strip('"'))
            if path.is_absolute() and path.name.lower() == name and path.is_file():
                return path
    return None


def show(url):
    """Open a plain window, or a normal browser tab if that isn't possible."""
    try:
        import winreg

        path = browser(winreg)
        if path:
            subprocess.Popen(
                [str(path), "--app=" + url, "--no-first-run"],
                cwd=path.parent,
                env=fresh_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
    except (ImportError, OSError):
        pass
    webbrowser.open(url)
