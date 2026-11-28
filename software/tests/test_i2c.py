"""Userspace must be able to poll devices on the header I2C buses."""

import errno
from pathlib import Path

import pytest
from smbus2 import SMBus

# Pin 27/28 is TWI2, pin 3/5 is TWI7.
HEADER_BUSES = (Path("/dev/i2c-2"), Path("/dev/i2c-7"))

# i2cdetect avoids SMBus quick-write here: those ranges are often EEPROMs,
# and a quick write can be interpreted as a write cycle.
_READ_BYTE_ADDRESSES = set(range(0x30, 0x38)) | set(range(0x50, 0x60))
_FIRST_ADDRESS = 0x03
_LAST_ADDRESS = 0x77
# A missing ACK comes back as one of these. The sunxi TWI driver reports a
# NACK as EINVAL. Anything else is a bus failure.
_NO_ACK = {
    errno.ENXIO,
    errno.EREMOTEIO,
    errno.EIO,
    errno.EINVAL,
    errno.ETIMEDOUT,
    errno.EAGAIN,
}


def poll_i2c(path: Path) -> list[int]:
    """Scan 7-bit addresses on ``path`` and return those that acknowledge."""
    try:
        bus = SMBus(str(path))
    except PermissionError as exc:
        raise AssertionError(
            f"{path} is not readable by this user; "
            "the i2c group needs access to the device node"
        ) from exc

    present: list[int] = []
    try:
        for address in range(_FIRST_ADDRESS, _LAST_ADDRESS + 1):
            try:
                if address in _READ_BYTE_ADDRESSES:
                    bus.read_byte(address)
                else:
                    bus.write_quick(address)
            except OSError as exc:
                # EBUSY: a kernel driver already owns this address.
                if exc.errno == errno.EBUSY:
                    present.append(address)
                elif exc.errno not in _NO_ACK:
                    raise
            else:
                present.append(address)
    finally:
        bus.close()
    return present


@pytest.mark.parametrize("path", HEADER_BUSES, ids=lambda path: path.name)
def test_can_poll_devices_on_header_i2c(path: Path) -> None:
    assert path.exists(), f"{path} is not present"

    present = poll_i2c(path)

    assert all(_FIRST_ADDRESS <= address <= _LAST_ADDRESS for address in present)
    found = ", ".join(f"0x{address:02x}" for address in present) or "none"
    print(f"polled {path}: {found}")
