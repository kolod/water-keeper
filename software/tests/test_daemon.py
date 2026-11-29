import pytest

from water import daemon


def test_require_daemon_stopped_passes_when_inactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(daemon, "daemon_scopes", lambda: [])
    daemon.require_daemon_stopped()


def test_require_daemon_stopped_exits_when_active(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(daemon, "daemon_scopes", lambda: ["system"])
    with pytest.raises(SystemExit, match="systemctl stop water-keeper"):
        daemon.require_daemon_stopped()
