"""Talk to the water-keeper application over I2C.

The MCU application is an I2C slave (default address 0x37). Call the helpers
from Python, or run the ``board`` command::

    uv run board --bus 2 status
    uv run board --bus 2 dispense --litres 1 --timeout-ms 30000
    uv run board --bus 2 bootloader
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass

from smbus2 import SMBus, i2c_msg

from water.daemon import require_daemon_stopped

APP_ADDRESS = 0x37
BOOT_ADDRESS = 0x32

CMD_BOOTLOADER = 0x01
CMD_STATUS = 0x02
CMD_SET_OUTPUTS = 0x03
CMD_DISPENSE = 0x04
CMD_CANCEL = 0x05

PULSES_PER_LITRE = 450
PORTION_MAX_PULSES = 6 * PULSES_PER_LITRE

# PIND bits (active-low level sensors where noted).
IN_START = 1 << 0
IN_STOP = 1 << 1
IN_METER = 1 << 2
IN_LOW = 1 << 4
IN_HIGH = 1 << 5
IN_DOOR = 1 << 6

# PORTB bits. PB1/PB5/PB6 are driven by the firmware control loop.
OUT_RESERVED_0 = 1 << 0
OUT_PORTION_PUMP = 1 << 1
OUT_RESERVED_2 = 1 << 2
OUT_RESERVED_3 = 1 << 3
OUT_RESERVED_4 = 1 << 4
OUT_VALVE = 1 << 5
OUT_TANK_PUMP = 1 << 6
OUT_HEATER = 1 << 7  # pipe heating, host-controlled
OUT_HOST_MASK = (
    OUT_RESERVED_0 | OUT_RESERVED_2 | OUT_RESERVED_3 | OUT_RESERVED_4 | OUT_HEATER
)
OUT_RESERVED_MASK = OUT_HOST_MASK  # backwards-compatible alias


class BoardError(RuntimeError):
    """The application could not complete the requested command."""


@dataclass(frozen=True)
class Status:
    """Snapshot returned by the STATUS command."""

    inputs: int
    outputs: int
    dose: int

    @property
    def start_pressed(self) -> bool:
        return (self.inputs & IN_START) == 0

    @property
    def stop_pressed(self) -> bool:
        """PD1 pause/stop button (active low)."""
        return (self.inputs & IN_STOP) == 0

    @property
    def pause_pressed(self) -> bool:
        return self.stop_pressed

    @property
    def meter(self) -> bool:
        return (self.inputs & IN_METER) != 0

    @property
    def low_water(self) -> bool:
        """True when the low-level sensor blocks dispense (`PD4 == 0`)."""
        return (self.inputs & IN_LOW) == 0

    @property
    def high_water(self) -> bool:
        """True when the tank is at high level (`PD5 == 0`)."""
        return (self.inputs & IN_HIGH) == 0

    @property
    def door_closed(self) -> bool:
        return (self.inputs & IN_DOOR) == 0

    @property
    def portion_pump(self) -> bool:
        return (self.outputs & OUT_PORTION_PUMP) != 0

    @property
    def valve(self) -> bool:
        return (self.outputs & OUT_VALVE) != 0

    @property
    def tank_pump(self) -> bool:
        return (self.outputs & OUT_TANK_PUMP) != 0

    @property
    def heater(self) -> bool:
        return (self.outputs & OUT_HEATER) != 0

    @property
    def dose_litres(self) -> float:
        return self.dose / PULSES_PER_LITRE

    def __str__(self) -> str:
        flags = []
        if self.low_water:
            flags.append("low-water")
        if self.high_water:
            flags.append("high-water")
        if self.portion_pump:
            flags.append("portion-pump")
        if self.valve:
            flags.append("valve")
        if self.tank_pump:
            flags.append("tank-pump")
        if self.heater:
            flags.append("heater")
        flag_text = ", ".join(flags) if flags else "idle"
        return (
            f"inputs=0x{self.inputs:02x} outputs=0x{self.outputs:02x} "
            f"dose={self.dose} ({self.dose_litres:.3f} L) [{flag_text}]"
        )


def crc8(data: bytes | bytearray) -> int:
    """CRC-8/SMBUS (poly 0x07, init 0x00), matching the application firmware."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x07) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def litres_to_pulses(litres: float) -> int:
    """Convert litres to water-meter pulses (rounded to nearest pulse)."""
    if litres < 0:
        raise ValueError("litres must be non-negative")
    return int(round(litres * PULSES_PER_LITRE))


def pulses_to_litres(pulses: int) -> float:
    return pulses / PULSES_PER_LITRE


def _write(bus: SMBus, address: int, payload: bytes) -> None:
    bus.i2c_rdwr(i2c_msg.write(address, payload))


def _read(bus: SMBus, address: int, count: int) -> bytes:
    msg = i2c_msg.read(address, count)
    bus.i2c_rdwr(msg)
    return bytes(msg)


def _command(bus: SMBus, address: int, payload: bytes) -> None:
    frame = bytes(payload) + bytes([crc8(payload)])
    _write(bus, address, frame)


def enter_bootloader(bus: SMBus, address: int = APP_ADDRESS) -> None:
    """Ask the application to jump to the I2C bootloader at 0x32."""
    _command(bus, address, bytes([CMD_BOOTLOADER]))


