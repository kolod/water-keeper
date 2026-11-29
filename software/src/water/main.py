"""Automaton control loop for the water-keeper machine.

Polls the AVR board ten times per second and the SHT3x once per minute.
Start (PD0) begins a dose from SQLite settings; Pause (PD1) cancels the
current dose and blocks new starts until Start is pressed again. PB7 pipe
heating follows temperature hysteresis from the climate sensor. Status is
shown on a 20x4 HD44780 LCD (PCF8574T) with Cyrillic text.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from smbus2 import SMBus

from water.board import (
    APP_ADDRESS,
    OUT_HEATER,
    BoardError,
    Status,
    cancel_dispense,
    dispense,
    read_status,
    set_outputs,
)
from water.daemon import require_daemon_stopped
from water.db import Database
from water.lcd import DEFAULT_ADDRESS as LCD_ADDRESS
from water.lcd import Hd44780, LcdError, build_user_screen
from water.sht3x import DEFAULT_ADDRESS as SHT3X_ADDRESS
from water.sht3x import Sht3xError, measure

log = logging.getLogger("water.main")

BOARD_HZ = 10.0
CLIMATE_PERIOD_S = 60.0
LCD_PERIOD_S = 0.5
LCD_REINIT_PERIOD_S = 60.0
SETTINGS_POLL_S = 1.0
HEARTBEAT_PERIOD_S = 1.0
DEFAULT_DB = Path("water.db")


def heater_should_run(
    temperature_c: float | None,
    heat_on_c: float,
    heat_off_c: float,
    currently_on: bool,
) -> bool:
    """Return the next heater state using on/off hysteresis."""
    if temperature_c is None:
        return currently_on
    if currently_on:
        return temperature_c < heat_off_c
    return temperature_c <= heat_on_c


class Automaton:
    """Host-side state machine driving the board, sensor, and LCD."""

    def __init__(
        self,
        bus: SMBus,
        db: Database,
        *,
        board_addr: int = APP_ADDRESS,
        sht_addr: int = SHT3X_ADDRESS,
        lcd: Hd44780 | None = None,
    ) -> None:
        self.bus = bus
        self.db = db
        self.board_addr = board_addr
        self.sht_addr = sht_addr
        self.lcd = lcd
        self.paused = False
        self.heater_on = False
        self._start_prev = False
        self._pause_prev = False
        self._door_prev: bool | None = None
        self._dose_prev: int | None = None
        self._last_temperature_c: float | None = None
        self._last_humidity_rh: float | None = None
        self._next_climate = 0.0
        self._next_lcd = 0.0
        self._next_lcd_reinit = 0.0
        self._next_settings = 0.0
        self._next_heartbeat = 0.0
        self._last_status: Status | None = None
        self._settings = db.get_settings()
        self._settings_updated_at = db.settings_updated_at()
        self.db.mark_settings_applied()

    def reload_settings(self) -> None:
        self._settings = self.db.get_settings()
        self._settings_updated_at = self.db.settings_updated_at()
        self.db.mark_settings_applied()

    def _poll_settings(self, now: float) -> None:
        if now < self._next_settings:
            return
        self._next_settings = now + SETTINGS_POLL_S
        updated_at = self.db.settings_updated_at()
        if updated_at == self._settings_updated_at:
            return
        self.reload_settings()
        log.info(
            "settings reloaded (%s): dose=%.3f L, heat=%.1f/%.1f C, ppl=%s",
            self._settings_updated_at,
            self._settings.dose_litres,
            self._settings.heat_on_c,
            self._settings.heat_off_c,
            self._settings.pulses_per_litre,
        )

    def _heartbeat(self, now: float, *, board_ok: bool, status: Status | None) -> None:
        if now < self._next_heartbeat:
            return
        self._next_heartbeat = now + HEARTBEAT_PERIOD_S
        dose = 0 if status is None else status.dose
        low_water = False if status is None else status.low_water
        high_water = False if status is None else status.high_water
        door_open = False if status is None else (not status.door_closed)
        self.db.touch_automaton(
            board_ok=board_ok,
            paused=self.paused,
            heater_on=self.heater_on,
            low_water=low_water,
            high_water=high_water,
            door_open=door_open,
            dose_pulses=dose,
        )

    def _rising(self, pressed: bool, previous: bool) -> bool:
        return pressed and not previous

    def _track_water(self, status: Status) -> None:
        if self._dose_prev is not None and status.dose < self._dose_prev:
            self.db.add_water_pulses(self._dose_prev - status.dose)
        self._dose_prev = status.dose

    def _track_door(self, status: Status) -> None:
        closed = status.door_closed
        is_open = not closed
        if self._door_prev is None:
            self._door_prev = is_open
            return
        if is_open != self._door_prev:
            self.db.log_door(is_open)
            log.info("door %s", "opened" if is_open else "closed")
            self._door_prev = is_open

    def _apply_heater(self) -> None:
        want = heater_should_run(
            self._last_temperature_c,
            self._settings.heat_on_c,
            self._settings.heat_off_c,
            self.heater_on,
        )
        if want == self.heater_on:
            return
        set_outputs(
            self.bus,
            OUT_HEATER,
            OUT_HEATER if want else 0,
            self.board_addr,
        )
        self.heater_on = want
        log.info("pipe heater %s", "on" if want else "off")

    def _poll_climate(self, now: float) -> None:
        if now < self._next_climate:
            return
        self._next_climate = now + CLIMATE_PERIOD_S
        try:
            sample = measure(self.bus, self.sht_addr)
        except (Sht3xError, OSError) as exc:
            log.warning("climate read failed: %s", exc)
            return
        self._last_temperature_c = sample.temperature_c
        self._last_humidity_rh = sample.humidity_rh
        self.db.log_climate(sample.temperature_c, sample.humidity_rh)
        log.info("climate %s", sample)
        self._apply_heater()

    def _update_lcd(self, status: Status, now: float) -> None:
        if self.lcd is None or now < self._next_lcd:
            return
        self._next_lcd = now + LCD_PERIOD_S
        ppl = self._settings.pulses_per_litre
        lines = build_user_screen(
            paused=self.paused,
            low_water=status.low_water,
            dose_left_litres=status.dose / ppl,
            dose_set_litres=self._settings.dose_litres,
        )
        try:
            if now >= self._next_lcd_reinit:
                self.lcd.init()
                self._next_lcd_reinit = now + LCD_REINIT_PERIOD_S
            self.lcd.show(lines)
        except (LcdError, OSError) as exc:
            log.warning("LCD update failed: %s", exc)

    def _handle_buttons(self, status: Status) -> None:
        start = status.start_pressed
        pause = status.pause_pressed

        if self._rising(pause, self._pause_prev):
            self.paused = True
            if status.dose > 0:
                cancel_dispense(self.bus, self.board_addr)
                self._dose_prev = 0
            log.info("paused")

        if self._rising(start, self._start_prev):
            self.reload_settings()
            if self.paused:
                self.paused = False
                log.info("resumed")
            if status.dose == 0 and not status.low_water:
                portion = self._settings.dose_pulses
                dispense(self.bus, portion, time_ms=0, address=self.board_addr)
                log.info(
                    "dispense %s pulses (%.3f L)",
                    portion,
                    self._settings.dose_litres,
                )
            elif status.low_water:
                log.warning("start ignored: low water")

        self._start_prev = start
        self._pause_prev = pause

    def step(self, now: float | None = None) -> Status:
        moment = time.monotonic() if now is None else now
        self._poll_settings(moment)
        status = read_status(self.bus, self.board_addr)
        self._last_status = status
        self._track_water(status)
        self._track_door(status)
        self._handle_buttons(status)
        self._poll_climate(moment)
        if self._last_temperature_c is not None:
            self._apply_heater()
        self._update_lcd(status, moment)
        self._heartbeat(moment, board_ok=True, status=status)
        return status

    def run(self) -> None:
        period = 1.0 / BOARD_HZ
        now = time.monotonic()
        self._next_climate = now
        self._next_lcd = now
        self._next_lcd_reinit = now
        self._next_settings = now
        self._next_heartbeat = now
        if self.lcd is not None:
            try:
                self.lcd.init()
                self._next_lcd_reinit = now + LCD_REINIT_PERIOD_S
            except (LcdError, OSError) as exc:
                log.warning("LCD init failed: %s", exc)
                self.lcd = None
        log.info(
            "automaton running (board 0x%02x, sht3x 0x%02x, lcd %s, db %s)",
            self.board_addr,
            self.sht_addr,
            f"0x{self.lcd.address:02x}" if self.lcd else "off",
            self.db.path,
        )
        while True:
            started = time.monotonic()
            try:
                self.step(started)
            except (BoardError, OSError) as exc:
                log.error("board poll failed: %s", exc)
                self._heartbeat(
                    started,
                    board_ok=False,
                    status=self._last_status,
                )
            delay = period - (time.monotonic() - started)
            if delay > 0:
                time.sleep(delay)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the water-keeper automaton.")
    parser.add_argument("--bus", type=int, required=True, help="Linux I2C bus number")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite database path")
    parser.add_argument("--addr", type=lambda value: int(value, 0), default=APP_ADDRESS)
    parser.add_argument(
        "--sht-addr",
        type=lambda value: int(value, 0),
        default=SHT3X_ADDRESS,
        help="SHT3x 7-bit address",
    )
    parser.add_argument(
        "--lcd-addr",
        type=lambda value: int(value, 0),
        default=LCD_ADDRESS,
        help="PCF8574 LCD backpack address",
    )
    parser.add_argument("--no-lcd", action="store_true", help="disable the HD44780 display")
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="debug logging",
    )
    args = parser.parse_args(argv)
    require_daemon_stopped()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    with Database(args.db) as db, SMBus(args.bus) as bus:
        lcd = None if args.no_lcd else Hd44780(bus, args.lcd_addr)
        automaton = Automaton(
            bus,
            db,
            board_addr=args.addr,
            sht_addr=args.sht_addr,
            lcd=lcd,
        )
        try:
            automaton.run()
        except KeyboardInterrupt:
            raise SystemExit(130) from None


if __name__ == "__main__":
    main(sys.argv[1:])
