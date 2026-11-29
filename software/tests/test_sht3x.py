import pytest

from water.sht3x import Measurement, crc8, measure


def test_crc8_matches_sensirion_vector() -> None:
    # Datasheet example: bytes 0xBE 0xEF -> CRC 0x92.
    assert crc8(bytes([0xBE, 0xEF])) == 0x92


def test_decode_measurement_through_public_api(monkeypatch: pytest.MonkeyPatch) -> None:
    # Craft a frame for ~25 °C and ~50 %RH with valid CRC bytes.
    raw_t = int(round((25.0 + 45.0) * 65535.0 / 175.0))
    raw_h = int(round(50.0 * 65535.0 / 100.0))
    t_bytes = bytes([(raw_t >> 8) & 0xFF, raw_t & 0xFF])
    h_bytes = bytes([(raw_h >> 8) & 0xFF, raw_h & 0xFF])
    frame = t_bytes + bytes([crc8(t_bytes)]) + h_bytes + bytes([crc8(h_bytes)])

    class FakeBus:
        pass

    writes: list[bytes] = []

    def fake_write(bus, address, command):  # noqa: ANN001
        writes.append(bytes([(command >> 8) & 0xFF, command & 0xFF]))

    def fake_read(bus, address, count):  # noqa: ANN001
        assert count == 6
        return frame

    monkeypatch.setattr("water.sht3x._write_command", fake_write)
    monkeypatch.setattr("water.sht3x._read", fake_read)
    monkeypatch.setattr("water.sht3x.time.sleep", lambda _seconds: None)

    sample = measure(FakeBus(), address=0x44, repeatability="high")

    assert writes == [bytes([0x24, 0x00])]
    assert isinstance(sample, Measurement)
    assert sample.temperature_c == pytest.approx(25.0, abs=0.02)
    assert sample.humidity_rh == pytest.approx(50.0, abs=0.02)
