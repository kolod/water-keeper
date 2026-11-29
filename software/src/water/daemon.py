"""Detect the water-keeper systemd daemon so bus tools do not collide with it."""

from __future__ import annotations

import subprocess

SERVICE_NAME = "water-keeper"
SERVICE_UNIT = f"{SERVICE_NAME}.service"
WEB_SERVICE_NAME = "water-keeper-web"
WEB_SERVICE_UNIT = f"{WEB_SERVICE_NAME}.service"


def _is_active(*, system: bool) -> bool:
    cmd = ["systemctl"]
    if not system:
        cmd.append("--user")
    cmd.extend(["is-active", "--quiet", SERVICE_UNIT])
    try:
        return subprocess.run(
            cmd,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode == 0
    except OSError:
        return False


def daemon_scopes() -> list[str]:
    """Return ``system`` / ``user`` for each active water-keeper unit."""
    scopes: list[str] = []
    if _is_active(system=True):
        scopes.append("system")
    if _is_active(system=False):
        scopes.append("user")
    return scopes


def require_daemon_stopped() -> None:
    """Exit immediately if the automaton daemon holds the I2C bus."""
    scopes = daemon_scopes()
    if not scopes:
        return

    lines = [
        f"{SERVICE_UNIT} is running ({', '.join(scopes)}).",
        "Stop it before using I2C tools:",
    ]
    if "system" in scopes:
        lines.append(f"  sudo systemctl stop {SERVICE_NAME}")
    if "user" in scopes:
        lines.append(f"  systemctl --user stop {SERVICE_NAME}")
    lines.append(f"Status: systemctl status {SERVICE_NAME}")
    raise SystemExit("\n".join(lines))
