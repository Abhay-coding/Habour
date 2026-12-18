from unittest.mock import MagicMock

import pytest

from harbor import startup


def test_manage_only_own_entry():
    registry = MagicMock()
    registry.REG_SZ = 1
    key = registry.CreateKeyEx.return_value.__enter__.return_value
    command = startup.command(r"C:\My Apps\Harbor.exe")
    assert command == r'"C:\My Apps\Harbor.exe" --login'
    registry.QueryValueEx.side_effect = FileNotFoundError
    startup.configure(registry, command, True)
    registry.SetValueEx.assert_called_once_with(key, startup.NAME, 0, 1, command)
    registry.QueryValueEx.side_effect = None
    registry.QueryValueEx.return_value = ("someone else", 1)
    for enabled in (True, False):
        with pytest.raises(ValueError):
            startup.configure(registry, command, enabled)
    registry.DeleteValue.assert_not_called()
    registry.QueryValueEx.return_value = (command, 1)
    startup.configure(registry, command, False)
    registry.DeleteValue.assert_called_once_with(key, startup.NAME)


def test_login_requires_existing_owner(tmp_path):
    assert not startup.configured(tmp_path)
    state = tmp_path / "state.json"
    state.write_text("{}")
    assert not startup.configured(tmp_path)
    state.write_text('{"name":"Owner","password":"hash"}')
    assert startup.configured(tmp_path)
