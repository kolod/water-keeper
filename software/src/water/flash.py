"""Program an ATmega application through the I2C bootloader.

The MCU is an I2C slave (default address 0x32). Call :func:`flash` from Python,
or run the ``flash`` command::

    uv run flash --bus 2 --verify app.hex
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from pathlib import Path

from smbus2 import SMBus, i2c_msg

from water.daemon import require_daemon_stopped

CMD_INFO = 0x01
CMD_WRITE = 0x02
CMD_READ = 0x03
CMD_GO = 0x04
CMD_CRC = 0x05

SIGNATURES = {
    (0x1E, 0x95, 0x0F): "ATmega328P",
    (0x1E, 0x93, 0x07): "ATmega8A",
}


class FlashError(RuntimeError):
    """The bootloader could not complete the requested update."""


class BootInfo:
    """Identity and geometry reported by the bootloader."""

    def __init__(
        self,
        version: int,
        signature: tuple[int, int, int],
        page_size: int,
        app_bytes: int,
    ) -> None:
        self.version = version
        self.signature = signature
        self.page_size = page_size
        self.app_bytes = app_bytes

    @property
    def mcu(self) -> str:
        return SIGNATURES.get(self.signature, "unknown")

    def __str__(self) -> str:
        return (
            f"{self.mcu} bootloader v{self.version}, "
            f"page {self.page_size} bytes, application {self.app_bytes} bytes"
        )


def load_image(path: Path | str) -> bytearray:
    """Load an Intel HEX or raw binary application image."""
    image_path = Path(path)
    if image_path.suffix.lower() == ".bin":
        return bytearray(image_path.read_bytes())

    memory: dict[int, int] = {}
    upper = 0
    for raw in image_path.read_text().splitlines():
        line = raw.strip()
        if not line.startswith(":"):
            continue
        count = int(line[1:3], 16)
        addr = int(line[3:7], 16)
        kind = int(line[7:9], 16)
        data = bytes.fromhex(line[9 : 9 + count * 2])
        if kind == 0:
            base = upper + addr
            for offset, value in enumerate(data):
                memory[base + offset] = value
        elif kind == 1:
            break
        elif kind == 4 and len(data) == 2:
            upper = int.from_bytes(data, "big") << 16
        elif kind == 2 and len(data) == 2:
            upper = int.from_bytes(data, "big") << 4
    if not memory:
        raise ValueError(f"{image_path} contains no data")
    last = max(memory)
    return bytearray(memory.get(addr, 0xFF) for addr in range(last + 1))


def crc16(data: bytes | bytearray) -> int:
    """CRC-16/CCITT-FALSE, the same polynomial the bootloader uses."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _write(bus: SMBus, address: int, payload: bytes) -> None:
    bus.i2c_rdwr(i2c_msg.write(address, payload))


def _read(bus: SMBus, address: int, count: int) -> bytes:
    msg = i2c_msg.read(address, count)
    bus.i2c_rdwr(msg)
    return bytes(msg)


def read_info(bus: SMBus, address: int = 0x32) -> BootInfo:
    """Ask the bootloader for its version, signature, and flash geometry."""
    _write(bus, address, bytes([CMD_INFO]))
    time.sleep(0.01)
    raw = _read(bus, address, 8)
    if len(raw) != 8 or raw[0] == 0xFF:
        raise FlashError("bootloader info is incomplete")
    return BootInfo(
        version=raw[0],
        signature=(raw[1], raw[2], raw[3]),
        page_size=raw[4],
        app_bytes=raw[5] | (raw[6] << 8),
    )


def wait_for_bootloader(
    bus: SMBus,
    address: int = 0x32,
    seconds: float = 10.0,
) -> BootInfo:
    """Poll until the bootloader answers or ``seconds`` elapses."""
    deadline = time.monotonic() + seconds
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            return read_info(bus, address)
        except (OSError, FlashError) as exc:
            last_error = str(exc)
            time.sleep(0.02)
    raise FlashError(f"bootloader did not answer: {last_error}")


