"""Install the water-keeper automaton and web UI as systemd daemons.

```bash
cd software
uv run install --bus 2
uv run install --bus 2 --web-port 8080
uv run install --bus 2 --no-web
uv run install --bus 2 --remove
```
"""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import subprocess
import sys
from pathlib import Path

from water.daemon import (
    SERVICE_NAME,
    SERVICE_UNIT,
    WEB_SERVICE_NAME,
    WEB_SERVICE_UNIT,
)

DEFAULT_DB_SYSTEM = Path("/var/lib/water-keeper/water.db")
DEFAULT_WEB_HOST = "0.0.0.0"
DEFAULT_WEB_PORT = 8080


def _software_root() -> Path:
    """Return the ``software/`` directory that contains ``pyproject.toml``."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").is_file() and (parent / "src" / "water").is_dir():
            return parent
    raise SystemExit("could not locate the software project root")


def _run(cmd: list[str], *, check: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(cmd))
    return subprocess.run(cmd, check=check, text=True, cwd=cwd)


def _which_or_die(name: str) -> Path:
    path = shutil.which(name)
    if path is None:
        raise SystemExit(f"{name} not found in PATH")
    return Path(path)


def _prompt_skip_web_without_npm() -> bool:
    """Ask whether to continue without the web UI when ``npm`` is missing.

    Returns True to skip web install. Aborts the whole install otherwise.
    """
    print("npm was not found in PATH.")
    print("Install Node.js/npm first, or skip the web UI for now.")
    print("  Debian/Ubuntu: sudo apt install npm")
    print("  Or re-run with: uv run install --bus … --no-web")
    if not sys.stdin.isatty():
        raise SystemExit(
            "non-interactive install cannot build the web UI without npm; "
            "install npm or pass --no-web"
        )
    while True:
        choice = input("Skip web UI and continue? [s]kip / [a]bort: ").strip().lower()
        if choice in ("s", "skip"):
            print("continuing without water-keeper-web")
            return True
        if choice in ("a", "abort", "q", "quit", ""):
            raise SystemExit("install aborted; install npm and re-run, or use --no-web")
        print("please answer s (skip) or a (abort)")


def _venv_executable(root: Path, name: str) -> Path:
    candidate = root / ".venv" / "bin" / name
    if not candidate.is_file():
        raise SystemExit(
            f"{candidate} is missing; run `uv sync` in {root} first "
            "(install does this automatically)"
        )
    return candidate


def _unit_path(unit: str, *, system: bool) -> Path:
    if system:
        return Path(f"/etc/systemd/system/{unit}")
    return Path.home() / ".config" / "systemd" / "user" / unit


def _automaton_unit(
    *,
    user: str,
    root: Path,
    water_bin: Path,
    bus: int,
    db: Path,
    board_addr: str,
    sht_addr: str,
    lcd_addr: str,
    no_lcd: bool,
    system: bool,
) -> str:
    lcd_args = " --no-lcd" if no_lcd else f" --lcd-addr {lcd_addr}"
    exec_start = (
        f"{water_bin} --bus {bus} --db {db} "
        f"--addr {board_addr} --sht-addr {sht_addr}{lcd_args}"
    )
    wanted = "multi-user.target" if system else "default.target"
    lines = [
        "[Unit]",
        "Description=Water-keeper vending automaton",
        "After=local-fs.target",
        "Wants=local-fs.target",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={root}",
        f"ExecStart={exec_start}",
        "Restart=on-failure",
        "RestartSec=3",
        "Environment=PYTHONUNBUFFERED=1",
    ]
    if system:
        lines.append(f"User={user}")
        # I2C device nodes are typically group-owned by i2c.
        lines.append("SupplementaryGroups=i2c")
    lines.extend(
        [
            "",
            "[Install]",
            f"WantedBy={wanted}",
            "",
        ]
    )
    return "\n".join(lines)


def _web_unit(
    *,
    user: str,
    root: Path,
    web_bin: Path,
    db: Path,
    host: str,
    port: int,
    system: bool,
) -> str:
    exec_start = f"{web_bin} --db {db} --host {host} --port {port}"
    wanted = "multi-user.target" if system else "default.target"
    lines = [
        "[Unit]",
        "Description=Water-keeper web UI",
        "After=network-online.target local-fs.target",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={root}",
        f"ExecStart={exec_start}",
        "Restart=on-failure",
        "RestartSec=3",
        "Environment=PYTHONUNBUFFERED=1",
    ]
    if system:
        lines.append(f"User={user}")
    lines.extend(
        [
            "",
            "[Install]",
            f"WantedBy={wanted}",
            "",
        ]
    )
    return "\n".join(lines)


def _systemctl(system: bool, *args: str, check: bool = True) -> None:
    cmd = ["systemctl"]
    if not system:
        cmd.append("--user")
    if system and os.geteuid() != 0:
        cmd = ["sudo", *cmd]
    _run([*cmd, *args], check=check)


def _write_text(path: Path, content: str, *, system: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if system and os.geteuid() != 0:
        print(f"+ sudo tee {path}")
        subprocess.run(
            ["sudo", "tee", str(path)],
            input=content,
            text=True,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        return
    path.write_text(content)


def _build_web_ui(root: Path) -> None:
    web_dir = root / "web"
    if not (web_dir / "package.json").is_file():
        raise SystemExit(f"web UI sources missing at {web_dir}")
    npm = _which_or_die("npm")
    lock = web_dir / "package-lock.json"
    if lock.is_file():
        _run([str(npm), "ci"], cwd=web_dir)
    else:
        _run([str(npm), "install"], cwd=web_dir)
    _run([str(npm), "run", "build"], cwd=web_dir)
    index = web_dir / "build" / "index.html"
    if not index.is_file():
        raise SystemExit(f"web build failed: {index} is missing")


def install(
    *,
    bus: int,
    db: Path | None,
    board_addr: str,
    sht_addr: str,
    lcd_addr: str,
    no_lcd: bool,
    system: bool,
    start: bool,
    with_web: bool,
    web_host: str,
    web_port: int,
) -> None:
    root = _software_root()
    user = getpass.getuser()
    uv = _which_or_die("uv")
    _run([str(uv), "sync", "--project", str(root)])
    water_bin = _venv_executable(root, "water")

    if db is None:
        db = DEFAULT_DB_SYSTEM if system else (root / "water.db")
    db = db.resolve()
    if system:
        db_dir = db.parent
        if os.geteuid() != 0:
            _run(["sudo", "mkdir", "-p", str(db_dir)])
            _run(["sudo", "chown", f"{user}:{user}", str(db_dir)])
        else:
            db_dir.mkdir(parents=True, exist_ok=True)
            shutil.chown(db_dir, user=user)

    if with_web and shutil.which("npm") is None:
        if _prompt_skip_web_without_npm():
            with_web = False

    units: list[tuple[str, str]] = [
        (
            SERVICE_UNIT,
            _automaton_unit(
                user=user,
                root=root,
                water_bin=water_bin,
                bus=bus,
                db=db,
                board_addr=board_addr,
                sht_addr=sht_addr,
                lcd_addr=lcd_addr,
                no_lcd=no_lcd,
                system=system,
            ),
        )
    ]

    if with_web:
        _build_web_ui(root)
        web_bin = _venv_executable(root, "web")
        units.append(
            (
                WEB_SERVICE_UNIT,
                _web_unit(
                    user=user,
                    root=root,
                    web_bin=web_bin,
                    db=db,
                    host=web_host,
                    port=web_port,
                    system=system,
                ),
            )
        )

    for unit_name, content in units:
        path = _unit_path(unit_name, system=system)
        _write_text(path, content, system=system)
        print(f"wrote {path}")

    _systemctl(system, "daemon-reload")
    for unit_name, _ in units:
        _systemctl(system, "enable", unit_name)
        if start:
            _systemctl(system, "restart", unit_name)
            _systemctl(system, "--no-pager", "--full", "status", unit_name, check=False)

    print()
    print(f"daemon installed: {SERVICE_UNIT}")
    print(f"  bus={bus} db={db}")
    if with_web:
        print(f"web installed:    {WEB_SERVICE_UNIT}")
        print(f"  url=http://{web_host}:{web_port}  db={db}")
        print("  default login: admin / admin")
    if system:
        print(f"  manage: sudo systemctl status {SERVICE_NAME}")
        if with_web:
            print(f"          sudo systemctl status {WEB_SERVICE_NAME}")
        print(f"  logs:   journalctl -u {SERVICE_NAME} -f")
        if with_web:
            print(f"          journalctl -u {WEB_SERVICE_NAME} -f")
    else:
        print(f"  manage: systemctl --user status {SERVICE_NAME}")
        if with_web:
            print(f"          systemctl --user status {WEB_SERVICE_NAME}")
        print(f"  logs:   journalctl --user -u {SERVICE_NAME} -f")
        if with_web:
            print(f"          journalctl --user -u {WEB_SERVICE_NAME} -f")
        print("  tip: enable lingering for boot without login: loginctl enable-linger $USER")


def remove(*, system: bool) -> None:
    for unit in (SERVICE_UNIT, WEB_SERVICE_UNIT):
        _systemctl(system, "disable", "--now", unit, check=False)
        path = _unit_path(unit, system=system)
        if system:
            _run(["sudo", "rm", "-f", str(path)], check=False)
        else:
            path.unlink(missing_ok=True)
    _systemctl(system, "daemon-reload", check=False)
    print(f"removed {SERVICE_UNIT} and {WEB_SERVICE_UNIT}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Install water-keeper automaton and web UI as systemd daemons."
    )
    parser.add_argument("--bus", type=int, help="Linux I2C bus number (required to install)")
    parser.add_argument("--db", type=Path, help="SQLite database path")
    parser.add_argument("--addr", default="0x37", help="application I2C address")
    parser.add_argument("--sht-addr", default="0x44", help="SHT3x I2C address")
    parser.add_argument("--lcd-addr", default="0x27", help="PCF8574 LCD address")
    parser.add_argument("--no-lcd", action="store_true", help="disable the HD44780 display")
    parser.add_argument(
        "--no-web",
        action="store_true",
        help="install only the automaton (skip building and enabling the web UI)",
    )
    parser.add_argument("--web-host", default=DEFAULT_WEB_HOST, help="web UI bind address")
    parser.add_argument(
        "--web-port",
        type=int,
        default=DEFAULT_WEB_PORT,
        help="web UI TCP port",
    )
    parser.add_argument(
        "--user",
        action="store_true",
        help="install a systemd --user unit instead of a system unit",
    )
    parser.add_argument(
        "--no-start",
        action="store_true",
        help="enable the unit but do not start it yet",
    )
    parser.add_argument(
        "--remove",
        action="store_true",
        help="disable and remove the systemd units",
    )
    args = parser.parse_args(argv)

    system = not args.user
    try:
        if args.remove:
            remove(system=system)
            return
        if args.bus is None:
            raise SystemExit("--bus is required (unless using --remove)")
        install(
            bus=args.bus,
            db=args.db,
            board_addr=args.addr,
            sht_addr=args.sht_addr,
            lcd_addr=args.lcd_addr,
            no_lcd=args.no_lcd,
            system=system,
            start=not args.no_start,
            with_web=not args.no_web,
            web_host=args.web_host,
            web_port=args.web_port,
        )
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
