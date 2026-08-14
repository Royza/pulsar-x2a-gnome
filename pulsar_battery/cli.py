#!/usr/bin/env python3
"""Control a Pulsar X2A Custom Mouse from Linux using hidraw or PyUSB."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import select
import struct
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

VID = "3554"
PID = "f508"
SUPPORTED_PIDS = ("f507", "f508")
PAYLOAD_HEADER = 0x08
COMMAND_POWER = 0x04
COMMAND_MEM_SET = 0x07
COMMAND_MEM_GET = 0x08
REPORT_LENGTH = 17
READ_TIMEOUT_SECONDS = 2.0

ADDR_POLLING_RATE = 0x00
ADDR_DPI_MODE_CT = 0x02
ADDR_DPI_MODE = 0x04
ADDR_DPI_MODE_CHECKSUM = 0x05
ADDR_LOD_MM = 0x0A
ADDR_MODE0_DPI_INDEX1 = 0x0C
ADDR_MODE1_DPI_INDEX1 = 0x10
ADDR_MODE2_DPI_INDEX1 = 0x14
ADDR_MODE3_DPI_INDEX1 = 0x18
ADDR_DEBOUNCE_TIME = 0xA9
ADDR_MOTION_SYNC = 0xAB
ADDR_ANGLE_SNAPPING = 0xAF
ADDR_LOD_RIPPLE = 0xB1
ADDR_AUTOSLEEP_TIME = 0xB7

# The X2A stores one four-byte record per physical button: mode, argument 1,
# argument 2, checksum.  The neutral side-N names are intentional until each
# address has been matched to a physical left/right position on this shell.
BUTTON_ADDRS = {
    "left-click": 0x60,
    "right-click": 0x64,
    "wheel-click": 0x68,
    "side-1": 0x6C,
    "side-2": 0x70,
    "dpi": 0x74,
    "side-3": 0x78,
    "side-4": 0x7C,
}

NORDIC_MOUSE_ACTIONS = {
    "left-click": 0x01,
    "right-click": 0x02,
    "wheel-click": 0x04,
    "back": 0x08,
    "forward": 0x10,
}
NORDIC_MOUSE_ACTION_NAMES = {value: name for name, value in NORDIC_MOUSE_ACTIONS.items()}

HID_MODIFIERS = {
    "ctrl": 0x01,
    "shift": 0x02,
    "alt": 0x04,
    "super": 0x08,
    "rctrl": 0x10,
    "rshift": 0x20,
    "ralt": 0x40,
    "rsuper": 0x80,
}
HID_KEYS = {
    **{chr(ord("a") + index): 0x04 + index for index in range(26)},
    **dict(zip("1234567890", range(0x1E, 0x28))),
    "enter": 0x28,
    "esc": 0x29,
    "backspace": 0x2A,
    "tab": 0x2B,
    "space": 0x2C,
    "delete": 0x4C,
    "home": 0x4A,
    "end": 0x4D,
    "pageup": 0x4B,
    "pagedown": 0x4E,
    "right": 0x4F,
    "left": 0x50,
    "down": 0x51,
    "up": 0x52,
    **{f"f{index + 1}": 0x3A + index for index in range(12)},
}
HID_KEY_NAMES = {value: name for name, value in HID_KEYS.items()}

POLL_VALUE_TO_HZ = {
    0x01: 1000,
    0x02: 500,
    0x04: 250,
    0x08: 125,
}
POLL_HZ_TO_VALUE = {value: key for key, value in POLL_VALUE_TO_HZ.items()}

MODE_DPI_ADDRS = [
    ADDR_MODE0_DPI_INDEX1,
    ADDR_MODE1_DPI_INDEX1,
    ADDR_MODE2_DPI_INDEX1,
    ADDR_MODE3_DPI_INDEX1,
]


@dataclass
class HidrawDevice:
    path: str
    sysfs_path: str
    interface: str | None
    hid_name: str | None


@dataclass
class BatteryResult:
    path: str
    interface: str | None
    transport: str
    ok: bool
    raw_hex: str | None = None
    battery_percent: int | None = None
    battery_millivolts: int | None = None
    power_connected: bool | None = None
    checksum_ok: bool | None = None
    error: str | None = None


def checksum(values: bytes | bytearray | list[int]) -> int:
    return ctypes.c_uint8(0x55 - sum(values)).value


def build_payload(command: int, **indexes: int) -> bytes:
    payload = [PAYLOAD_HEADER, command, *([0x00] * 14)]
    for key, value in indexes.items():
        if not key.startswith("index"):
            raise ValueError(f"bad payload index: {key}")
        index = int(key[5:])
        if not 2 <= index <= 15:
            raise ValueError(f"payload index out of range: {index}")
        payload[index] = value
    return bytes([*payload, checksum(payload)])


def parse_command(value: str) -> int:
    value = value.strip().lower()
    if value.startswith("0x"):
        command = int(value, 16)
    else:
        command = int(value, 16)
    if not 0 <= command <= 0xFF:
        raise ValueError(f"command byte out of range: {command}")
    return command


def read_uevent(device_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        for line in (device_path / "uevent").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
    except OSError:
        pass
    return values


def hidraw_devices(vid: str = VID, pids: tuple[str, ...] = SUPPORTED_PIDS) -> list[HidrawDevice]:
    needles = tuple(f"{vid.upper()}:{pid.upper()}" for pid in pids)
    devices: list[HidrawDevice] = []

    for entry in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        try:
            target = (entry / "device").resolve()
        except OSError:
            continue

        target_text = str(target)
        if not any(needle in target_text.upper() for needle in needles):
            continue

        interface_match = re.search(r":1\.(\d+)/", target_text + "/")
        uevent = read_uevent(target)
        devices.append(
            HidrawDevice(
                path=f"/dev/{entry.name}",
                sysfs_path=target_text,
                interface=interface_match.group(1) if interface_match else None,
                hid_name=uevent.get("HID_NAME"),
            )
        )

    return devices


def default_query_devices(devices: list[HidrawDevice]) -> list[HidrawDevice]:
    # The matching X2V2 Mini protocol uses USB interface 1: 17-byte report ID 0x08.
    preferred = [device for device in devices if device.interface == "1"]
    return preferred or devices


def connected_device_label() -> str:
    for device in hidraw_devices():
        path = device.sysfs_path.upper()
        for pid in SUPPORTED_PIDS:
            if f"{VID.upper()}:{pid.upper()}" in path:
                return f"{VID}:{pid}"
    return f"{VID}:({'/'.join(SUPPORTED_PIDS)})"


def drain_pending(fd: int) -> None:
    while True:
        readable, _, _ = select.select([fd], [], [], 0)
        if not readable:
            return
        try:
            os.read(fd, 64)
        except BlockingIOError:
            return


def read_matching_report(fd: int, command: int, timeout: float) -> bytes:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("timed out waiting for Pulsar response")

        readable, _, _ = select.select([fd], [], [], remaining)
        if not readable:
            continue

        data = os.read(fd, 64)
        if len(data) >= REPORT_LENGTH and data[0] == PAYLOAD_HEADER and data[1] == command:
            return data[:REPORT_LENGTH]


def query_device(path: str, command: int, timeout: float) -> bytes:
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    try:
        drain_pending(fd)
        os.write(fd, build_payload(command))
        return read_matching_report(fd, command, timeout)
    finally:
        os.close(fd)


def query_pyusb(command: int, timeout: float) -> BatteryResult:
    try:
        import usb.core
        import usb.util
    except ImportError as exc:
        return BatteryResult(
            path="usb",
            interface="1",
            transport="pyusb",
            ok=False,
            error=f"ImportError: {exc}",
        )

    try:
        dev = next(
            (
                candidate
                for pid in SUPPORTED_PIDS
                if (candidate := usb.core.find(
                    idVendor=int(VID, 16), idProduct=int(pid, 16)
                )) is not None
            ),
            None,
        )
        if dev is None:
            return BatteryResult(
                path="usb",
                interface="1",
                transport="pyusb",
                ok=False,
                error=f"device not found: {VID}:({'/'.join(SUPPORTED_PIDS)})",
            )

        interface = 1
        endpoint = 0x82
        detached = False
        try:
            if dev.is_kernel_driver_active(interface):
                dev.detach_kernel_driver(interface)
                detached = True
        except usb.core.USBError:
            # Access denied is reported again when claiming/opening; keep the
            # message from that path because it is clearer.
            pass

        try:
            usb.util.claim_interface(dev, interface)
            payload = build_payload(command)
            written = dev.ctrl_transfer(
                0x21,
                0x09,
                0x0208,
                interface,
                payload,
                timeout=int(timeout * 1000),
            )
            if written != len(payload):
                raise OSError(f"short USB write: {written}/{len(payload)}")

            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("timed out waiting for Pulsar USB response")
                data = bytes(dev.read(endpoint, REPORT_LENGTH, timeout=int(remaining * 1000)))
                if len(data) >= REPORT_LENGTH and data[0] == PAYLOAD_HEADER and data[1] == command:
                    percent, connected, millivolts, checksum_ok = parse_power_report(data)
                    return BatteryResult(
                        path=f"usb:{getattr(dev, 'bus', '?')}:{getattr(dev, 'address', '?')}",
                        interface=str(interface),
                        transport="pyusb",
                        ok=True,
                        raw_hex=data.hex(" "),
                        battery_percent=percent if command == COMMAND_POWER else None,
                        battery_millivolts=millivolts if command == COMMAND_POWER else None,
                        power_connected=connected if command == COMMAND_POWER else None,
                        checksum_ok=checksum_ok,
                    )
        finally:
            try:
                usb.util.release_interface(dev, interface)
            except usb.core.USBError:
                pass
            if detached:
                try:
                    dev.attach_kernel_driver(interface)
                except usb.core.USBError:
                    pass
    except Exception as exc:
        return BatteryResult(
            path="usb",
            interface="1",
            transport="pyusb",
            ok=False,
            error=f"{exc.__class__.__name__}: {exc}",
        )


class UsbError(RuntimeError):
    pass


class HidrawSession:
    """Exchange configuration reports without detaching a kernel USB driver."""

    def __init__(self, timeout: float):
        self.timeout = timeout
        self.path = ""
        self.fd: int | None = None

    def __enter__(self) -> HidrawSession:
        devices = default_query_devices(hidraw_devices())
        if not devices:
            raise UsbError("no compatible Pulsar hidraw configuration interface found")
        self.path = devices[0].path
        self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        drain_pending(self.fd)
        return self

    def exchange(self, command: int, **indexes: int) -> bytes:
        if self.fd is None:
            raise UsbError("hidraw session is not open")
        os.write(self.fd, build_payload(command, **indexes))
        return read_matching_report(self.fd, command, self.timeout)

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


class UsbSession:
    """Keep interface 1 claimed for a complete multi-command operation."""

    def __init__(self, timeout: float):
        self.timeout = timeout
        self.dev = None
        self.detached = False

    def __enter__(self) -> UsbSession:
        try:
            import usb.core
            import usb.util
        except ImportError as exc:
            raise UsbError(f"pyusb unavailable: {exc}") from exc

        self._usb_core = usb.core
        self._usb_util = usb.util
        self.dev = next(
            (
                candidate
                for pid in SUPPORTED_PIDS
                if (candidate := usb.core.find(
                    idVendor=int(VID, 16), idProduct=int(pid, 16)
                )) is not None
            ),
            None,
        )
        if self.dev is None:
            raise UsbError(f"device not found: {VID}:({'/'.join(SUPPORTED_PIDS)})")

        try:
            if self.dev.is_kernel_driver_active(1):
                self.dev.detach_kernel_driver(1)
                self.detached = True
        except usb.core.USBError:
            pass
        usb.util.claim_interface(self.dev, 1)
        return self

    def exchange(self, command: int, **indexes: int) -> bytes:
        if self.dev is None:
            raise UsbError("USB session is not open")
        payload = build_payload(command, **indexes)
        written = self.dev.ctrl_transfer(
            0x21,
            0x09,
            0x0208,
            1,
            payload,
            timeout=int(self.timeout * 1000),
        )
        if written != len(payload):
            raise UsbError(f"short USB write: {written}/{len(payload)}")

        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UsbError("timed out waiting for Pulsar USB response")
            data = bytes(self.dev.read(0x82, REPORT_LENGTH, timeout=int(remaining * 1000)))
            if len(data) >= REPORT_LENGTH and data[0] == PAYLOAD_HEADER and data[1] == command:
                return data[:REPORT_LENGTH]

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if self.dev is None:
            return
        try:
            self._usb_util.release_interface(self.dev, 1)
        except Exception:
            pass
        if self.detached:
            try:
                self.dev.attach_kernel_driver(1)
            except Exception:
                pass
        self.dev = None


def usb_exchange(command: int, timeout: float, **indexes: int) -> bytes:
    with UsbSession(timeout) as session:
        return session.exchange(command, **indexes)


def preferred_settings_session(timeout: float) -> HidrawSession | UsbSession:
    devices = default_query_devices(hidraw_devices())
    if any(os.access(device.path, os.R_OK | os.W_OK) for device in devices):
        return HidrawSession(timeout)
    return UsbSession(timeout)


def read_memory(
    timeout: float,
    session: HidrawSession | UsbSession | None = None,
) -> dict[int, int]:
    if session is None:
        with preferred_settings_session(timeout) as owned_session:
            return read_memory(timeout, owned_session)

    settings: dict[int, int] = {}
    current = 0x00
    max_addr = 0xB8
    while current <= max_addr + 10:
        length = 10
        data = session.exchange(
            COMMAND_MEM_GET,
            index04=current,
            index05=length,
        )
        if data[4] != current or data[5] != length:
            raise UsbError(
                f"unexpected MEM_GET response at 0x{current:02x}: {data.hex(' ')}"
            )
        for offset, value in enumerate(data[6:6 + length], start=current):
            settings[offset] = value
        current += length
    return settings


def write_memory(
    timeout: float,
    start: int,
    values: list[int],
    session: HidrawSession | UsbSession | None = None,
) -> None:
    if session is None:
        with preferred_settings_session(timeout) as owned_session:
            write_memory(timeout, start, values, owned_session)
            return

    if not values or len(values) > 10:
        raise ValueError("memory writes must contain 1 to 10 bytes")
    if not 0 <= start <= 0xFF or any(not 0 <= value <= 0xFF for value in values):
        raise ValueError("memory address/value out of byte range")

    indexes = {"index04": start, "index05": len(values)}
    indexes.update({f"index{6 + offset:02d}": value for offset, value in enumerate(values)})
    data = session.exchange(COMMAND_MEM_SET, **indexes)
    if data[0] != PAYLOAD_HEADER or data[1] != COMMAND_MEM_SET:
        raise UsbError(f"unexpected MEM_SET response: {data.hex(' ')}")


def describe_button(raw_type: int, argument1: int, argument2: int) -> str:
    if raw_type == 0x00:
        return "disabled"
    if raw_type == 0x01:
        return NORDIC_MOUSE_ACTION_NAMES.get(argument1, f"mouse-0x{argument1:02x}")
    if raw_type == 0x02:
        return {0x01: "dpi+", 0x02: "dpi-", 0x03: "dpi-cycle"}.get(
            argument1, f"dpi-0x{argument1:02x}"
        )
    if raw_type == 0x05:
        if argument1 == 0 and argument2 == 0:
            return "unassigned"
        modifiers = [name for name, value in HID_MODIFIERS.items() if argument1 & value]
        key = HID_KEY_NAMES.get(argument2, f"key-0x{argument2:02x}")
        return "+".join([*modifiers, key])
    if raw_type == 0x09:
        return f"profile-0x{argument1:02x}"
    if raw_type == 0x0A:
        return "dpi-lock"
    return f"type-0x{raw_type:02x}:0x{argument1:02x}:0x{argument2:02x}"


def parse_button_action(action: str) -> tuple[int, int, int]:
    value = action.strip().lower()
    if value in ("disabled", "unassigned"):
        return (0x00, 0x00, 0x00)
    if value in NORDIC_MOUSE_ACTIONS:
        return (0x01, NORDIC_MOUSE_ACTIONS[value], 0x00)
    if value in ("dpi+", "dpi-", "dpi-cycle"):
        return (0x02, {"dpi+": 1, "dpi-": 2, "dpi-cycle": 3}[value], 0x00)

    modifiers = 0
    key = None
    for part in value.split("+"):
        if part in HID_MODIFIERS:
            modifiers |= HID_MODIFIERS[part]
        elif part in HID_KEYS and key is None:
            key = HID_KEYS[part]
        else:
            raise ValueError(f"unknown or repeated button action component: {part}")
    if key is None:
        raise ValueError(f"button action needs a key: {action}")
    return (0x05, modifiers, key)


def button_payload(settings: dict[int, int]) -> dict[str, object]:
    buttons = []
    for name, address in BUTTON_ADDRS.items():
        raw = [settings[address + offset] for offset in range(4)]
        buttons.append({
            "button": name,
            "address": f"0x{address:02x}",
            "action": describe_button(*raw[:3]),
            "raw": raw,
            "checksum_ok": raw[3] == checksum(raw[:3]),
        })
    return {
        "device": connected_device_label(),
        "protocol": "pulsar-x2a-nordic-buttons",
        "buttons": buttons,
    }


def set_button(timeout: float, name: str, action: str) -> dict[str, object]:
    if name not in BUTTON_ADDRS:
        raise ValueError(f"unknown button {name!r}; choose from {', '.join(BUTTON_ADDRS)}")
    raw = list(parse_button_action(action))
    record = [*raw, checksum(raw)]
    address = BUTTON_ADDRS[name]
    with preferred_settings_session(timeout) as session:
        before = read_memory(timeout, session)
        previous = button_payload(before)["buttons"][list(BUTTON_ADDRS).index(name)]
        write_memory(timeout, address, record, session)
        after = read_memory(timeout, session)
    current = button_payload(after)["buttons"][list(BUTTON_ADDRS).index(name)]
    if current["raw"] != record or not current["checksum_ok"]:
        raise UsbError(f"button write verification failed: expected {record}, got {current['raw']}")
    return {"device": connected_device_label(), "previous": previous, "current": current}


def dpi_raw_to_int(raw: list[int]) -> int:
    if len(raw) != 3:
        raise ValueError("DPI raw value must have three bytes")
    if raw[0] != raw[1]:
        raise ValueError(f"unexpected DPI raw pair: {raw}")
    return (raw[0] + 1) * 50 + int(raw[2] / 0x44) * 12800


def dpi_int_to_raw(dpi: int) -> list[int]:
    if not 50 <= dpi <= 26000 or dpi % 50:
        raise ValueError("DPI must be 50..26000 in steps of 50")
    large_steps, small_steps = divmod((dpi // 50) - 1, 256)
    third = (large_steps << 2) | (large_steps << 6)
    return [small_steps, small_steps, third]


def parse_on_off(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in ("on", "true", "1", "yes"):
        return True
    if normalized in ("off", "false", "0", "no"):
        return False
    raise ValueError(f"expected on or off, got {value!r}")


def setting_raw_value(settings: dict[int, int], name: str) -> int:
    addresses = {
        "polling": ADDR_POLLING_RATE,
        "debounce": ADDR_DEBOUNCE_TIME,
        "motion-sync": ADDR_MOTION_SYNC,
        "angle-snap": ADDR_ANGLE_SNAPPING,
        "lod": ADDR_LOD_MM,
        "ripple": ADDR_LOD_RIPPLE,
        "autosleep": ADDR_AUTOSLEEP_TIME,
        "active-dpi": ADDR_DPI_MODE,
    }
    try:
        return settings[addresses[name]]
    except KeyError as exc:
        raise ValueError(f"unknown setting {name!r}; choose from {', '.join(addresses)}") from exc


def encode_setting(settings: dict[int, int], name: str, value: str) -> tuple[int, int]:
    if name == "polling":
        hz = int(value)
        if hz not in POLL_HZ_TO_VALUE:
            raise ValueError(f"polling must be one of {', '.join(map(str, POLL_HZ_TO_VALUE))}")
        return ADDR_POLLING_RATE, POLL_HZ_TO_VALUE[hz]
    if name == "debounce":
        milliseconds = int(value)
        if not 0 <= milliseconds <= 30:
            raise ValueError("debounce must be 0..30 milliseconds")
        return ADDR_DEBOUNCE_TIME, milliseconds
    if name == "motion-sync":
        return ADDR_MOTION_SYNC, int(parse_on_off(value))
    if name == "angle-snap":
        return ADDR_ANGLE_SNAPPING, int(parse_on_off(value))
    if name == "lod":
        millimeters = int(value)
        if millimeters not in (1, 2):
            raise ValueError("lod must be 1 or 2 millimeters")
        return ADDR_LOD_MM, millimeters
    if name == "ripple":
        return ADDR_LOD_RIPPLE, int(parse_on_off(value))
    if name == "autosleep":
        seconds = int(value)
        if not 10 <= seconds <= 2550 or seconds % 10:
            raise ValueError("autosleep must be 10..2550 seconds in steps of 10")
        return ADDR_AUTOSLEEP_TIME, seconds // 10
    if name == "active-dpi":
        stage = int(value)
        stage_count = settings[ADDR_DPI_MODE_CT]
        if not 1 <= stage <= stage_count:
            raise ValueError(f"active-dpi must be 1..{stage_count}")
        return ADDR_DPI_MODE, stage - 1
    setting_raw_value(settings, name)
    raise AssertionError("unreachable")


def set_setting(timeout: float, name: str, value: str) -> dict[str, object]:
    with preferred_settings_session(timeout) as session:
        before = read_memory(timeout, session)
        address, raw_value = encode_setting(before, name, value)
        previous_raw = setting_raw_value(before, name)
        record = [raw_value, checksum([raw_value])]
        write_memory(timeout, address, record, session)
        after = read_memory(timeout, session)
    current_raw = setting_raw_value(after, name)
    if current_raw != raw_value or after[address + 1] != record[1]:
        raise UsbError(
            f"setting write verification failed: expected {record}, "
            f"got {[current_raw, after[address + 1]]}"
        )
    return {
        "device": connected_device_label(),
        "setting": name,
        "previous_raw": previous_raw,
        "current_raw": current_raw,
        "requested": value,
        "verified": True,
    }


def set_dpi_values(timeout: float, values: list[int]) -> dict[str, object]:
    if not 1 <= len(values) <= len(MODE_DPI_ADDRS):
        raise ValueError("provide 1 to 4 comma-separated DPI values")
    encoded = [dpi_int_to_raw(value) for value in values]

    with preferred_settings_session(timeout) as session:
        before = read_memory(timeout, session)
        write_memory(
            timeout,
            ADDR_DPI_MODE_CT,
            [len(values), checksum([len(values)])],
            session,
        )
        for address, raw in zip(MODE_DPI_ADDRS, encoded):
            write_memory(timeout, address, [*raw, checksum(raw)], session)
        if before[ADDR_DPI_MODE] >= len(values):
            write_memory(timeout, ADDR_DPI_MODE, [0, checksum([0])], session)
        after = read_memory(timeout, session)

    actual = [
        dpi_raw_to_int([after[address], after[address + 1], after[address + 2]])
        for address in MODE_DPI_ADDRS[:len(values)]
    ]
    if after[ADDR_DPI_MODE_CT] != len(values) or actual != values:
        raise UsbError(f"DPI write verification failed: expected {values}, got {actual}")
    return {
        "device": connected_device_label(),
        "previous": [
            dpi_raw_to_int([before[address], before[address + 1], before[address + 2]])
            for address in MODE_DPI_ADDRS[:before[ADDR_DPI_MODE_CT]]
        ],
        "current": actual,
        "verified": True,
    }


def set_current_dpi(timeout: float, dpi: int) -> dict[str, object]:
    raw = dpi_int_to_raw(dpi)
    with preferred_settings_session(timeout) as session:
        before = read_memory(timeout, session)
        active = before[ADDR_DPI_MODE]
        address = MODE_DPI_ADDRS[active]
        previous = dpi_raw_to_int(
            [before[address], before[address + 1], before[address + 2]]
        )
        write_memory(timeout, address, [*raw, checksum(raw)], session)
        after = read_memory(timeout, session)
    current = dpi_raw_to_int(
        [after[address], after[address + 1], after[address + 2]]
    )
    if current != dpi:
        raise UsbError(f"DPI write verification failed: expected {dpi}, got {current}")
    return {
        "device": connected_device_label(),
        "active_stage": active + 1,
        "previous": previous,
        "current": current,
        "verified": True,
    }


def settings_payload(timeout: float) -> dict[str, object]:
    settings = read_memory(timeout)
    mode_count = settings[ADDR_DPI_MODE_CT]
    active_mode = settings[ADDR_DPI_MODE]
    dpi_modes = []
    for mode, start_addr in enumerate(MODE_DPI_ADDRS):
        raw = [
            settings[start_addr],
            settings[start_addr + 1],
            settings[start_addr + 2],
        ]
        try:
            dpi = dpi_raw_to_int(raw)
        except ValueError:
            dpi = None
        dpi_modes.append({
            "dpi_mode": mode,
            "dpi": dpi,
            "active": mode == active_mode,
        })

    return {
        "device": connected_device_label(),
        "protocol": "pulsar-x2v2-report-08",
        "active_dpi_mode": active_mode,
        "dpi_mode_count": mode_count,
        "dpi_modes": dpi_modes[:mode_count],
        "polling_rate_hz": POLL_VALUE_TO_HZ.get(settings[ADDR_POLLING_RATE]),
        "debounce_milliseconds": settings[ADDR_DEBOUNCE_TIME],
        "motion_sync_enabled": bool(settings[ADDR_MOTION_SYNC]),
        "angle_snapping_enabled": bool(settings[ADDR_ANGLE_SNAPPING]),
        "lod": {
            "mm": settings[ADDR_LOD_MM],
            "ripple_enabled": bool(settings[ADDR_LOD_RIPPLE]),
        },
        "autosleep_seconds": settings[ADDR_AUTOSLEEP_TIME] * 10,
        "buttons": button_payload(settings)["buttons"],
    }


def parse_power_report(data: bytes) -> tuple[int, bool, int, bool]:
    checksum_ok = data[16] == checksum(data[:16])
    return (
        data[6],
        bool(data[7]),
        struct.unpack(">H", data[8:10])[0],
        checksum_ok,
    )


def probe(
    devices: list[HidrawDevice],
    command: int,
    timeout: float,
) -> list[BatteryResult]:
    results: list[BatteryResult] = []
    for device in devices:
        try:
            data = query_device(device.path, command, timeout)
            percent, connected, millivolts, checksum_ok = parse_power_report(data)
            results.append(
                BatteryResult(
                    path=device.path,
                    interface=device.interface,
                    transport="hidraw",
                    ok=True,
                    raw_hex=data.hex(" "),
                    battery_percent=percent if command == COMMAND_POWER else None,
                    battery_millivolts=millivolts if command == COMMAND_POWER else None,
                    power_connected=connected if command == COMMAND_POWER else None,
                    checksum_ok=checksum_ok,
                )
            )
        except (OSError, TimeoutError) as exc:
            results.append(
                BatteryResult(
                    path=device.path,
                    interface=device.interface,
                    transport="hidraw",
                    ok=False,
                    error=f"{exc.__class__.__name__}: {exc}",
                )
            )
    return results


def json_payload(devices: list[HidrawDevice], results: list[BatteryResult], command: int) -> dict[str, object]:
    best = next((result for result in results if result.battery_percent is not None), None)
    return {
        "device": connected_device_label(),
        "protocol": "pulsar-x2v2-report-08",
        "command": f"{command:02x}",
        "battery_percent": best.battery_percent if best else None,
        "battery_millivolts": best.battery_millivolts if best else None,
        "power_connected": best.power_connected if best else None,
        "source": best.path if best else None,
        "transport": best.transport if best else None,
        "devices": [asdict(device) for device in devices],
        "probe_results": [asdict(result) for result in results],
    }


def format_text(results: list[BatteryResult], show_probe: bool) -> str:
    best = next((result for result in results if result.battery_percent is not None), None)
    if best:
        charging = "charging" if best.power_connected else "not charging"
        return (
            f"Pulsar mouse battery: {best.battery_percent}% "
            f"({best.battery_millivolts} mV, {charging})"
        )

    if show_probe:
        lines = ["No battery percentage found. Probe results:"]
        for result in results:
            if result.ok:
                lines.append(
                    f"- {result.path} interface {result.interface or '?'}: {result.raw_hex}"
                )
            else:
                lines.append(
                    f"- {result.path} interface {result.interface or '?'}: {result.error}"
                )
        return "\n".join(lines)

    return "Pulsar mouse battery: unavailable"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read Pulsar mouse battery percentage on Linux."
    )
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--probe", action="store_true", help="include raw probe responses")
    parser.add_argument("--path", action="append", help="specific /dev/hidrawN path to query")
    parser.add_argument(
        "--command",
        default="04",
        help="Pulsar 17-byte report command byte; 04 reads power details",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=READ_TIMEOUT_SECONDS,
        help="seconds to wait for an interrupt response",
    )
    parser.add_argument(
        "--transport",
        choices=["auto", "pyusb", "hidraw"],
        default="auto",
        help="backend to use; pyusb is most reliable when udev grants USB access",
    )
    parser.add_argument("--settings-json", action="store_true", help="print mouse settings JSON")
    parser.add_argument("--buttons-json", action="store_true", help="print onboard button bindings JSON")
    parser.add_argument(
        "--set-button",
        nargs=2,
        metavar=("BUTTON", "ACTION"),
        help="write and verify an onboard binding (for example: side-1 ctrl+c)",
    )
    parser.add_argument(
        "--set-setting",
        nargs=2,
        metavar=("SETTING", "VALUE"),
        help="write and verify polling, debounce, motion-sync, angle-snap, lod, ripple, autosleep, or active-dpi",
    )
    parser.add_argument(
        "--set-dpi",
        metavar="DPI[,DPI...]",
        help="write and verify 1 to 4 DPI stages",
    )
    parser.add_argument(
        "--set-current-dpi",
        type=int,
        metavar="DPI",
        help="set and verify the currently active DPI stage",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    try:
        command = parse_command(args.command)
    except ValueError as exc:
        print(f"Invalid --command: {exc}", file=sys.stderr)
        return 64

    if args.set_button:
        try:
            print(json.dumps(set_button(args.timeout, *args.set_button), indent=2))
            return 0
        except Exception as exc:
            print(f"Failed to set button: {exc}", file=sys.stderr)
            return 1

    if args.set_setting:
        try:
            print(json.dumps(set_setting(args.timeout, *args.set_setting), indent=2))
            return 0
        except Exception as exc:
            print(f"Failed to set mouse setting: {exc}", file=sys.stderr)
            return 1

    if args.set_dpi:
        try:
            dpi_values = [int(value.strip()) for value in args.set_dpi.split(",")]
            print(json.dumps(set_dpi_values(args.timeout, dpi_values), indent=2))
            return 0
        except Exception as exc:
            print(f"Failed to set DPI values: {exc}", file=sys.stderr)
            return 1

    if args.set_current_dpi is not None:
        try:
            print(json.dumps(set_current_dpi(args.timeout, args.set_current_dpi), indent=2))
            return 0
        except Exception as exc:
            print(f"Failed to set current DPI: {exc}", file=sys.stderr)
            return 1

    if args.buttons_json:
        try:
            print(json.dumps(button_payload(read_memory(args.timeout)), indent=2))
            return 0
        except Exception as exc:
            print(f"Failed to read buttons: {exc}", file=sys.stderr)
            return 1

    if args.settings_json:
        try:
            print(json.dumps(settings_payload(args.timeout), indent=2 if args.probe else None))
            return 0
        except Exception as exc:
            print(f"Failed to read settings: {exc}", file=sys.stderr)
            return 1

    discovered = hidraw_devices()
    if args.path:
        by_path = {device.path: device for device in discovered}
        devices = [
            by_path.get(
                path,
                HidrawDevice(path=path, sysfs_path="", interface=None, hid_name=None),
            )
            for path in args.path
        ]
    else:
        devices = default_query_devices(discovered)

    results: list[BatteryResult] = []
    if args.transport in ("auto", "pyusb"):
        pyusb_result = query_pyusb(command, args.timeout)
        results.append(pyusb_result)
        if pyusb_result.battery_percent is not None:
            devices = []
    if devices and args.transport in ("auto", "hidraw"):
        results.extend(probe(devices, command, args.timeout))
    payload = json_payload(devices, results, command)

    if args.json:
        print(json.dumps(payload, indent=2 if args.probe else None))
    else:
        print(format_text(results, args.probe))

    return 0 if payload["battery_percent"] is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
