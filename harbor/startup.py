"""Owner-controlled Windows sign-in for the packaged local server."""

import json

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "HarborDesktopServer"


def command(exe):
    value = f'"{exe}" --login'
    if len(value) > 260 or '"' in str(exe):
        raise ValueError("Move Harbor.exe to a shorter permanent path.")
    return value


def configured(home):
    try:
        state = json.loads((home / "state.json").read_text("utf8"))
        return isinstance(state, dict) and bool(
            state.get("name") and state.get("password")
        )
    except (ValueError, OSError):
        return False


def recoverable(home):
    """Settings that are lost but can be restored still belong to an owner."""
    from harbor.points import points

    return configured(home) or bool(points(home))


def matches(registry, key, expected):
    try:
        value, kind = registry.QueryValueEx(key, NAME)
    except FileNotFoundError:
        return False
    if value != expected or kind != registry.REG_SZ:
        raise ValueError(
            "Another startup entry already uses this name. Disable it from the original copy of Harbor."
        )
    return True


def registered(registry, expected):
    try:
        with registry.OpenKey(registry.HKEY_CURRENT_USER, KEY) as key:
            return matches(registry, key, expected)
    except FileNotFoundError:
        return False


def configure(registry, expected, enabled):
    access = registry.KEY_QUERY_VALUE | registry.KEY_SET_VALUE
    with registry.CreateKeyEx(registry.HKEY_CURRENT_USER, KEY, 0, access) as key:
        current = matches(registry, key, expected)
        if enabled and not current:
            registry.SetValueEx(key, NAME, 0, registry.REG_SZ, expected)
        elif current and not enabled:
            registry.DeleteValue(key, NAME)
