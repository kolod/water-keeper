from pathlib import Path

import pytest

from water.db import Database, verify_password
from water.main import heater_should_run


def test_settings_roundtrip(tmp_path: Path) -> None:
    db = Database(tmp_path / "water.db")
    initial_updated_at = db.settings_updated_at()
    assert initial_updated_at
    assert db.settings_applied()
    updated = db.update_settings(
        pulses_per_litre=500,
        dose_litres=0.5,
        heat_on_c=3.0,
        heat_off_c=6.0,
    )
    assert updated.dose_pulses == 250
    assert db.get_settings() == updated
    assert db.settings_updated_at() != initial_updated_at
    assert not db.settings_applied()
    view = db.settings_view()
    assert view["applied"] is False
    db.mark_settings_applied()
    assert db.settings_applied()
    after_first = db.settings_updated_at()
    db.update_settings(dose_litres=1.0)
    assert db.settings_updated_at() != after_first
    assert not db.settings_applied()
    db.close()


def test_automaton_heartbeat_status(tmp_path: Path) -> None:
    db = Database(tmp_path / "water.db")
    status = db.automaton_status()
    assert status["online"] is False
    assert status["heartbeat_at"] is None

    db.touch_automaton(
        board_ok=True,
        paused=True,
        heater_on=False,
        low_water=False,
        door_open=True,
        dose_pulses=225,
    )
    status = db.automaton_status()
    assert status["online"] is True
    assert status["board_ok"] is True
    assert status["paused"] is True
    assert status["door_open"] is True
    assert status["dose_pulses"] == 225
    assert status["dose_left_litres"] == 0.5
    assert status["settings_applied"] is True
    db.close()


def test_heat_off_must_exceed_heat_on(tmp_path: Path) -> None:
    db = Database(tmp_path / "water.db")
    with pytest.raises(ValueError, match="heat_off_c"):
        db.update_settings(heat_on_c=10.0, heat_off_c=9.0)
    db.close()


def test_water_totals_and_hourly_log(tmp_path: Path) -> None:
    db = Database(tmp_path / "water.db")
    db.add_water_pulses(450)
    db.add_water_pulses(450)
    assert db.total_water_pulses() == 900
    rows = db._conn.execute("SELECT pulses FROM hourly_consumption").fetchall()
    assert len(rows) == 1
    assert rows[0]["pulses"] == 900
    db.close()


def test_door_and_climate_log(tmp_path: Path) -> None:
    db = Database(tmp_path / "water.db")
    db.log_door(True)
    db.log_door(False)
    db.log_climate(21.5, 40.0)
    doors = db._conn.execute("SELECT is_open FROM door_events ORDER BY id").fetchall()
    assert [row["is_open"] for row in doors] == [1, 0]
    climate = db._conn.execute(
        "SELECT temperature_c, humidity_rh FROM climate_log"
    ).fetchone()
    assert climate["temperature_c"] == 21.5
    assert climate["humidity_rh"] == 40.0
    db.close()


def test_heater_hysteresis() -> None:
    assert heater_should_run(4.0, 5.0, 8.0, currently_on=False) is True
    assert heater_should_run(6.0, 5.0, 8.0, currently_on=False) is False
    assert heater_should_run(7.9, 5.0, 8.0, currently_on=True) is True
    assert heater_should_run(8.0, 5.0, 8.0, currently_on=True) is False
    assert heater_should_run(None, 5.0, 8.0, currently_on=True) is True


def test_default_admin_and_roles(tmp_path: Path) -> None:
    db = Database(tmp_path / "water.db")
    admin = db.authenticate("admin", "admin")
    assert admin is not None
    assert admin.role == "admin"
    assert admin.can_manage_users()

    service = db.create_user("tech", "secret", role="service")
    assert service.can_edit_settings()
    assert not service.can_manage_users()

    viewer = db.create_user("viewer", "secret", role="user")
    assert not viewer.can_edit_settings()

    token = db.create_session(admin.id)
    session_user = db.user_for_session(token)
    assert session_user is not None
    assert session_user.username == "admin"
    db.delete_session(token)
    assert db.user_for_session(token) is None
    db.close()


def test_password_hash_roundtrip() -> None:
    from water.db import hash_password

    hashed = hash_password("secret")
    assert verify_password("secret", hashed)
    assert not verify_password("wrong", hashed)
