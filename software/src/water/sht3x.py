"""Poll a Sensirion SHT3x temperature and humidity sensor over I2C.

Default 7-bit address is ``0x44`` (ADDR pin low); ``0x45`` when ADDR is high.
Single-shot measurements avoid I2C clock stretching so Linux SMBus hosts work
reliably::

    uv run sht3x --bus 2
    uv run sht3x --bus 2 --addr 0x45 --repeat medium --poll 1
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from enum import Enum

from smbus2 import SMBus, i2c_msg

from water.daemon import require_daemon_stopped

DEFAULT_ADDRESS = 0x44

CMD_SOFT_RESET = 0x30A2
CMD_BREAK = 0x3093
CMD_HEATER_ENABLE = 0x306D
CMD_HEATER_DISABLE = 0x3066
CMD_READ_STATUS = 0xF32D
CMD_CLEAR_STATUS = 0x3041

# Single-shot, no clock stretching.
_SINGLE_SHOT = {
    "high": (0x2400, 0.016),
    "medium": (0x240B, 0.007),
    "low": (0x2416, 0.005),
}


class Sht3xError(RuntimeError):
    """The SHT3x did not complete the requested transfer."""


class Repeatability(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class Measurement:
    """One temperature / relative-humidity sample."""

    temperature_c: float
    humidity_rh: float
    raw_temperature: int
    raw_humidity: int

    def __str__(self) -> str:
        return f"{self.temperature_c:.2f} °C, {self.humidity_rh:.2f} %RH"


def crc8(data: bytes | bytearray) -> int:
    """CRC-8 used by SHT3x (poly 0x31, init 0xFF)."""
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def _write_command(bus: SMBus, address: int, command: int) -> None:
    payload = bytes([(command >> 8) & 0xFF, command & 0xFF])
    bus.i2c_rdwr(i2c_msg.write(address, payload))


def _read(bus: SMBus, address: int, count: int) -> bytes:
    msg = i2c_msg.read(address, count)
    bus.i2c_rdwr(msg)
    return bytes(msg)


def soft_reset(bus: SMBus, address: int = DEFAULT_ADDRESS) -> None:
    """Reset the sensor. Wait at least 1.5 ms before the next command."""
    _write_command(bus, address, CMD_SOFT_RESET)
    time.sleep(0.002)


def break_command(bus: SMBus, address: int = DEFAULT_ADDRESS) -> None:
    """Stop periodic measurement mode, if it was running."""
    _write_command(bus, address, CMD_BREAK)
    time.sleep(0.001)


def set_heater(bus: SMBus, enabled: bool, address: int = DEFAULT_ADDRESS) -> None:
    """Enable or disable the on-chip heater."""
    _write_command(bus, address, CMD_HEATER_ENABLE if enabled else CMD_HEATER_DISABLE)


def read_status(bus: SMBus, address: int = DEFAULT_ADDRESS) -> int:
    """Return the 16-bit status register."""
    _write_command(bus, address, CMD_READ_STATUS)
    raw = _read(bus, address, 3)
    if crc8(raw[:2]) != raw[2]:
        raise Sht3xError(f"status CRC mismatch: {raw.hex()}")
    return (raw[0] << 8) | raw[1]


def clear_status(bus: SMBus, address: int = DEFAULT_ADDRESS) -> None:
    _write_command(bus, address, CMD_CLEAR_STATUS)


def _decode_measurement(raw: bytes) -> Measurement:
    if len(raw) != 6:
        raise Sht3xError("measurement reply is incomplete")
    if crc8(raw[0:2]) != raw[2]:
        raise Sht3xError(f"temperature CRC mismatch: {raw.hex()}")
    if crc8(raw[3:5]) != raw[5]:
        raise Sht3xError(f"humidity CRC mismatch: {raw.hex()}")

    raw_t = (raw[0] << 8) | raw[1]
    raw_h = (raw[3] << 8) | raw[4]
    temperature_c = -45.0 + 175.0 * raw_t / 65535.0
    humidity_rh = 100.0 * raw_h / 65535.0
    humidity_rh = min(100.0, max(0.0, humidity_rh))
    return Measurement(
        temperature_c=temperature_c,
        humidity_rh=humidity_rh,
        raw_temperature=raw_t,
        raw_humidity=raw_h,
    )


def measure(
    bus: SMBus,
    address: int = DEFAULT_ADDRESS,
    *,
    repeatability: Repeatability | str = Repeatability.HIGH,
) -> Measurement:
    """Take one single-shot measurement without clock stretching."""
    name = Repeatability(repeatability).value
    command, wait_s = _SINGLE_SHOT[name]
    _write_command(bus, address, command)
    time.sleep(wait_s)
    return _decode_measurement(_read(bus, address, 6))


def read(
    bus: int,
    address: int = DEFAULT_ADDRESS,
    *,
    repeatability: Repeatability | str = Repeatability.HIGH,
) -> Measurement:
    """Open ``/dev/i2c-<bus>`` and return one measurement."""
    with SMBus(bus) as i2c:
        return measure(i2c, address, repeatability=repeatability)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Read an SHT3x humidity sensor over I2C.")
    parser.add_argument("--bus", type=int, required=True, help="Linux I2C bus number")
    parser.add_argument("--addr", type=lambda value: int(value, 0), default=DEFAULT_ADDRESS)
    parser.add_argument(
        "--repeat",
        choices=[item.value for item in Repeatability],
        default=Repeatability.HIGH.value,
        help="single-shot repeatability",
    )
    parser.add_argument(
        "--poll",
        type=float,
        metavar="SECONDS",
        help="repeat measurements every SECONDS until interrupted",
    )
    parser.add_argument("--reset", action="store_true", help="soft-reset before measuring")
    parser.add_argument("--status", action="store_true", help="print the status register")
    args = parser.parse_args(argv)
    require_daemon_stopped()

    try:
        with SMBus(args.bus) as i2c:
            if args.reset:
                soft_reset(i2c, args.addr)
            if args.status:
                print(f"status=0x{read_status(i2c, args.addr):04x}")
            while True:
                sample = measure(i2c, args.addr, repeatability=args.repeat)
                print(sample)
                if args.poll is None:
                    break
                time.sleep(args.poll)
    except (Sht3xError, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main(sys.argv[1:])
