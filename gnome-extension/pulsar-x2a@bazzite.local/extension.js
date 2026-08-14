import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const STALE_SECONDS = 600;

const PulsarBatteryIndicator = GObject.registerClass(
class PulsarBatteryIndicator extends PanelMenu.Button {
    _init(extensionPath) {
        super._init(0.0, 'Pulsar Battery');

        this._extensionPath = extensionPath;
        this._running = false;
        this._settingsRunning = false;
        this._writeRunning = false;
        this._stopped = false;
        this._cancellable = new Gio.Cancellable();
        this._staleTimeoutId = 0;
        this._lastBatteryRefresh = null;
        this._lastPercent = null;
        this._lastConnected = null;
        this._notifiedLow = false;
        this._notifiedCritical = false;
        this._mouseSettings = new Gio.Settings({
            schema_id: 'org.gnome.desktop.peripherals.mouse',
        });

        this._label = new St.Label({
            text: 'Pulsar --',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this.add_child(this._label);

        this._summaryItem = this._addInfoItem('Summary', '--');
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        const refreshItem = new PopupMenu.PopupMenuItem('Refresh All');
        refreshItem.connect('activate', () => this._refresh());
        this.menu.addMenuItem(refreshItem);

        this._batterySection = new PopupMenu.PopupSubMenuMenuItem('Battery Details');
        this.menu.addMenuItem(this._batterySection);
        this._batteryItem = this._addInfoItem('Battery', '--', this._batterySection.menu);
        this._voltageItem = this._addInfoItem('Voltage', '--', this._batterySection.menu);
        this._statusItem = this._addInfoItem('Status', '--', this._batterySection.menu);
        this._sourceItem = this._addInfoItem('Source', '--', this._batterySection.menu);
        this._updatedItem = this._addInfoItem('Updated', '--', this._batterySection.menu);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const settingsItem = new PopupMenu.PopupMenuItem('Load Mouse Settings');
        settingsItem.connect('activate', () => this._loadSettings());
        this.menu.addMenuItem(settingsItem);

        this._settingsSection = new PopupMenu.PopupSubMenuMenuItem('Mouse Settings');
        this.menu.addMenuItem(this._settingsSection);
        this._dpiItem = this._addInfoItem('DPI', '--', this._settingsSection.menu);
        this._pollingItem = this._addInfoItem('Polling', '--', this._settingsSection.menu);
        this._debounceItem = this._addInfoItem('Debounce', '--', this._settingsSection.menu);
        this._motionItem = this._addInfoItem('Motion Sync', '--', this._settingsSection.menu);
        this._angleItem = this._addInfoItem('Angle Snap', '--', this._settingsSection.menu);
        this._lodItem = this._addInfoItem('LOD', '--', this._settingsSection.menu);
        this._autosleepItem = this._addInfoItem('Autosleep', '--', this._settingsSection.menu);
        this._settingsUpdatedItem = this._addInfoItem('Updated', '--', this._settingsSection.menu);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._addSectionHeader('Adjust Mouse Settings');
        this._settingControls = new Map();
        this._addChoiceControl(
            'DPI',
            'current-dpi',
            ['400', '800', '1600', '3200'],
            value => this._setCurrentDpi(value)
        );
        this._addChoiceControl('Active DPI Stage', 'active-dpi', ['1', '2', '3', '4']);
        this._addChoiceControl('Polling', 'polling', ['125', '250', '500', '1000']);
        this._addChoiceControl(
            'Debounce',
            'debounce',
            ['0', '1', '2', '3', '4', '5', '8', '10', '15', '20', '30']
        );
        this._addChoiceControl('Motion Sync', 'motion-sync', ['on', 'off']);
        this._addChoiceControl('Angle Snap', 'angle-snap', ['on', 'off']);
        this._addChoiceControl('LOD', 'lod', ['1', '2']);
        this._addChoiceControl('Ripple', 'ripple', ['on', 'off']);
        this._addChoiceControl(
            'Autosleep',
            'autosleep',
            ['10', '30', '60', '120', '300', '600']
        );

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._addSectionHeader('Button Bindings');
        this._buttonItems = new Map();
        this._buttonModifiers = new Map();
        for (const [name, label] of [
            ['wheel-click', 'Wheel Click'],
            ['side-1', 'Side (Front Left)'],
            ['side-2', 'Side (Back Left)'],
            ['side-3', 'Side (Back Right)'],
            ['side-4', 'Side (Front Right)'],
        ]) {
            const buttonMenu = new PopupMenu.PopupSubMenuMenuItem(`${label}: --`);
            this.menu.addMenuItem(buttonMenu);
            this._buttonItems.set(name, {label, menu: buttonMenu});
            for (const [actionLabel, action] of [
                ['Disable', 'disabled'],
                ['Back', 'back'],
                ['Forward', 'forward'],
                ['Wheel Click', 'wheel-click'],
                ['DPI Cycle', 'dpi-cycle'],
            ]) {
                const actionItem = new PopupMenu.PopupMenuItem(actionLabel);
                actionItem.connect('activate', () => this._setButton(name, action));
                buttonMenu.menu.addMenuItem(actionItem);
            }
            buttonMenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
            const modifiers = {ctrl: false, alt: false, shift: false, super: false};
            this._buttonModifiers.set(name, modifiers);
            for (const [modifier, label] of [
                ['ctrl', 'Ctrl'],
                ['alt', 'Alt'],
                ['shift', 'Shift'],
                ['super', 'Super'],
            ]) {
                const toggle = new PopupMenu.PopupSwitchMenuItem(label, false);
                toggle.connect('toggled', (_item, state) => {
                    modifiers[modifier] = state;
                });
                buttonMenu.menu.addMenuItem(toggle);
            }
            this._addTextControl(
                buttonMenu.menu,
                'Key: A, F5, Tab, Delete…',
                'Set Binding',
                value => {
                    const prefix = ['ctrl', 'alt', 'shift', 'super']
                        .filter(modifier => modifiers[modifier]);
                    this._setButton(name, [...prefix, value.toLowerCase()].join('+'));
                }
            );
        }

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._pointerSection = new PopupMenu.PopupSubMenuMenuItem('Pointer Controls');
        this.menu.addMenuItem(this._pointerSection);
        this._accelItem = this._addInfoItem('Accel', '--', this._pointerSection.menu);
        this._speedItem = this._addInfoItem('Speed', '--', this._pointerSection.menu);

        const desktopRefreshItem = new PopupMenu.PopupMenuItem('Refresh Pointer Settings');
        desktopRefreshItem.connect('activate', () => this._updatePointerMenu());
        this._pointerSection.menu.addMenuItem(desktopRefreshItem);

        const gamingItem = new PopupMenu.PopupMenuItem('Set Gaming Pointer');
        gamingItem.connect('activate', () => this._setPointerMode('flat', 0.0));
        this._pointerSection.menu.addMenuItem(gamingItem);

        const adaptiveItem = new PopupMenu.PopupMenuItem('Set Adaptive Accel');
        adaptiveItem.connect('activate', () => this._setAccelProfile('adaptive'));
        this._pointerSection.menu.addMenuItem(adaptiveItem);

        const speedItem = new PopupMenu.PopupMenuItem('Reset Pointer Speed');
        speedItem.connect('activate', () => this._setPointerSpeed(0.0));
        this._pointerSection.menu.addMenuItem(speedItem);

        this._updatePointerMenu();
    }

    start() {
        this._stopped = false;
        this._setInfoValue(this._summaryItem, 'manual refresh');
    }

    stop() {
        this._stopped = true;
        this._cancellable.cancel();
        if (this._staleTimeoutId) {
            GLib.source_remove(this._staleTimeoutId);
            this._staleTimeoutId = 0;
        }
    }

    _commandPath() {
        const localBin = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'pulsar-battery']);
        if (GLib.file_test(localBin, GLib.FileTest.IS_EXECUTABLE))
            return localBin;

        return GLib.build_filenamev([this._extensionPath, '..', '..', 'pulsar-battery']);
    }

    _refresh() {
        if (this._running)
            return;

        this._running = true;
        this._runCommand(
            [this._commandPath(), '--json', '--timeout', '1.5'],
            (ok, stdout) => {
                this._running = false;
                if (this._stopped)
                    return;
                if (!ok) {
                    this._setUnavailable();
                    this._loadSettings();
                    return;
                }

                try {
                    const payload = JSON.parse(stdout);
                    const percent = payload.battery_percent;
                    if (Number.isInteger(percent)) {
                        this._label.set_text(`Pulsar ${percent}%`);
                        if (percent < 10)
                            this._label.add_style_class_name('pulsar-battery-low');
                        else
                            this._label.remove_style_class_name('pulsar-battery-low');
                        this._updateMenu(payload);
                    } else {
                        this._setUnavailable();
                    }
                } catch (error) {
                    this._setUnavailable();
                }
                this._loadSettings();
            }
        );
    }

    _runCommand(argv, callback) {
        let proc;
        try {
            proc = Gio.Subprocess.new(
                argv,
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
            );
        } catch (error) {
            callback(false, '', `${error}`);
            return;
        }

        proc.communicate_utf8_async(null, this._cancellable, (source, result) => {
            try {
                const [communicated, stdout, stderr] = source.communicate_utf8_finish(result);
                callback(communicated && source.get_exit_status() === 0, stdout, stderr);
            } catch (error) {
                callback(false, '', `${error}`);
            }
        });
    }

    _setUnavailable() {
        this._label.set_text('Pulsar --');
        this._label.remove_style_class_name('pulsar-battery-low');
        this._setInfoValue(this._batteryItem, '--');
        this._setInfoValue(this._voltageItem, '--');
        this._setInfoValue(this._statusItem, '--');
        this._setInfoValue(this._sourceItem, '--');
        this._setInfoValue(this._updatedItem, '--');
        this._setInfoValue(this._summaryItem, '--');
    }

    _addInfoItem(name, value, menu = this.menu) {
        const item = new PopupMenu.PopupMenuItem(`${name}: ${value}`, {
            reactive: false,
            can_focus: false,
        });
        item._pulsarName = name;
        menu.addMenuItem(item);
        return item;
    }

    _setInfoValue(item, value) {
        item.label.set_text(`${item._pulsarName}: ${value}`);
    }

    _addSectionHeader(label) {
        const item = new PopupMenu.PopupMenuItem(label, {
            reactive: false,
            can_focus: false,
        });
        item.label.add_style_class_name('pulsar-section-heading');
        this.menu.addMenuItem(item);
    }

    _addChoiceControl(label, setting, values, callback = null) {
        const submenu = new PopupMenu.PopupSubMenuMenuItem(`${label}: --`);
        this.menu.addMenuItem(submenu);
        this._settingControls.set(setting, {label, submenu});
        for (const value of values) {
            const item = new PopupMenu.PopupMenuItem(value);
            item.connect('activate', () => {
                if (callback)
                    callback(value);
                else
                    this._setMouseSetting(setting, value, label);
            });
            submenu.menu.addMenuItem(item);
        }
    }

    _addTextControl(menu, hint, buttonLabel, callback) {
        const row = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        const entry = new St.Entry({
            hint_text: hint,
            can_focus: true,
            x_expand: true,
        });
        const button = new St.Button({
            label: buttonLabel,
            can_focus: true,
            style_class: 'button pulsar-apply-button',
        });
        const apply = () => {
            const value = entry.get_text().trim();
            if (value)
                callback(value);
        };
        button.connect('clicked', apply);
        entry.clutter_text.connect('activate', apply);
        row.add_child(entry);
        row.add_child(button);
        menu.addMenuItem(row);
    }

    _loadSettings() {
        if (this._settingsRunning)
            return;
        this._settingsRunning = true;
        this._setInfoValue(this._settingsUpdatedItem, 'reading...');
        this._readSettingsOnce((success, firstError) => {
            if (this._stopped)
                return;
            if (success) {
                this._settingsRunning = false;
                return;
            }
            this._setInfoValue(this._settingsUpdatedItem, 'retrying...');
            GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
                if (this._stopped)
                    return GLib.SOURCE_REMOVE;
                this._readSettingsOnce((retrySuccess, retryError) => {
                    this._settingsRunning = false;
                    if (!retrySuccess) {
                        this._setSettingsUnavailable();
                        Main.notify(
                            'Pulsar mouse settings',
                            retryError || firstError || 'Could not read mouse settings'
                        );
                    }
                });
                return GLib.SOURCE_REMOVE;
            });
        });
    }

    _readSettingsOnce(callback) {
        this._runCommand(
            [this._commandPath(), '--settings-json', '--timeout', '3'],
            (ok, stdout, stderr) => {
                if (!ok || this._stopped) {
                    callback(false, stderr?.trim() || 'Settings command failed');
                    return;
                }
                try {
                    this._updateSettingsMenu(JSON.parse(stdout));
                    callback(true, '');
                } catch (error) {
                    callback(false, `Invalid settings response: ${error.message}`);
                }
            }
        );
    }

    _setSettingsUnavailable() {
        this._setInfoValue(this._dpiItem, '--');
        this._setInfoValue(this._pollingItem, '--');
        this._setInfoValue(this._debounceItem, '--');
        this._setInfoValue(this._motionItem, '--');
        this._setInfoValue(this._angleItem, '--');
        this._setInfoValue(this._lodItem, '--');
        this._setInfoValue(this._autosleepItem, '--');
        this._setInfoValue(this._settingsUpdatedItem, 'unavailable');
        for (const {label, menu} of this._buttonItems.values())
            menu.label.set_text(`${label}: --`);
    }

    _updateMenu(payload) {
        const percent = payload.battery_percent;
        const millivolts = payload.battery_millivolts;
        const connected = payload.power_connected;
        const source = payload.transport || payload.source || '--';

        this._setInfoValue(this._batteryItem, `${percent}%`);
        this._setInfoValue(
            this._voltageItem,
            Number.isInteger(millivolts) ? `${millivolts} mV` : '--'
        );
        this._setInfoValue(
            this._statusItem,
            connected === true ? 'charging/connected' : 'not charging'
        );
        this._setInfoValue(this._sourceItem, source);
        this._setInfoValue(this._updatedItem, this._formatTime());
        this._lastBatteryRefresh = GLib.DateTime.new_now_local();
        this._scheduleStaleCheck();
        this._updateSummary();
        this._maybeNotifyBattery(percent, connected);
    }

    _updateSettingsMenu(payload) {
        const modes = Array.isArray(payload.dpi_modes) ? payload.dpi_modes : [];
        const active = modes.find(mode => mode.active);
        const dpiSummary = modes
            .map(mode => {
                const dpi = Number.isInteger(mode.dpi) ? `${mode.dpi}` : '?';
                return mode.active ? `${dpi}*` : dpi;
            })
            .join(' / ');
        const lod = payload.lod || {};

        this._setInfoValue(
            this._dpiItem,
            active && Number.isInteger(active.dpi) ? `${active.dpi} DPI (${dpiSummary})` : dpiSummary || '--'
        );
        this._setInfoValue(
            this._pollingItem,
            Number.isInteger(payload.polling_rate_hz) ? `${payload.polling_rate_hz} Hz` : '--'
        );
        this._setInfoValue(
            this._debounceItem,
            Number.isInteger(payload.debounce_milliseconds) ? `${payload.debounce_milliseconds} ms` : '--'
        );
        this._setInfoValue(this._motionItem, this._onOff(payload.motion_sync_enabled));
        this._setInfoValue(this._angleItem, this._onOff(payload.angle_snapping_enabled));
        this._setInfoValue(
            this._lodItem,
            Number.isInteger(lod.mm) ? `${lod.mm} mm, ripple ${this._onOff(lod.ripple_enabled)}` : '--'
        );
        this._setInfoValue(
            this._autosleepItem,
            Number.isInteger(payload.autosleep_seconds) ? `${payload.autosleep_seconds} sec` : '--'
        );
        this._setInfoValue(this._settingsUpdatedItem, this._formatTime());
        const controlValues = {
            'current-dpi': active?.dpi,
            'active-dpi': Number.isInteger(payload.active_dpi_mode)
                ? payload.active_dpi_mode + 1
                : null,
            polling: payload.polling_rate_hz,
            debounce: payload.debounce_milliseconds,
            'motion-sync': this._onOff(payload.motion_sync_enabled),
            'angle-snap': this._onOff(payload.angle_snapping_enabled),
            lod: lod.mm,
            ripple: this._onOff(lod.ripple_enabled),
            autosleep: payload.autosleep_seconds,
        };
        for (const [setting, control] of this._settingControls) {
            const value = controlValues[setting];
            control.submenu.label.set_text(
                `${control.label}: ${value ?? '--'}`
            );
        }
        const buttons = Array.isArray(payload.buttons) ? payload.buttons : [];
        for (const [name, item] of this._buttonItems) {
            const binding = buttons.find(button => button.button === name);
            item.menu.label.set_text(`${item.label}: ${binding?.action || '--'}`);
        }
        this._updateSummary();
    }

    _setButton(name, action) {
        const item = this._buttonItems.get(name);
        if (!item || this._writeRunning)
            return;

        this._writeRunning = true;
        item.menu.label.set_text(`${item.label}: writing...`);
        this._runCommand(
            [this._commandPath(), '--set-button', name, action, '--timeout', '3'],
            (ok, _stdout, stderr) => {
                this._writeRunning = false;
                if (this._stopped)
                    return;
                if (!ok) {
                    item.menu.label.set_text(`${item.label}: write failed`);
                    Main.notify(
                        'Pulsar button mapping',
                        stderr?.trim() || `Could not map ${item.label}`
                    );
                    return;
                }
                Main.notify('Pulsar button mapping', `${item.label} mapped to ${action}`);
                this._loadSettings();
            }
        );
    }

    _setMouseSetting(setting, value, label) {
        if (this._writeRunning)
            return;
        this._writeRunning = true;
        this._runCommand(
            [this._commandPath(), '--set-setting', setting, value, '--timeout', '3'],
            (ok, _stdout, stderr) => {
                this._writeRunning = false;
                if (this._stopped)
                    return;
                if (!ok) {
                    Main.notify(
                        'Pulsar mouse settings',
                        stderr?.trim() || `Could not update ${label}`
                    );
                    return;
                }
                Main.notify('Pulsar mouse settings', `${label} set to ${value}`);
                this._loadSettings();
            }
        );
    }

    _setDpiValues(value) {
        if (this._writeRunning)
            return;
        this._writeRunning = true;
        this._runCommand(
            [this._commandPath(), '--set-dpi', value, '--timeout', '3'],
            (ok, _stdout, stderr) => {
                this._writeRunning = false;
                if (this._stopped)
                    return;
                if (!ok) {
                    Main.notify(
                        'Pulsar mouse settings',
                        stderr?.trim() || 'Could not update DPI stages'
                    );
                    return;
                }
                Main.notify('Pulsar mouse settings', `DPI stages set to ${value}`);
                this._loadSettings();
            }
        );
    }

    _setCurrentDpi(value) {
        if (this._writeRunning)
            return;
        this._writeRunning = true;
        this._runCommand(
            [this._commandPath(), '--set-current-dpi', value, '--timeout', '3'],
            (ok, _stdout, stderr) => {
                this._writeRunning = false;
                if (this._stopped)
                    return;
                if (!ok) {
                    Main.notify(
                        'Pulsar mouse settings',
                        stderr?.trim() || 'Could not update DPI'
                    );
                    return;
                }
                Main.notify('Pulsar mouse settings', `DPI set to ${value}`);
                this._loadSettings();
            }
        );
    }

    _onOff(value) {
        if (value === true)
            return 'on';
        if (value === false)
            return 'off';
        return '--';
    }

    _updateSummary() {
        const battery = this._batteryItem.label.get_text().replace('Battery: ', '');
        const dpi = this._dpiItem.label.get_text().replace('DPI: ', '');
        const polling = this._pollingItem.label.get_text().replace('Polling: ', '');
        const parts = [battery];

        if (dpi && dpi !== '--')
            parts.push(dpi.split(' ')[0] + ' DPI');
        if (polling && polling !== '--')
            parts.push(polling);

        this._setInfoValue(this._summaryItem, parts.join(' | '));
    }

    _scheduleStaleCheck() {
        if (this._staleTimeoutId)
            GLib.source_remove(this._staleTimeoutId);

        this._staleTimeoutId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            STALE_SECONDS,
            () => {
                this._markStaleIfNeeded();
                return GLib.SOURCE_REMOVE;
            }
        );
    }

    _markStaleIfNeeded() {
        this._staleTimeoutId = 0;
        if (!this._lastBatteryRefresh)
            return;

        const now = GLib.DateTime.new_now_local();
        const elapsed = now.difference(this._lastBatteryRefresh) / 1000000;
        if (elapsed >= STALE_SECONDS) {
            const updated = this._updatedItem.label.get_text().replace('Updated: ', '');
            if (updated && !updated.includes('stale'))
                this._setInfoValue(this._updatedItem, `${updated} stale`);
            this._updateSummary();
        }
    }

    _maybeNotifyBattery(percent, connected) {
        if (!Number.isInteger(percent))
            return;

        if (percent > 20)
            this._notifiedLow = false;
        if (percent >= 10)
            this._notifiedCritical = false;

        if (percent < 10 && !this._notifiedCritical) {
            Main.notify('Pulsar battery critical', `Mouse battery is ${percent}%`);
            this._notifiedCritical = true;
            this._notifiedLow = true;
        } else if (percent < 20 && !this._notifiedLow) {
            Main.notify('Pulsar battery low', `Mouse battery is ${percent}%`);
            this._notifiedLow = true;
        }

        if (this._lastConnected !== null && connected !== this._lastConnected) {
            Main.notify(
                'Pulsar power state changed',
                connected ? 'Mouse reports connected/charging' : 'Mouse reports not charging'
            );
        }

        this._lastConnected = connected;
        this._lastPercent = percent;
    }

    _updatePointerMenu() {
        try {
            this._setInfoValue(this._accelItem, this._mouseSettings.get_string('accel-profile'));
            this._setInfoValue(this._speedItem, this._mouseSettings.get_double('speed').toFixed(2));
        } catch (error) {
            this._setInfoValue(this._accelItem, '--');
            this._setInfoValue(this._speedItem, '--');
        }
    }

    _setPointerMode(accelProfile, speed) {
        try {
            this._mouseSettings.set_string('accel-profile', accelProfile);
            this._mouseSettings.set_double('speed', speed);
        } catch (error) {
            Main.notify('Pulsar pointer settings', 'Could not update GNOME pointer settings');
        }

        this._updatePointerMenu();
    }

    _setAccelProfile(accelProfile) {
        try {
            this._mouseSettings.set_string('accel-profile', accelProfile);
        } catch (error) {
            Main.notify('Pulsar pointer settings', 'Could not update GNOME pointer settings');
        }

        this._updatePointerMenu();
    }

    _setPointerSpeed(speed) {
        try {
            this._mouseSettings.set_double('speed', speed);
        } catch (error) {
            Main.notify('Pulsar pointer settings', 'Could not update GNOME pointer settings');
        }

        this._updatePointerMenu();
    }

    _formatTime() {
        const now = GLib.DateTime.new_now_local();
        return now.format('%H:%M');
    }
});

export default class PulsarBatteryExtension extends Extension {
    enable() {
        this._indicator = new PulsarBatteryIndicator(this.dir.get_path());
        Main.panel.addToStatusArea(this.uuid, this._indicator);
        this._indicator.start();
    }

    disable() {
        this._indicator?.stop();
        this._indicator?.destroy();
        this._indicator = null;
    }
}
