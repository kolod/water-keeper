from pathlib import Path

import pytest

from water.flash import crc16, load_image


def test_load_image_fills_gaps_with_erased_bytes(tmp_path: Path) -> None:
    hex_file = tmp_path / "app.hex"
    # One byte at address 0 and one at address 3. Intel HEX checksums included.
    hex_file.write_text(":0100000001FE\n:01000300AA52\n:00000001FF\n")

    assert load_image(hex_file) == bytearray([0x01, 0xFF, 0xFF, 0xAA])


def test_load_image_reads_binary(tmp_path: Path) -> None:
    binary = tmp_path / "app.bin"
    binary.write_bytes(b"\x00\x01")

    assert load_image(binary) == bytearray(b"\x00\x01")


def test_load_image_rejects_an_empty_hex(tmp_path: Path) -> None:
    hex_file = tmp_path / "empty.hex"
    hex_file.write_text(":00000001FF\n")

    with pytest.raises(ValueError):
        load_image(hex_file)


def test_crc16_matches_ccitt_false() -> None:
    assert crc16(b"123456789") == 0x29B1
