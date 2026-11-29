"""CLI for viewing and editing automaton settings in SQLite."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from water.db import Database
from water.main import DEFAULT_DB


def _print_settings(db: Database) -> None:
    settings = db.get_settings()
    total = db.total_water_pulses()
    litres = total / settings.pulses_per_litre
    print(f"pulses_per_litre = {settings.pulses_per_litre}")
    print(f"dose_litres      = {settings.dose_litres}")
    print(f"dose_pulses      = {settings.dose_pulses}")
    print(f"heat_on_c        = {settings.heat_on_c}")
    print(f"heat_off_c       = {settings.heat_off_c}")
    print(f"total_water      = {total} pulses ({litres:.3f} L)")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Edit water-keeper SQLite settings.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite database path")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("show", help="print current settings and totals")

    set_cmd = sub.add_parser("set", help="update one or more settings")
    set_cmd.add_argument("--pulses-per-litre", type=int)
    set_cmd.add_argument("--dose-litres", type=float)
    set_cmd.add_argument("--heat-on-c", type=float)
    set_cmd.add_argument("--heat-off-c", type=float)

    args = parser.parse_args(argv)

    try:
        with Database(args.db) as db:
            if args.command == "show":
                _print_settings(db)
                return
            if args.command == "set":
                if (
                    args.pulses_per_litre is None
                    and args.dose_litres is None
                    and args.heat_on_c is None
                    and args.heat_off_c is None
                ):
                    raise SystemExit("pass at least one setting to change")
                db.update_settings(
                    pulses_per_litre=args.pulses_per_litre,
                    dose_litres=args.dose_litres,
                    heat_on_c=args.heat_on_c,
                    heat_off_c=args.heat_off_c,
                )
                _print_settings(db)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
