from water.board import (
    CMD_BOOTLOADER,
    CMD_DISPENSE,
    CMD_SET_OUTPUTS,
    CMD_STATUS,
    IN_HIGH,
    IN_LOW,
    OUT_PORTION_PUMP,
    OUT_TANK_PUMP,
    OUT_VALVE,
    Status,
    crc8,
    litres_to_pulses,
    pulses_to_litres,
)


def test_crc8_matches_smbus_vector() -> None:
    assert crc8(b"123456789") == 0xF4


def test_crc8_command_bytes() -> None:
    assert crc8(bytes([CMD_BOOTLOADER])) == 0x07
    assert crc8(bytes([CMD_STATUS])) == 0x0E
    assert crc8(bytes([CMD_SET_OUTPUTS, 0x01, 0x01])) == 0xAF


def test_litres_to_pulses() -> None:
    assert litres_to_pulses(1) == 450
    assert litres_to_pulses(0) == 0
    assert pulses_to_litres(900) == 2.0


def test_status_decodes_active_low_levels_and_outputs() -> None:
    status = Status(inputs=0xFF, outputs=0x00, dose=450)
    assert not status.low_water
    assert not status.high_water
    assert status.dose_litres == 1.0

    low = Status(inputs=0xFF & ~IN_LOW, outputs=OUT_PORTION_PUMP | OUT_VALVE, dose=0)
    assert low.low_water
    assert low.portion_pump
    assert low.valve
    assert not low.tank_pump

    high = Status(inputs=0xFF & ~IN_HIGH, outputs=OUT_TANK_PUMP, dose=0)
    assert high.high_water
    assert high.tank_pump


def test_dispense_frame_layout() -> None:
    portion = 450
    time_ms = 30000
    payload = bytes(
        [
            CMD_DISPENSE,
            portion & 0xFF,
            (portion >> 8) & 0xFF,
            time_ms & 0xFF,
            (time_ms >> 8) & 0xFF,
        ]
    )
    frame = payload + bytes([crc8(payload)])
    assert len(frame) == 6
    assert frame[0] == CMD_DISPENSE
    assert frame[1] | (frame[2] << 8) == portion
    assert frame[3] | (frame[4] << 8) == time_ms
    assert frame[5] == crc8(payload)
