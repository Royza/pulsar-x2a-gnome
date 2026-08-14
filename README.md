# Pulsar X2A Custom for GNOME

Linux command-line and GNOME Shell controls for the **Pulsar X2A Custom Mouse**.

This project was made for and tested with a Pulsar X2A Custom Mouse on Bazzite
GNOME. It supports the mouse in direct wired mode and through its 1K wireless
receiver.

> [!IMPORTANT]
> This is an independent community project. It is not affiliated with or
> endorsed by Pulsar Gaming Gears.

## Tested hardware and desktop

| Component | Tested configuration |
| --- | --- |
| Mouse | Pulsar X2A Custom Mouse |
| Wired USB | `3554:f507` (`Pulsar Mouse IR update`) |
| Wireless receiver | `3554:f508` (`Pulsar 1K dongle update`) |
| Desktop | Bazzite GNOME, GNOME Shell 50 |
| Protocol | Nordic 17-byte HID report, interface 1 |

Other Pulsar mice using the same USB IDs and Nordic memory layout may work, but
they have not been validated by this project. Do not assume compatibility from
the product name alone.

## Features

- Manual battery percentage, voltage, and charging-state refresh
- Wired and wireless device discovery
- DPI stage display and direct 400/800/1600/3200 DPI selection
- Polling rate, debounce, Motion Sync, Angle Snap, lift-off distance, ripple,
  and autosleep controls
- Onboard mappings for wheel-click and all four X2A side buttons
- Keyboard mappings with Ctrl, Alt, Shift, and Super modifiers
- GNOME pointer acceleration and speed shortcuts
- Checksummed mouse-memory writes with read-back verification
- Manual-only hardware access to prevent periodic input interruptions
- hidraw preference for settings access, avoiding USB driver detachment

The four side-button records are presented as:

| UI label | CLI identifier | Memory address |
| --- | --- | --- |
| Side (Front Left) | `side-1` | `0x6c` |
| Side (Back Left) | `side-2` | `0x70` |
| Side (Back Right) | `side-3` | `0x78` |
| Side (Front Right) | `side-4` | `0x7c` |

## Installation

### 1. Install the CLI

Clone the repository and install the Python package for the current user:

```sh
git clone <repository-url>
cd pulsar-x2a-gnome
python3 -m pip install --user .
```

Alternatively, run `./pulsar-battery` directly from the checkout after
installing PyUSB:

```sh
python3 -m pip install --user pyusb
./pulsar-battery --settings-json
```

### 2. Install device permissions

```sh
sudo cp rules/99-pulsar-mouse.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Unplug and reconnect the mouse or wireless receiver afterward.

The rule covers both tested USB IDs and uses `uaccess` for the active desktop
session. It also permits the `wheel` group as a Bazzite/Fedora fallback.

### 3. Install the GNOME Shell extension

```sh
mkdir -p ~/.local/share/gnome-shell/extensions
cp -r gnome-extension/pulsar-x2a@bazzite.local \
  ~/.local/share/gnome-shell/extensions/
gnome-extensions enable pulsar-x2a@bazzite.local
```

Log out and back in after installing or replacing the extension. GNOME Shell
caches extension JavaScript and cannot reliably reload it in place.

## GNOME extension usage

The extension never contacts the mouse on startup or on a timer.

- **Refresh All** reads battery and mouse settings.
- **Load Mouse Settings** reads settings without a separate battery refresh.
- **Mouse Settings** shows the latest values.
- **Adjust Mouse Settings** is a section heading; each setting beneath it is a
  first-level submenu.
- **Button Bindings** is a section heading; each physical button beneath it is
  a first-level submenu.

GNOME Shell does not reliably support submenus nested inside other submenus.
The flat menu layout is intentional.

### Assign a keyboard combination

1. Open the desired wheel or side-button menu.
2. Enable any Ctrl, Alt, Shift, or Super switches.
3. Enter one supported key name, such as `A`, `F5`, `Tab`, or `Delete`.
4. Select **Set Binding**.

The mouse format supports modifier keys plus one ordinary key. It does not
store multi-key sequences or macros.

## CLI usage

Read battery information:

```sh
pulsar-battery
pulsar-battery --json --probe
```

Read settings and button mappings:

```sh
pulsar-battery --settings-json
pulsar-battery --buttons-json
```

Change performance settings:

```sh
pulsar-battery --set-current-dpi 1600
pulsar-battery --set-setting polling 500
pulsar-battery --set-setting debounce 3
pulsar-battery --set-setting motion-sync off
pulsar-battery --set-setting angle-snap off
pulsar-battery --set-setting lod 1
pulsar-battery --set-setting ripple off
pulsar-battery --set-setting autosleep 60
```

Replace the complete DPI stage list:

```sh
pulsar-battery --set-dpi 400,800,1600,3200
```

Map buttons:

```sh
pulsar-battery --set-button side-1 back
pulsar-battery --set-button side-2 ctrl+c
pulsar-battery --set-button side-3 super+tab
pulsar-battery --set-button wheel-click dpi-cycle
```

Supported mouse actions are `disabled`, `left-click`, `right-click`,
`wheel-click`, `back`, `forward`, `dpi+`, `dpi-`, and `dpi-cycle`.

## Safety and recovery

Settings and button commands write to onboard mouse memory. The tool computes
the protocol checksum, reads the record back, and reports failure if it does not
match. Even so:

- Save `pulsar-battery --buttons-json` before changing bindings.
- Change one binding at a time until the physical layout is confirmed.
- Keep a second pointing device available when experimenting with primary
  button mappings.
- Wired mode is preferable while testing repeated configuration changes.
- Validate the saved mappings wirelessly afterward if that is the normal mode.

## How it works

The X2A configuration interface uses 17-byte HID reports with report ID `0x08`.
Battery status is command `0x04`; settings use the flat onboard memory map via
commands `0x07` and `0x08`. Each stored value or button record has a checksum
derived from `0x55 - sum(record)`.

GNOME and UPower do not receive a standard mouse power-supply device from this
hardware, so the extension reads battery data directly instead of integrating
with `/sys/class/power_supply`.

## Development

Run the hardware-independent tests and syntax checks:

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile pulsar_battery/*.py
node --check --input-type=module \
  < gnome-extension/pulsar-x2a@bazzite.local/extension.js
```

Hardware-writing tests are intentionally not run in CI.

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and
[CHANGELOG.md](CHANGELOG.md) for project policies and history.

## Related work

- [`packerlschupfer/pulsar-mouse-linux`](https://github.com/packerlschupfer/pulsar-mouse-linux)
- [`andrewrabert/python-pulsar-mouse-tool`](https://github.com/andrewrabert/python-pulsar-mouse-tool)

These projects informed the Nordic protocol implementation and broader Pulsar
Linux support.

## License

MIT. See [LICENSE](LICENSE).
