"""SQLite settings and logs for the water-keeper automaton."""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal


class _SerializedConnection:
    """SQLite connection usable from many threads (uvicorn workers).

    Buffers each statement's rows under a lock so callers can keep using
    ``.execute(...).fetchone()`` / ``fetchall()`` / ``lastrowid``.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._lock = threading.RLock()

    @property
    def row_factory(self) -> Any:
        return self._conn.row_factory

    @row_factory.setter
    def row_factory(self, value: Any) -> None:
        self._conn.row_factory = value

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def executescript(self, sql_script: str) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.executescript(sql_script)

    def execute(self, sql: str, parameters: Any = ()) -> "_BufferedCursor":
        with self._lock:
            cursor = self._conn.execute(sql, parameters)
            return _BufferedCursor(cursor)


class _BufferedCursor:
    def __init__(self, cursor: sqlite3.Cursor) -> None:
        self.lastrowid = cursor.lastrowid
        self.rowcount = cursor.rowcount
        self._rows = cursor.fetchall()
        self._index = 0

    def fetchone(self) -> Any:
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self) -> list[Any]:
        rows = self._rows[self._index :]
        self._index = len(self._rows)
        return rows

DEFAULT_PULSES_PER_LITRE = 450
DEFAULT_DOSE_LITRES = 1.0
DEFAULT_HEAT_ON_C = 5.0
DEFAULT_HEAT_OFF_C = 8.0

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "admin"
AUTOMATON_STALE_S = 5.0
LOGIN_RETRY_WAIT_S = 30
LOGIN_BAN_AFTER_FAILURES = 10
LOGIN_BAN_S = 24 * 60 * 60

Role = Literal["admin", "service", "user"]
ROLES: tuple[Role, ...] = ("admin", "service", "user")


class LoginCooldown(Exception):
    """Raised when the client must wait before another login attempt."""

    def __init__(self, retry_after_s: int) -> None:
        self.retry_after_s = retry_after_s
        super().__init__(f"wait {retry_after_s}s before next login attempt")


class LoginBanned(Exception):
    """Raised when the client IP is temporarily banned."""

    def __init__(self, until: datetime) -> None:
        self.until = until
        super().__init__(f"ip banned until {until.isoformat()}")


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


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """Return a scrypt password hash (`scrypt$salt$hash`)."""
    if not password:
        raise ValueError("password must not be empty")
    salt_bytes = salt if salt is not None else os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt_bytes,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return (
        "scrypt$"
        f"{base64.urlsafe_b64encode(salt_bytes).decode('ascii')}$"
        f"{base64.urlsafe_b64encode(digest).decode('ascii')}"
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        kind, salt_b64, digest_b64 = encoded.split("$", 2)
    except ValueError:
        return False
    if kind != "scrypt":
        return False
    salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
    return secrets.compare_digest(hash_password(password, salt=salt), encoded)


@dataclass(frozen=True)
class User:
    id: int
    username: str
    role: Role

    def can_edit_settings(self) -> bool:
        return self.role in ("admin", "service")

    def can_manage_users(self) -> bool:
        return self.role == "admin"


class Database:
    """Persistent settings, totals, and event logs."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw = sqlite3.connect(
            self.path,
            isolation_level=None,
            check_same_thread=False,
            timeout=30.0,
        )
        raw.row_factory = sqlite3.Row
        # WAL lets the automaton and web UI share one DB safely across processes.
        raw.execute("PRAGMA journal_mode=WAL")
        raw.execute("PRAGMA busy_timeout=30000")
        raw.execute("PRAGMA foreign_keys = ON")
        # Serialize access: FastAPI runs sync routes in a thread pool.
        self._conn = _SerializedConnection(raw)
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
                heat_off_c REAL NOT NULL,
                updated_at TEXT NOT NULL,
                applied_at TEXT NOT NULL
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

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'service', 'user')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runtime (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                heartbeat_at TEXT NOT NULL DEFAULT '',
                board_ok INTEGER NOT NULL DEFAULT 0,
                paused INTEGER NOT NULL DEFAULT 0,
                heater_on INTEGER NOT NULL DEFAULT 0,
                low_water INTEGER NOT NULL DEFAULT 0,
                high_water INTEGER NOT NULL DEFAULT 0,
                door_open INTEGER NOT NULL DEFAULT 0,
                dose_pulses INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS login_guard (
                ip TEXT PRIMARY KEY,
                fail_count INTEGER NOT NULL DEFAULT 0,
                last_fail_at TEXT NOT NULL DEFAULT '',
                banned_until TEXT NOT NULL DEFAULT ''
            );
            """
        )
        cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(settings)").fetchall()
        }
        if "updated_at" not in cols:
            self._conn.execute(
                "ALTER TABLE settings ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''"
            )
            self._conn.execute(
                "UPDATE settings SET updated_at = ? WHERE updated_at = ''",
                (utc_now().isoformat(),),
            )
            cols.add("updated_at")
        if "applied_at" not in cols:
            self._conn.execute(
                "ALTER TABLE settings ADD COLUMN applied_at TEXT NOT NULL DEFAULT ''"
            )
            self._conn.execute(
                "UPDATE settings SET applied_at = updated_at WHERE applied_at = ''"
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
            stamp = utc_now().isoformat()
            self._conn.execute(
                """
                INSERT INTO settings (
                    id, pulses_per_litre, dose_litres, heat_on_c, heat_off_c,
                    updated_at, applied_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?)
                """,
                (
                    settings.pulses_per_litre,
                    settings.dose_litres,
                    settings.heat_on_c,
                    settings.heat_off_c,
                    stamp,
                    stamp,
                ),
            )
        if self._conn.execute("SELECT 1 FROM totals WHERE id = 1").fetchone() is None:
            self._conn.execute("INSERT INTO totals (id, water_pulses) VALUES (1, 0)")
        if self._conn.execute("SELECT 1 FROM runtime WHERE id = 1").fetchone() is None:
            self._conn.execute("INSERT INTO runtime (id) VALUES (1)")
        runtime_cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(runtime)").fetchall()
        }
        if "high_water" not in runtime_cols:
            self._conn.execute(
                "ALTER TABLE runtime ADD COLUMN high_water INTEGER NOT NULL DEFAULT 0"
            )
        if self._conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None:
            self.create_user(
                DEFAULT_ADMIN_USERNAME,
                DEFAULT_ADMIN_PASSWORD,
                role="admin",
            )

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

    def settings_updated_at(self) -> str:
        row = self._conn.execute(
            "SELECT updated_at FROM settings WHERE id = 1"
        ).fetchone()
        return str(row["updated_at"])

    def mark_settings_applied(self) -> None:
        """Record that the automaton has loaded the current settings row."""
        self._conn.execute(
            "UPDATE settings SET applied_at = updated_at WHERE id = 1"
        )

    def settings_applied(self) -> bool:
        row = self._conn.execute(
            "SELECT updated_at, applied_at FROM settings WHERE id = 1"
        ).fetchone()
        return str(row["updated_at"]) == str(row["applied_at"])

    def settings_view(self) -> dict[str, object]:
        """Settings plus sync status for the web UI."""
        settings = self.get_settings()
        row = self._conn.execute(
            "SELECT updated_at, applied_at FROM settings WHERE id = 1"
        ).fetchone()
        updated_at = str(row["updated_at"])
        applied_at = str(row["applied_at"])
        return {
            **settings.__dict__,
            "updated_at": updated_at,
            "applied_at": applied_at,
            "applied": updated_at == applied_at,
        }

    def touch_automaton(
        self,
        *,
        board_ok: bool,
        paused: bool,
        heater_on: bool,
        low_water: bool,
        high_water: bool,
        door_open: bool,
        dose_pulses: int,
    ) -> None:
        """Write a heartbeat so the web UI can tell the automaton is alive."""
        self._conn.execute(
            """
            UPDATE runtime SET
                heartbeat_at = ?,
                board_ok = ?,
                paused = ?,
                heater_on = ?,
                low_water = ?,
                high_water = ?,
                door_open = ?,
                dose_pulses = ?
            WHERE id = 1
            """,
            (
                utc_now().isoformat(),
                1 if board_ok else 0,
                1 if paused else 0,
                1 if heater_on else 0,
                1 if low_water else 0,
                1 if high_water else 0,
                1 if door_open else 0,
                int(dose_pulses),
            ),
        )

    def automaton_status(
        self, *, stale_after_s: float = AUTOMATON_STALE_S
    ) -> dict[str, object]:
        row = self._conn.execute(
            """
            SELECT heartbeat_at, board_ok, paused, heater_on, low_water,
                   high_water, door_open, dose_pulses
            FROM runtime WHERE id = 1
            """
        ).fetchone()
        heartbeat_at = str(row["heartbeat_at"] or "")
        online = False
        age_s: float | None = None
        if heartbeat_at:
            try:
                stamp = datetime.fromisoformat(heartbeat_at)
            except ValueError:
                stamp = None
            if stamp is not None:
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                age_s = max(0.0, (utc_now() - stamp).total_seconds())
                online = age_s <= stale_after_s
        settings = self.get_settings()
        dose_pulses = int(row["dose_pulses"])
        low_water = bool(row["low_water"])
        high_water = bool(row["high_water"])
        if low_water:
            tank = "empty"
        elif high_water:
            tank = "full"
        else:
            tank = "mid"
        return {
            "online": online,
            "heartbeat_at": heartbeat_at or None,
            "age_s": age_s,
            "board_ok": bool(row["board_ok"]) if online else False,
            "paused": bool(row["paused"]),
            "heater_on": bool(row["heater_on"]),
            "low_water": low_water,
            "high_water": high_water,
            "tank": tank,
            "door_open": bool(row["door_open"]),
            "dose_pulses": dose_pulses,
            "dose_left_litres": dose_pulses / settings.pulses_per_litre,
            "settings_applied": self.settings_applied(),
        }

    def set_settings(self, settings: Settings) -> None:
        settings.validate()
        self._conn.execute(
            """
            UPDATE settings SET
                pulses_per_litre = ?,
                dose_litres = ?,
                heat_on_c = ?,
                heat_off_c = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                settings.pulses_per_litre,
                settings.dose_litres,
                settings.heat_on_c,
                settings.heat_off_c,
                utc_now().isoformat(),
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

    def _user_from_row(self, row: sqlite3.Row) -> User:
        role = row["role"]
        if role not in ROLES:
            raise ValueError(f"invalid role: {role}")
        return User(id=int(row["id"]), username=str(row["username"]), role=role)

    def create_user(self, username: str, password: str, *, role: Role) -> User:
        name = username.strip()
        if not name:
            raise ValueError("username must not be empty")
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        cur = self._conn.execute(
            """
            INSERT INTO users (username, password_hash, role, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (name, hash_password(password), role, utc_now().isoformat()),
        )
        return User(id=int(cur.lastrowid), username=name, role=role)

    def list_users(self) -> list[User]:
        rows = self._conn.execute(
            "SELECT id, username, role FROM users ORDER BY username COLLATE NOCASE"
        ).fetchall()
        return [self._user_from_row(row) for row in rows]

    def get_user(self, user_id: int) -> User | None:
        row = self._conn.execute(
            "SELECT id, username, role FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return None if row is None else self._user_from_row(row)

    def get_user_by_username(self, username: str) -> User | None:
        row = self._conn.execute(
            "SELECT id, username, role FROM users WHERE username = ? COLLATE NOCASE",
            (username.strip(),),
        ).fetchone()
        return None if row is None else self._user_from_row(row)

    def authenticate(self, username: str, password: str) -> User | None:
        row = self._conn.execute(
            """
            SELECT id, username, role, password_hash
            FROM users WHERE username = ? COLLATE NOCASE
            """,
            (username.strip(),),
        ).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            return None
        return self._user_from_row(row)

    def _parse_ts(self, value: str) -> datetime | None:
        if not value:
            return None
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            return None
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp

    def _login_row(self, ip: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT ip, fail_count, last_fail_at, banned_until FROM login_guard WHERE ip = ?",
            (ip,),
        ).fetchone()

    def assert_login_allowed(self, ip: str) -> None:
        """Raise LoginBanned / LoginCooldown when the IP must not attempt login yet."""
        row = self._login_row(ip)
        if row is None:
            return
        now = utc_now()
        banned_until = self._parse_ts(str(row["banned_until"] or ""))
        if banned_until is not None and banned_until > now:
            raise LoginBanned(banned_until)
        last_fail = self._parse_ts(str(row["last_fail_at"] or ""))
        if last_fail is not None and int(row["fail_count"]) > 0:
            elapsed = (now - last_fail).total_seconds()
            if elapsed < LOGIN_RETRY_WAIT_S:
                raise LoginCooldown(int(LOGIN_RETRY_WAIT_S - elapsed) or 1)

    def register_login_failure(self, ip: str) -> dict[str, object]:
        """Record a failed login; ban the IP after enough failures."""
        now = utc_now()
        row = self._login_row(ip)
        previous_ban = None if row is None else self._parse_ts(str(row["banned_until"] or ""))
        if row is None or (previous_ban is not None and previous_ban <= now):
            fail_count = 1
        else:
            fail_count = int(row["fail_count"]) + 1
        banned_until = ""
        if fail_count >= LOGIN_BAN_AFTER_FAILURES:
            fail_count = LOGIN_BAN_AFTER_FAILURES
            banned_until = (now + timedelta(seconds=LOGIN_BAN_S)).isoformat()
        self._conn.execute(
            """
            INSERT INTO login_guard (ip, fail_count, last_fail_at, banned_until)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(ip) DO UPDATE SET
                fail_count = excluded.fail_count,
                last_fail_at = excluded.last_fail_at,
                banned_until = excluded.banned_until
            """,
            (ip, fail_count, now.isoformat(), banned_until),
        )
        return {
            "fail_count": fail_count,
            "banned": bool(banned_until),
            "banned_until": banned_until or None,
            "retry_after_s": LOGIN_RETRY_WAIT_S,
        }

    def clear_login_failures(self, ip: str) -> None:
        self._conn.execute("DELETE FROM login_guard WHERE ip = ?", (ip,))

    def list_banned_ips(self) -> list[dict[str, object]]:
        now = utc_now()
        rows = self._conn.execute(
            """
            SELECT ip, fail_count, last_fail_at, banned_until
            FROM login_guard
            WHERE banned_until != ''
            ORDER BY banned_until DESC
            """
        ).fetchall()
        banned: list[dict[str, object]] = []
        for row in rows:
            until = self._parse_ts(str(row["banned_until"] or ""))
            if until is None or until <= now:
                continue
            banned.append(
                {
                    "ip": str(row["ip"]),
                    "fail_count": int(row["fail_count"]),
                    "last_fail_at": str(row["last_fail_at"] or "") or None,
                    "banned_until": until.isoformat(),
                }
            )
        return banned

    def unban_ip(self, ip: str) -> bool:
        cur = self._conn.execute("DELETE FROM login_guard WHERE ip = ?", (ip,))
        return cur.rowcount > 0

    def set_user_password(self, user_id: int, password: str) -> None:
        if self.get_user(user_id) is None:
            raise ValueError("user not found")
        self._conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(password), user_id),
        )

    def set_user_role(self, user_id: int, role: Role) -> User:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        user = self.get_user(user_id)
        if user is None:
            raise ValueError("user not found")
        if user.role == "admin" and role != "admin":
            admins = self._conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role = 'admin'"
            ).fetchone()["n"]
            if int(admins) <= 1:
                raise ValueError("cannot demote the last admin")
        self._conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        updated = self.get_user(user_id)
        assert updated is not None
        return updated

    def delete_user(self, user_id: int) -> None:
        user = self.get_user(user_id)
        if user is None:
            raise ValueError("user not found")
        if user.role == "admin":
            admins = self._conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role = 'admin'"
            ).fetchone()["n"]
            if int(admins) <= 1:
                raise ValueError("cannot delete the last admin")
        self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def create_session(self, user_id: int, *, days: int = 14) -> str:
        token = secrets.token_urlsafe(32)
        expires = utc_now() + timedelta(days=days)
        self._conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user_id, expires.isoformat()),
        )
        return token

    def user_for_session(self, token: str | None) -> User | None:
        if not token:
            return None
        row = self._conn.execute(
            """
            SELECT u.id, u.username, u.role, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if row is None:
            return None
        expires = self._parse_ts(str(row["expires_at"] or ""))
        if expires is None or expires < utc_now():
            self._conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return self._user_from_row(row)

    def delete_session(self, token: str | None) -> None:
        if token:
            self._conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def recent_climate(self, limit: int = 48) -> list[dict[str, object]]:
        rows = self._conn.execute(
            """
            SELECT ts, temperature_c, humidity_rh
            FROM climate_log ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def recent_consumption(self, limit: int = 48) -> list[dict[str, object]]:
        rows = self._conn.execute(
            """
            SELECT hour, pulses FROM hourly_consumption
            ORDER BY hour DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def recent_doors(self, limit: int = 50) -> list[dict[str, object]]:
        rows = self._conn.execute(
            """
            SELECT ts, is_open FROM door_events
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
