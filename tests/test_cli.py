from __future__ import annotations

import unittest

from pulsar_battery.cli import (
    ADDR_DEBOUNCE_TIME,
    ADDR_DPI_MODE_CT,
    build_payload,
    checksum,
    describe_button,
    dpi_int_to_raw,
    dpi_raw_to_int,
    encode_setting,
    parse_button_action,
)


class ProtocolTests(unittest.TestCase):
    def test_report_checksum(self) -> None:
        payload = build_payload(0x04)
        self.assertEqual(len(payload), 17)
        self.assertEqual(payload[0:2], bytes([0x08, 0x04]))
        self.assertEqual(payload[-1], checksum(payload[:-1]))

    def test_dpi_round_trip(self) -> None:
        for dpi in (50, 400, 800, 1600, 3200, 12800, 25600, 26000):
            with self.subTest(dpi=dpi):
                self.assertEqual(dpi_raw_to_int(dpi_int_to_raw(dpi)), dpi)

    def test_invalid_dpi_is_rejected(self) -> None:
        for dpi in (0, 425, 26050):
            with self.subTest(dpi=dpi):
                with self.assertRaises(ValueError):
                    dpi_int_to_raw(dpi)

    def test_mouse_and_keyboard_bindings(self) -> None:
        self.assertEqual(parse_button_action("forward"), (0x01, 0x10, 0x00))
        self.assertEqual(parse_button_action("ctrl+shift+k"), (0x05, 0x03, 0x0E))
        self.assertEqual(describe_button(0x05, 0x03, 0x0E), "ctrl+shift+k")

    def test_setting_encoding(self) -> None:
        settings = {ADDR_DPI_MODE_CT: 4}
        self.assertEqual(
            encode_setting(settings, "debounce", "3"),
            (ADDR_DEBOUNCE_TIME, 3),
        )
        with self.assertRaises(ValueError):
            encode_setting(settings, "debounce", "31")


if __name__ == "__main__":
    unittest.main()
