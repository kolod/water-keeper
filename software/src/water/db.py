"""SQLite settings and logs for the water-keeper automaton."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PULSES_PER_LITRE = 450
DEFAULT_DOSE_LITRES = 1.0
DEFAULT_HEAT_ON_C = 5.0
DEFAULT_HEAT_OFF_C = 8.0


@dataclass(frozen=True)
class Settings:
    pulses_per_litre: int
    dose_litres: float
    heat_on_c: float
    heat_off_c: float

    @property
    def dose_pulses(self) -> int:
        return int(round(self.dose_litres * self.pulses_per_litre))

    def validate(self) -> None:
        if self.pulses_per_litre <= 0:
            raise ValueError("pulses_per_litre must be positive")
        if self.dose_litres <= 0:
            raise ValueError("dose_litres must be positive")
        if self.heat_off_c <= self.heat_on_c:
            raise ValueError("heat_off_c must be greater than heat_on_c")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def hour_bucket(ts: datetime | None = None) -> str:
    moment = (ts or utc_now()).astimezone(timezone.utc).replace(
        minute=0, second=0, microsecond=0
    )
    return moment.isoformat()


class Database:
    """Persistent settings, totals, and event logs."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                pulses_per_litre INTEGER NOT NULL,
                dose_litres REAL NOT NULL,
                heat_on_c REAL NOT NULL,
                heat_off_c REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS totals (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                water_pulses INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS climate_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                temperature_c REAL NOT NULL,
                humidity_rh REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS hourly_consumption (
                hour TEXT PRIMARY KEY,
                pulses INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS door_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                is_open INTEGER NOT NULL
            );
            """
        )
        row = self._conn.execute("SELECT 1 FROM settings WHERE id = 1").fetchone()
        if row is None:
            settings = Settings(
                pulses_per_litre=DEFAULT_PULSES_PER_LITRE,
                dose_litres=DEFAULT_DOSE_LITRES,
                heat_on_c=DEFAULT_HEAT_ON_C,
                heat_off_c=DEFAULT_HEAT_OFF_C,
            )
            settings.validate()
            self._conn.execute(
                """
                INSERT INTO settings (
                    id, pulses_per_litre, dose_litres, heat_on_c, heat_off_c
                ) VALUES (1, ?, ?, ?, ?)
                """,
                (
                    settings.pulses_per_litre,
                    settings.dose_litres,
                    settings.heat_on_c,
                    settings.heat_off_c,
                ),
            )
        if self._conn.execute("SELECT 1 FROM totals WHERE id = 1").fetchone() is None:
            self._conn.execute("INSERT INTO totals (id, water_pulses) VALUES (1, 0)")

    def get_settings(self) -> Settings:
        row = self._conn.execute(
            """
            SELECT pulses_per_litre, dose_litres, heat_on_c, heat_off_c
            FROM settings WHERE id = 1
            """
        ).fetchone()
        settings = Settings(
            pulses_per_litre=int(row["pulses_per_litre"]),
            dose_litres=float(row["dose_litres"]),
            heat_on_c=float(row["heat_on_c"]),
            heat_off_c=float(row["heat_off_c"]),
        )
        settings.validate()
        return settings

    def set_settings(self, settings: Settings) -> None:
        settings.validate()
        self._conn.execute(
            """
            UPDATE settings SET
                pulses_per_litre = ?,
                dose_litres = ?,
                heat_on_c = ?,
                heat_off_c = ?
            WHERE id = 1
            """,
            (
                settings.pulses_per_litre,
                settings.dose_litres,
                settings.heat_on_c,
                settings.heat_off_c,
            ),
        )

    def update_settings(
        self,
        *,
        pulses_per_litre: int | None = None,
        dose_litres: float | None = None,
        heat_on_c: float | None = None,
        heat_off_c: float | None = None,
    ) -> Settings:
        current = self.get_settings()
        updated = Settings(
            pulses_per_litre=(
                current.pulses_per_litre if pulses_per_litre is None else pulses_per_litre
            ),
            dose_litres=current.dose_litres if dose_litres is None else dose_litres,
            heat_on_c=current.heat_on_c if heat_on_c is None else heat_on_c,
            heat_off_c=current.heat_off_c if heat_off_c is None else heat_off_c,
        )
        self.set_settings(updated)
        return updated

    def total_water_pulses(self) -> int:
        row = self._conn.execute(
            "SELECT water_pulses FROM totals WHERE id = 1"
        ).fetchone()
        return int(row["water_pulses"])

    def add_water_pulses(self, pulses: int, ts: datetime | None = None) -> None:
        if pulses <= 0:
            return
        moment = ts or utc_now()
        self._conn.execute("BEGIN")
        try:
            self._conn.execute(
                "UPDATE totals SET water_pulses = water_pulses + ? WHERE id = 1",
                (pulses,),
            )
            self._conn.execute(
                """
                INSERT INTO hourly_consumption (hour, pulses) VALUES (?, ?)
                ON CONFLICT(hour) DO UPDATE SET pulses = pulses + excluded.pulses
                """,
                (hour_bucket(moment), pulses),
            )
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise

    def log_climate(self, temperature_c: float, humidity_rh: float) -> None:
        self._conn.execute(
            """
            INSERT INTO climate_log (ts, temperature_c, humidity_rh)
            VALUES (?, ?, ?)
            """,
            (utc_now().isoformat(), temperature_c, humidity_rh),
        )

    def log_door(self, is_open: bool) -> None:
        self._conn.execute(
            "INSERT INTO door_events (ts, is_open) VALUES (?, ?)",
            (utc_now().isoformat(), 1 if is_open else 0),
        )
