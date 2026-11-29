from water.lcd import build_user_screen, center_line, encode_text, fit_line


def test_fit_line_pads_and_truncates() -> None:
    assert fit_line("abc", 5) == "abc  "
    assert fit_line("012345678901234567890", 20) == "01234567890123456789"


def test_center_line() -> None:
    assert center_line("ПАУЗА", 20) == "       ПАУЗА        "


def test_encode_cyrillic_and_ascii() -> None:
    encoded = encode_text("АБВ Hello °С")
    assert encoded[0] == 0x41  # А
    assert encoded[1] == 0xA0  # Б
    assert encoded[2] == 0x42  # В
    assert b"Hello" in encoded
    assert 0xDF in encoded  # degree


def test_encode_ukrainian_letters() -> None:
    encoded = encode_text("ЇїЄєҐґІі")
    assert encoded == bytes([0x49, 0x69, 0xAF, 0xC5, 0xA1, 0xB4, 0x49, 0x69])


def test_user_screen_is_customer_facing() -> None:
    ready = build_user_screen(
        paused=False,
        low_water=False,
        dose_left_litres=0.0,
        dose_set_litres=1.0,
    )
    assert len(ready) == 4
    assert all(len(line) == 20 for line in ready)
    assert "ГОТОВО" in ready[1]
    assert "ПУСК" in ready[2]
    assert "Доза" in ready[3]
    joined = "".join(ready)
    assert "НАГРІВ" not in joined
    assert "ДВЕРІ" not in joined
    assert "Rh=" not in joined

    busy = build_user_screen(
        paused=False,
        low_water=False,
        dose_left_litres=0.42,
        dose_set_litres=1.0,
    )
    assert "ВИДАЧА" in busy[1]
