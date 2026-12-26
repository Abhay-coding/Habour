import pytest

from harbor import window


class Registry:
    HKEY_LOCAL_MACHINE = "machine"
    HKEY_CURRENT_USER = "user"

    def __init__(self, default="", **paths):
        self.values = {("user", window.CHOICE, "ProgId"): default}
        for name, (root, path) in paths.items():
            self.values[root, window.PATHS + name + ".exe", ""] = str(path)

    def OpenKey(self, root, key):
        registry = self

        class Key:
            def __enter__(self):
                return root, key

            def __exit__(self, *args):
                pass

        if not any(k[:2] == (root, key) for k in registry.values):
            raise FileNotFoundError(key)
        return Key()

    def QueryValueEx(self, handle, name):
        return self.values[(*handle, name)], 1


@pytest.fixture
def programs(tmp_path):
    for name in ("msedge.exe", "chrome.exe", "other.exe"):
        (tmp_path / name).touch()
    return tmp_path


def test_browser_choice(programs):
    edge, chrome = programs / "msedge.exe", programs / "chrome.exe"
    both = dict(msedge=("machine", edge), chrome=("user", chrome))
    assert window.browser(Registry("ChromeHTML", **both)) == chrome
    assert window.browser(Registry("MSEdgeHTM", **both)) == edge
    assert window.browser(Registry("FirefoxURL-1", **both)) == edge
    assert window.browser(Registry("ChromeHTML", msedge=("machine", edge))) == edge
    quoted = Registry("", msedge=("machine", f'"{edge}"'))
    assert window.browser(quoted) == edge


def test_browser_missing(programs):
    assert window.browser(Registry()) is None
    for path in (programs / "gone" / "msedge.exe", "msedge.exe", programs / "other.exe"):
        assert window.browser(Registry("", msedge=("machine", path))) is None


@pytest.mark.parametrize("problem", ["none", "blocked"])
def test_falls_back_to_a_tab(monkeypatch, programs, problem):
    monkeypatch.setitem(__import__("sys").modules, "winreg", Registry())
    opened = []
    monkeypatch.setattr(window.webbrowser, "open", opened.append)

    def blocked(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(window.subprocess, "Popen", blocked)
    found = None if problem == "none" else programs / "msedge.exe"
    monkeypatch.setattr(window, "browser", lambda registry: found)
    window.show("http://127.0.0.1:8787/")
    assert opened == ["http://127.0.0.1:8787/"]


def test_opens_a_window(monkeypatch, programs):
    monkeypatch.setitem(__import__("sys").modules, "winreg", Registry())
    monkeypatch.setattr(window, "browser", lambda registry: programs / "msedge.exe")
    calls = []
    monkeypatch.setattr(
        window.subprocess, "Popen", lambda args, **kw: calls.append((args, kw))
    )
    monkeypatch.setattr(window.webbrowser, "open", lambda url: pytest.fail(url))
    window.show("http://127.0.0.1:8787/")
    args, options = calls[0]
    assert args[1] == "--app=http://127.0.0.1:8787/"
    assert options["cwd"] == programs and "shell" not in options