def program(
    bus: SMBus,
    image: bytes | bytearray,
    info: BootInfo,
    *,
    address: int = 0x32,
    verify: bool = False,
    start: bool = True,
    on_page: Callable[[int], None] | None = None,
) -> None:
    """Write ``image`` into the application region described by ``info``."""
    if len(image) > info.app_bytes:
        raise FlashError(
            f"image is {len(image)} bytes, application region is {info.app_bytes}"
        )
    page = info.page_size
    padded = bytearray(image)
    padded.extend([0xFF] * ((page - len(padded) % page) % page))
    for offset in range(0, len(padded), page):
        chunk = padded[offset : offset + page]
        _write(
            bus,
            address,
            bytes([CMD_WRITE, offset & 0xFF, (offset >> 8) & 0xFF]) + chunk,
        )
        time.sleep(0.02)
        status = _read(bus, address, 1)
        if status != b"\x00":
            raise FlashError(f"write at 0x{offset:04x} failed: {status.hex()}")
        if on_page is not None:
            on_page(offset)

    if verify:
        for offset in range(0, len(padded), page):
            _write(bus, address, bytes([CMD_READ, offset & 0xFF, (offset >> 8) & 0xFF]))
            time.sleep(0.01)
            got = _read(bus, address, page)
            if got != padded[offset : offset + page]:
                raise FlashError(f"verify failed at 0x{offset:04x}")

    region = bytearray(padded)
    region.extend([0xFF] * (info.app_bytes - len(region)))
    _write(bus, address, bytes([CMD_CRC]))
    time.sleep(1.0)
    raw_crc = _read(bus, address, 2)
    device_crc = raw_crc[0] | (raw_crc[1] << 8)
    expect = crc16(region)
    if device_crc != expect:
        raise FlashError(f"CRC mismatch: device 0x{device_crc:04x}, image 0x{expect:04x}")

    if start:
        _write(bus, address, bytes([CMD_GO]))


def flash(
    bus: int,
    image: Path | str | None = None,
    *,
    address: int = 0x32,
    wait: float = 10.0,
    verify: bool = False,
    start: bool = True,
    on_page: Callable[[int], None] | None = None,
) -> BootInfo:
    """Open ``/dev/i2c-<bus>``, wait for the bootloader, and program ``image``.

    With ``image`` omitted, only the bootloader identity is returned.
    ``start`` sends GO after a successful CRC. ``on_page`` is called with the
    byte offset of each page after it is written.
    """
    with SMBus(bus) as i2c:
        info = wait_for_bootloader(i2c, address, wait)
        if image is None:
            return info
        program(
            i2c,
            load_image(image),
            info,
            address=address,
            verify=verify,
            start=start,
            on_page=on_page,
        )
        return info


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Flash an application over I2C.")
    parser.add_argument("image", type=Path, nargs="?", help="application .hex or .bin")
    parser.add_argument("--bus", type=int, required=True, help="Linux I2C bus number")
    parser.add_argument("--addr", type=lambda value: int(value, 0), default=0x32)
    parser.add_argument("--wait", type=float, default=10.0, help="seconds to wait for the bootloader")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--no-go", action="store_true", help="do not start the application")
    parser.add_argument("--info", action="store_true", help="print bootloader info and exit")
    args = parser.parse_args(argv)
    require_daemon_stopped()

    def on_page(offset: int) -> None:
        print(f"wrote 0x{offset:04x}", end="\r", flush=True)

    try:
        info = flash(
            args.bus,
            None if args.info or args.image is None else args.image,
            address=args.addr,
            wait=args.wait,
            verify=args.verify,
            start=not args.no_go,
            on_page=on_page if args.image is not None and not args.info else None,
        )
    except (FlashError, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    except KeyboardInterrupt:
        raise SystemExit(130) from None

    print(info)
    if args.info or args.image is None:
        return
    page = info.page_size
    image = load_image(args.image)
    padded_len = len(image) + ((page - len(image) % page) % page)
    print(f"wrote {padded_len} bytes")
    if args.verify:
        print("verify ok")
    print("CRC ok")
    if not args.no_go:
        print("started application")


if __name__ == "__main__":
    main(sys.argv[1:])
