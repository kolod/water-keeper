"""HD44780 20x4 LCD over a PCF8574(T) I2C backpack, with Cyrillic text.

Uses the common backpack wiring (RS, RW, E, backlight, D4..D7 on P0..P7).
Character mapping targets HD44780 modules with a Cyrillic ROM (the table used
by LiquidCrystalRus-style drivers). Ukrainian І/Ї/Є/Ґ are approximated onto
available glyphs.

Default address is ``0x27`` (often ``0x3F`` on some boards)::

    uv run lcd --bus 2 --text "Привіт, вода!"
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass

from smbus2 import SMBus

from water.daemon import require_daemon_stopped

DEFAULT_ADDRESS = 0x27
COLS = 20
ROWS = 4

# PCF8574 bit assignment used by most I2C LCD backpacks.
_RS = 0x01
_RW = 0x02
_E = 0x04
_BL = 0x08
_DATA_SHIFT = 4

# 20x4 DDRAM start offsets.
_ROW_OFFSETS = (0x00, 0x40, 0x14, 0x54)

# Cyrillic ROM codes (uppercase / lowercase), LiquidCrystalRus-compatible.
_CYRILLIC = {
    "А": 0x41,
    "Б": 0xA0,
    "В": 0x42,
    "Г": 0xA1,
    "Д": 0xE0,
    "Е": 0x45,
    "Ё": 0xA2,
    "Ж": 0xA3,
    "З": 0xA4,
    "И": 0xA5,
    "Й": 0xA6,
    "К": 0x4B,
    "Л": 0xA7,
    "М": 0x4D,
    "Н": 0x48,
    "О": 0x4F,
    "П": 0xA8,
    "Р": 0x50,
    "С": 0x43,
    "Т": 0x54,
    "У": 0xA9,
    "Ф": 0xAA,
    "Х": 0x58,
    "Ц": 0xE1,
    "Ч": 0xAB,
    "Ш": 0xAC,
    "Щ": 0xE2,
    "Ъ": 0xAD,
    "Ы": 0xAE,
    "Ь": 0x62,
    "Э": 0xAF,
    "Ю": 0xB0,
    "Я": 0xB1,
    "а": 0x61,
    "б": 0xB2,
    "в": 0xB3,
    "г": 0xB4,
    "д": 0xE3,
    "е": 0x65,
    "ё": 0xB5,
    "ж": 0xB6,
    "з": 0xB7,
    "и": 0xB8,
    "й": 0xB9,
    "к": 0xBA,
    "л": 0xBB,
    "м": 0xBC,
    "н": 0xBD,
    "о": 0x6F,
    "п": 0xBE,
    "р": 0x70,
    "с": 0x63,
    "т": 0xBF,
    "у": 0x79,
    "ф": 0xE4,
    "х": 0x78,
    "ц": 0xE5,
    "ч": 0xC0,
    "ш": 0xC1,
    "щ": 0xE6,
    "ъ": 0xC2,
    "ы": 0xC3,
    "ь": 0xC4,
    "э": 0xC5,
    "ю": 0xC6,
    "я": 0xC7,
    # Ukrainian letters mapped onto the closest ROM glyphs.
    "Є": 0xAF,
    "є": 0xC5,
    "І": 0x49,
    "і": 0x69,
    "Ї": 0x49,
    "ї": 0x69,
    "Ґ": 0xA1,
    "ґ": 0xB4,
}


class LcdError(RuntimeError):
    """The LCD backpack did not accept an I2C write."""


def encode_text(text: str) -> bytes:
    """Encode Unicode text for a Cyrillic HD44780 character ROM."""
    out = bytearray()
    for char in text:
        if char in _CYRILLIC:
            out.append(_CYRILLIC[char])
        elif 0x20 <= ord(char) <= 0x7E:
            out.append(ord(char))
        elif char == "°":
            out.append(0xDF)
        else:
            out.append(ord("?"))
    return bytes(out)


def fit_line(text: str, width: int = COLS) -> str:
    """Pad or truncate a string to exactly ``width`` display cells."""
    if len(text) < width:
        return text + " " * (width - len(text))
    return text[:width]


def center_line(text: str, width: int = COLS) -> str:
    """Center ``text`` in a fixed-width LCD row."""
    text = text[:width]
    pad = width - len(text)
    left = pad // 2
    return (" " * left) + text + (" " * (pad - left))


@dataclass
class LcdScreen:
    """Cached 20x4 screen contents."""

    lines: tuple[str, str, str, str] = ("", "", "", "")

    def as_tuple(self) -> tuple[str, str, str, str]:
        return self.lines


class Hd44780:
    """4-bit HD44780 driver through a PCF8574(T) I2C expander."""

    def __init__(
        self,
        bus: SMBus,
        address: int = DEFAULT_ADDRESS,
        *,
        cols: int = COLS,
        rows: int = ROWS,
    ) -> None:
        if rows != 4 or cols != 20:
            raise ValueError("this driver is fixed to 20x4")
        self.bus = bus
        self.address = address
        self.cols = cols
        self.rows = rows
        self._backlight = _BL
        self._last: tuple[str, ...] | None = None

    def _write_pcf(self, value: int) -> None:
        try:
            self.bus.write_byte(self.address, value | self._backlight)
        except OSError as exc:
            raise LcdError(f"LCD write to 0x{self.address:02x} failed") from exc

    def _pulse(self, value: int) -> None:
        self._write_pcf(value | _E)
        time.sleep(0.0005)
        self._write_pcf(value & ~_E)
        time.sleep(0.0001)

    def _write4(self, nibble: int, mode: int = 0) -> None:
        data = ((nibble & 0x0F) << _DATA_SHIFT) | mode
        self._pulse(data)

    def _send(self, byte: int, mode: int = 0) -> None:
        self._write4((byte >> 4) & 0x0F, mode)
        self._write4(byte & 0x0F, mode)

    def command(self, value: int) -> None:
        self._send(value, 0)
        if value <= 0x03:
            time.sleep(0.005)
        else:
            time.sleep(0.0001)

    def write_byte(self, value: int) -> None:
        self._send(value, _RS)

    def backlight(self, on: bool = True) -> None:
        self._backlight = _BL if on else 0
        self._write_pcf(0)

    def clear(self) -> None:
        self.command(0x01)
        self._last = None

    def home(self) -> None:
        self.command(0x02)

    def set_cursor(self, col: int, row: int) -> None:
        if not 0 <= col < self.cols or not 0 <= row < self.rows:
            raise ValueError("cursor out of range")
        self.command(0x80 | (_ROW_OFFSETS[row] + col))

    def write_text(self, text: str) -> None:
        for byte in encode_text(text):
            self.write_byte(byte)

    def print_line(self, row: int, text: str) -> None:
        self.set_cursor(0, row)
        self.write_text(fit_line(text, self.cols))

    def show(self, lines: tuple[str, str, str, str] | list[str]) -> None:
        """Rewrite all four rows every time (full-screen refresh)."""
        normalized = tuple(fit_line(line, self.cols) for line in lines)
        if len(normalized) != self.rows:
            raise ValueError(f"expected {self.rows} lines")
        for row, line in enumerate(normalized):
            self.set_cursor(0, row)
            self.write_text(line)
        self._last = normalized

    def init(self) -> None:
        """Run the HD44780 power-on 4-bit initialization sequence."""
        time.sleep(0.05)
        self._write4(0x03)
        time.sleep(0.005)
        self._write4(0x03)
        time.sleep(0.001)
        self._write4(0x03)
        time.sleep(0.001)
        self._write4(0x02)  # 4-bit
        self.command(0x28)  # 4-bit, 2-line style, 5x8
        self.command(0x0C)  # display on, cursor off
        self.command(0x06)  # entry mode
        self.clear()
        self.backlight(True)


def build_user_screen(
    *,
    paused: bool,
    low_water: bool,
    dose_left_litres: float,
    dose_set_litres: float,
) -> tuple[str, str, str, str]:
    """Compose a customer-facing 20x4 screen (no service diagnostics)."""
    if low_water:
        return (
            center_line(""),
            center_line("НЕМАЄ ВОДИ"),
            center_line("Чекайте наповнення"),
            center_line(""),
        )
    if paused:
        return (
            center_line(""),
            center_line("ПАУЗА"),
            center_line("Натисніть ПУСК"),
            center_line(""),
        )
    if dose_left_litres > 0:
        return (
            center_line(""),
            center_line("ВИДАЧА ВОДИ"),
            center_line(f"{dose_left_litres:.2f} л"),
            center_line(""),
        )
    return (
        center_line(""),
        center_line("ГОТОВО"),
        center_line("Натисніть ПУСК"),
        center_line(f"Доза {dose_set_litres:.2f} л"),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Write text to the HD44780 LCD over I2C.")
    parser.add_argument("--bus", type=int, required=True, help="Linux I2C bus number")
    parser.add_argument("--addr", type=lambda value: int(value, 0), default=DEFAULT_ADDRESS)
    parser.add_argument("--text", action="append", default=[], help="line of text (repeat up to 4)")
    parser.add_argument("--clear", action="store_true", help="clear the display and exit")
    parser.add_argument("--off", action="store_true", help="turn backlight off")
    args = parser.parse_args(argv)
    require_daemon_stopped()

    try:
        with SMBus(args.bus) as bus:
            lcd = Hd44780(bus, args.addr)
            lcd.init()
            if args.off:
                lcd.backlight(False)
                return
            if args.clear:
                lcd.clear()
                return
            lines = list(args.text)
            if not lines:
                lines = [
                    "АВТОМАТ ВОДИ",
                    "HD44780 20x4",
                    "Кирилиця OK",
                    "PCF8574T I2C",
                ]
            while len(lines) < 4:
                lines.append("")
            lcd.show(tuple(lines[:4]))
    except (LcdError, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