def read_status(bus: SMBus, address: int = APP_ADDRESS) -> Status:
    """Read discrete I/O and the remaining dose counter."""
    _command(bus, address, bytes([CMD_STATUS]))
    time.sleep(0.001)
    raw = _read(bus, address, 5)
    if len(raw) != 5:
        raise BoardError("status reply is incomplete")
    if crc8(raw[:4]) != raw[4]:
        raise BoardError(f"status CRC mismatch: {raw.hex()}")
    return Status(
        inputs=raw[0],
        outputs=raw[1],
        dose=raw[2] | (raw[3] << 8),
    )


def set_outputs(
    bus: SMBus,
    mask: int,
    state: int,
    address: int = APP_ADDRESS,
) -> None:
    """Update reserved discrete outputs under ``mask``.

    Firmware ignores auto-driven bits (portion pump, valve, tank pump).
    """
    if not 0 <= mask <= 0xFF or not 0 <= state <= 0xFF:
        raise ValueError("mask and state must be 0..255")
    _command(bus, address, bytes([CMD_SET_OUTPUTS, mask & 0xFF, state & 0xFF]))


def cancel_dispense(bus: SMBus, address: int = APP_ADDRESS) -> None:
    """Stop portion delivery and clear the remaining dose."""
    _command(bus, address, bytes([CMD_CANCEL]))


def dispense(
    bus: SMBus,
    portion: int,
    time_ms: int = 0,
    address: int = APP_ADDRESS,
) -> None:
    """Add ``portion`` pulses to the dose, with optional ``time_ms`` limit.

    ``time_ms == 0`` means no timeout. The firmware clamps each request to
    :data:`PORTION_MAX_PULSES`.
    """
    if not 0 <= portion <= 0xFFFF:
        raise ValueError("portion must be 0..65535 pulses")
    if not 0 <= time_ms <= 0xFFFF:
        raise ValueError("time_ms must be 0..65535")
    payload = bytes(
        [
            CMD_DISPENSE,
            portion & 0xFF,
            (portion >> 8) & 0xFF,
            time_ms & 0xFF,
            (time_ms >> 8) & 0xFF,
        ]
    )
    _command(bus, address, payload)


def dispense_litres(
    bus: SMBus,
    litres: float,
    time_ms: int = 0,
    address: int = APP_ADDRESS,
) -> int:
    """Dispense ``litres`` of water. Returns the pulse count that was sent."""
    portion = litres_to_pulses(litres)
    dispense(bus, portion, time_ms=time_ms, address=address)
    return portion


def status(bus: int, address: int = APP_ADDRESS) -> Status:
    """Open ``/dev/i2c-<bus>`` and read application status."""
    with SMBus(bus) as i2c:
        return read_status(i2c, address)


def bootloader(bus: int, address: int = APP_ADDRESS) -> None:
    """Open ``/dev/i2c-<bus>`` and jump the application into the bootloader."""
    with SMBus(bus) as i2c:
        enter_bootloader(i2c, address)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Control the water-keeper board over I2C.")
    parser.add_argument("--bus", type=int, required=True, help="Linux I2C bus number")
    parser.add_argument("--addr", type=lambda value: int(value, 0), default=APP_ADDRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="read inputs, outputs, and remaining dose")
    sub.add_parser("bootloader", help="jump to the I2C bootloader")
    sub.add_parser("cancel", help="cancel the current dispense")

    outputs = sub.add_parser("outputs", help="set host-controlled discrete outputs")
    outputs.add_argument("--mask", type=lambda value: int(value, 0), required=True)
    outputs.add_argument("--state", type=lambda value: int(value, 0), required=True)

    dispense_cmd = sub.add_parser("dispense", help="add a portion to the dose")
    amount = dispense_cmd.add_mutually_exclusive_group(required=True)
    amount.add_argument("--pulses", type=int, help="portion in water-meter pulses")
    amount.add_argument("--litres", type=float, help="portion in litres")
    dispense_cmd.add_argument(
        "--timeout-ms",
        type=int,
        default=0,
        help="dispense time limit in milliseconds (0 = none)",
    )

    args = parser.parse_args(argv)
    require_daemon_stopped()

    try:
        with SMBus(args.bus) as i2c:
            if args.command == "status":
                print(read_status(i2c, args.addr))
            elif args.command == "bootloader":
                enter_bootloader(i2c, args.addr)
                print(f"jumped to bootloader (listen on 0x{BOOT_ADDRESS:02x})")
            elif args.command == "cancel":
                cancel_dispense(i2c, args.addr)
                print("dispense cancelled")
            elif args.command == "outputs":
                set_outputs(i2c, args.mask, args.state, args.addr)
                print(f"outputs mask=0x{args.mask:02x} state=0x{args.state:02x}")
            elif args.command == "dispense":
                portion = (
                    args.pulses
                    if args.pulses is not None
                    else litres_to_pulses(args.litres)
                )
                dispense(i2c, portion, time_ms=args.timeout_ms, address=args.addr)
                print(
                    f"dispensed {portion} pulses "
                    f"({pulses_to_litres(portion):.3f} L), "
                    f"timeout={args.timeout_ms} ms"
                )
    except (BoardError, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main(sys.argv[1:])
