"""Install the water-keeper automaton as a systemd daemon.

```bash
cd software
uv run install --bus 2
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

from water.daemon import SERVICE_NAME, SERVICE_UNIT

DEFAULT_DB_SYSTEM = Path("/var/lib/water-keeper/water.db")


def _software_root() -> Path:
    """Return the ``software/`` directory that contains ``pyproject.toml``."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").is_file() and (parent / "src" / "water").is_dir():
            return parent
    raise SystemExit("could not locate the software project root")


def _run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(cmd))
    return subprocess.run(cmd, check=check, text=True)


def _which_or_die(name: str) -> Path:
    path = shutil.which(name)
    if path is None:
        raise SystemExit(f"{name} not found in PATH")
    return Path(path)


def _water_executable(root: Path) -> Path:
    candidate = root / ".venv" / "bin" / "water"
    if not candidate.is_file():
        raise SystemExit(
            f"{candidate} is missing; run `uv sync` in {root} first "
            "(install does this automatically)"
        )
    return candidate


def _service_unit(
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
) -> None:
    root = _software_root()
    user = getpass.getuser()
    uv = _which_or_die("uv")
    _run([str(uv), "sync", "--project", str(root)])
    water_bin = _water_executable(root)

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

    unit = _service_unit(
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
    )

    if system:
        unit_path = Path(f"/etc/systemd/system/{SERVICE_UNIT}")
    else:
        unit_path = Path.home() / ".config" / "systemd" / "user" / SERVICE_UNIT

    _write_text(unit_path, unit, system=system)
    print(f"wrote {unit_path}")

    _systemctl(system, "daemon-reload")
    _systemctl(system, "enable", SERVICE_UNIT)
    if start:
        _systemctl(system, "restart", SERVICE_UNIT)
        _systemctl(system, "--no-pager", "--full", "status", SERVICE_UNIT, check=False)

    print()
    print(f"daemon installed: {SERVICE_UNIT}")
    print(f"  bus={bus} db={db}")
    if system:
        print(f"  manage: sudo systemctl status {SERVICE_NAME}")
        print(f"  logs:   journalctl -u {SERVICE_NAME} -f")
    else:
        print(f"  manage: systemctl --user status {SERVICE_NAME}")
        print(f"  logs:   journalctl --user -u {SERVICE_NAME} -f")
        print("  tip: enable lingering for boot without login: loginctl enable-linger $USER")


def remove(*, system: bool) -> None:
    _systemctl(system, "disable", "--now", SERVICE_UNIT, check=False)
    if system:
        path = Path(f"/etc/systemd/system/{SERVICE_UNIT}")
        _run(["sudo", "rm", "-f", str(path)], check=False)
    else:
        path = Path.home() / ".config" / "systemd" / "user" / SERVICE_UNIT
        path.unlink(missing_ok=True)
    _systemctl(system, "daemon-reload", check=False)
    print(f"removed {SERVICE_UNIT}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Install water-keeper as a systemd daemon (uv run install)."
    )
    parser.add_argument("--bus", type=int, help="Linux I2C bus number (required to install)")
    parser.add_argument("--db", type=Path, help="SQLite database path")
    parser.add_argument("--addr", default="0x37", help="application I2C address")
    parser.add_argument("--sht-addr", default="0x44", help="SHT3x I2C address")
    parser.add_argument("--lcd-addr", default="0x27", help="PCF8574 LCD address")
    parser.add_argument("--no-lcd", action="store_true", help="disable the HD44780 display")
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
        help="disable and remove the systemd unit",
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
        )
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
