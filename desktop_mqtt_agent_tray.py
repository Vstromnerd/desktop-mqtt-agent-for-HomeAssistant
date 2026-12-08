"""
Desktop MQTT Agent for Home Assistant - tray icon and settings window (Windows and Linux).

The tray app is a separate, optional program: the agent keeps running without it.
It reads status.json (written by the agent every round) and edits config.ini;
the agent notices the changed file and applies it within a few seconds.

Usage:
    pythonw desktop_mqtt_agent_tray.py              # tray icon
    pythonw desktop_mqtt_agent_tray.py --settings   # tray icon + open the settings
Starting it a second time opens the settings window of the running copy.
"""

import argparse
import getpass
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QIcon, QPainter,
                           QPainterPath, QPalette, QPen, QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QScrollArea,
                               QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QSystemTrayIcon, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

import desktop_mqtt_agent as core

CONFIG_FILE = core.BASE_DIR / "config.ini"
TASK_NAME = "Desktop MQTT Agent"            # Windows scheduled task (name kept for upgrades)
SERVICE = "desktop-mqtt-agent.service"      # Linux systemd user service
INSTANCE_NAME = f"desktop_mqtt_agent_tray_{getpass.getuser()}"

COLORS = {"connected": "#2e9e5b", "connecting": "#e0a020",
          "error": "#d04437", "stopped": "#8a8f98"}
STATUS_TEXT = {"connected": "Connected", "connecting": "Connecting…",
               "error": "Not connected", "stopped": "Agent is not running"}


# --------------------------------------------------------------------------- #
# Agent status, config.ini and the agent process
# --------------------------------------------------------------------------- #
def read_status():
    """(state, data): state is connected / connecting / error / stopped."""
    try:
        data = json.loads(core.STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    running = False
    pid = data.get("pid")
    if pid:
        try:
            proc = psutil.Process(pid)
            running = proc.is_running() and any(
                "desktop_mqtt_agent.py" in part for part in proc.cmdline())
        except (psutil.Error, OSError):
            running = False
    if not running:
        return "stopped", data
    if data.get("connected"):
        return "connected", data
    return ("error" if data.get("last_error") else "connecting"), data


def save_config(path: Path, updates, sections):
    """Writes the changed values into config.ini and keeps comments and order.

    updates: {section: {key: value}}; sections: {section: [(name, value)]} replaces
    those whole sections ([commands], [tray_actions]).
    """
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    pending = {sec: dict(values) for sec, values in updates.items()}
    for sec, items in sections.items():
        pending[sec] = {name: value for name, value in items}
    out, section = [], None

    def flush(sec):
        rest = pending.pop(sec, {})
        if not rest:
            return
        # insert before the blank lines that separate this section from the next
        idx = len(out)
        while idx > 0 and not out[idx - 1].strip():
            idx -= 1
        out[idx:idx] = [f"{k} = {v}" for k, v in rest.items()]

    for line in lines:
        header = re.match(r"\s*\[([^\]]+)\]", line)
        if header:
            if section is not None:
                flush(section)
            section = header.group(1).strip().lower()
            out.append(line)
            continue
        if section in sections:
            if re.match(r"\s*[^;#\s].*=", line):  # old lines: replaced below
                continue
            out.append(line)
            continue
        item = re.match(r"\s*([^=;#\s][^=]*?)\s*=", line)
        key = item.group(1).strip().lower() if item else None
        if key and key in pending.get(section, {}):
            out.append(f"{key} = {pending[section].pop(key)}")
        else:
            out.append(line)
    if section is not None:
        flush(section)
    for sec, rest in list(pending.items()):
        if rest:
            if out and out[-1].strip():
                out.append("")
            out.append(f"[{sec}]")
            out.extend(f"{k} = {v}" for k, v in rest.items())

    text = "\n".join(out) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    if not core.IS_WINDOWS:
        os.chmod(tmp, 0o600)  # the password may be in here on Linux
    try:
        os.replace(tmp, path)
    except OSError:  # Windows: the agent happened to be reading it
        path.write_text(text, encoding="utf-8")
        tmp.unlink(missing_ok=True)


def stored_password(cfg):
    if core.IS_WINDOWS:
        return core.get_password(cfg)
    return cfg.get("mqtt", "password")


def _stop_old_copy(data):
    """Ends an agent that the task/service didn't start (e.g. started by hand)."""
    pid = data.get("pid")
    if not pid:
        return
    try:
        proc = psutil.Process(pid)
        if any("desktop_mqtt_agent.py" in part for part in proc.cmdline()):
            proc.terminate()
            proc.wait(5)
    except (psutil.Error, OSError):
        pass


def restart_agent():
    """Restarts the agent through the scheduled task / systemd service."""
    state, data = read_status()
    if state != "stopped":
        _stop_old_copy(data)
    if core.IS_WINDOWS:
        flags = core.CREATE_NO_WINDOW
        subprocess.run(["schtasks", "/End", "/TN", TASK_NAME], capture_output=True,
                       creationflags=flags, timeout=15)
        res = subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME], capture_output=True,
                             creationflags=flags, timeout=15)
        if res.returncode == 0:
            return
    else:
        res = subprocess.run(["systemctl", "--user", "restart", SERVICE],
                             capture_output=True, timeout=30)
        if res.returncode == 0:
            return
    # No task or service (started by hand): start a copy directly.
    exe = sys.executable
    if core.IS_WINDOWS and exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"
    kwargs = ({"creationflags": 0x00000008 | core.CREATE_NO_WINDOW} if core.IS_WINDOWS
              else {"start_new_session": True})
    subprocess.Popen([exe, str(core.BASE_DIR / "desktop_mqtt_agent.py")],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     cwd=str(core.BASE_DIR), **kwargs)


def test_connection(host, port, user, password, timeout=6):
    """Tries to log in on the broker. Returns (ok, message)."""
    import paho.mqtt.client as mqtt
    done, result = threading.Event(), {}

    def on_connect(client, userdata, flags, reason_code, properties):
        result["rc"] = reason_code
        done.set()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"{core.APP_SLUG}_test_{os.getpid()}")
    client.on_connect = on_connect
    if user:
        client.username_pw_set(user, password)
    try:
        client.connect(host, port, 10)
    except OSError as exc:
        return False, f"Broker not reachable: {exc}"
    client.loop_start()
    done.wait(timeout)
    client.disconnect()
    client.loop_stop()
    rc = result.get("rc")
    if rc is None:
        return False, "No answer from the broker"
    if rc.is_failure:
        return False, f"Login refused: {rc}"
    return True, "Connection and login OK"


TRAY_STATE_FILE = core.BASE_DIR / ".tray_state.json"


def tray_setting(key, default=True):
    """[tray] settings: always_visible, check_updates (both on by default)."""
    cfg = core.load_config(CONFIG_FILE)
    if not cfg.has_section("tray"):
        return default
    return cfg.getboolean("tray", key, fallback=default)


def tray_should_be_visible():
    return tray_setting("always_visible")


def _set_windows_tray_promoted(promoted):
    """Windows 11 keeps new tray icons under the ^ arrow. Each icon has a key under
    HKCU\\Control Panel\\NotifyIconSettings; IsPromoted = 1 shows it in the taskbar.
    Returns True when our icon's key was found."""
    import winreg
    found = False
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings")
    except OSError:
        return False  # Windows 10: no such setting
    with root:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(root, name, 0,
                                    winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                    try:
                        tip = str(winreg.QueryValueEx(key, "InitialTooltip")[0])
                        path = str(winreg.QueryValueEx(key, "ExecutablePath")[0])
                    except OSError:
                        continue
                    if path.lower().endswith("pythonw.exe") and tip.startswith(core.APP_SHORT):
                        winreg.SetValueEx(key, "IsPromoted", 0, winreg.REG_DWORD,
                                          1 if promoted else 0)
                        found = True
            except OSError:
                continue
    return found


def apply_tray_visibility():
    """Show (or hide) the tray icon in the taskbar once per change of the setting,
    so hiding it by hand later is respected. Returns True when done."""
    if not core.IS_WINDOWS:
        return True
    want = tray_should_be_visible()
    try:
        state = json.loads(TRAY_STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if state.get("promoted") == want:
        return True
    if not _set_windows_tray_promoted(want):
        return False  # key not there yet (Windows writes it shortly after the icon appears)
    state["promoted"] = want
    try:
        TRAY_STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass
    return True


def make_icon(state, size=64):
    """A small monitor whose screen shows the status colour."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 64
    frame = QColor("#3b4048")
    p.setPen(Qt.NoPen)
    p.setBrush(frame)
    p.drawRoundedRect(4 * s, 8 * s, 56 * s, 38 * s, 6 * s, 6 * s)
    p.drawRect(28 * s, 46 * s, 8 * s, 6 * s)
    p.drawRoundedRect(18 * s, 52 * s, 28 * s, 5 * s, 2 * s, 2 * s)
    p.setBrush(QColor(COLORS[state]))
    p.drawRoundedRect(8 * s, 12 * s, 48 * s, 30 * s, 3 * s, 3 * s)
    # a small "signal" mark on the screen
    pen = QPen(QColor("white"), 3.2 * s, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.arcMoveTo(20 * s, 17 * s, 24 * s, 24 * s, 45)
    path.arcTo(20 * s, 17 * s, 24 * s, 24 * s, 45, 90)
    p.drawPath(path)
    path = QPainterPath()
    path.arcMoveTo(26 * s, 23 * s, 12 * s, 12 * s, 45)
    path.arcTo(26 * s, 23 * s, 12 * s, 12 * s, 45, 90)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("white"))
    p.drawEllipse(29.5 * s, 31 * s, 5 * s, 5 * s)
    p.end()
    return QIcon(pix)


# --------------------------------------------------------------------------- #
# Settings window
# --------------------------------------------------------------------------- #
class _Relay(QObject):
    """Carries results from worker threads back to the window."""
    tested = Signal(bool, str)
    restarted = Signal(str)


def _hint(text):
    label = QLabel(text)
    label.setWordWrap(True)
    pal = label.palette()
    pal.setColor(QPalette.WindowText, pal.color(QPalette.PlaceholderText))
    label.setPalette(pal)
    return label


class SettingsWindow(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{core.APP_NAME} {core.VERSION} – settings")
        self.setWindowIcon(make_icon("connected"))
        self.setMinimumSize(620, 560)
        self.relay = _Relay()
        self.relay.tested.connect(self._tested)
        self.relay.restarted.connect(self._restarted)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._status_tab(), "Status")
        self.tabs.addTab(self._connection_tab(), "Connection")
        self.tabs.addTab(self._device_tab(), "Device")
        self.tabs.addTab(self._features_tab(), "Features")
        self.tabs.addTab(self._commands_tab(), "Commands")

        self.saved_label = QLabel("")
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Close)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.close)
        bottom = QHBoxLayout()
        bottom.addWidget(self.saved_label, 1)
        bottom.addWidget(buttons)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addLayout(bottom)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(2000)
        self.load()

    # ---- tabs ------------------------------------------------------------ #
    def _status_tab(self):
        w = QWidget()
        self.st_state = QLabel()
        font = QFont()
        font.setPointSizeF(font.pointSizeF() * 1.25)
        font.setBold(True)
        self.st_state.setFont(font)
        self.st_details = QLabel()
        self.st_details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.readings = QTableWidget(0, 2)
        self.readings.setHorizontalHeaderLabels(["Reading", "Value"])
        self.readings.verticalHeader().setVisible(False)
        self.readings.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.readings.horizontalHeader().setStretchLastSection(True)
        self.readings.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.readings.verticalHeader().setDefaultSectionSize(22)
        self.readings.setAlternatingRowColors(True)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.NoWrap)
        mono = QFont("Consolas" if core.IS_WINDOWS else "monospace")
        mono.setStyleHint(QFont.Monospace)
        self.log_view.setFont(mono)

        self.restart_btn = QPushButton("Restart agent")
        self.restart_btn.clicked.connect(self.do_restart)
        log_btn = QPushButton("Open log file")
        log_btn.clicked.connect(open_log)
        row = QHBoxLayout()
        row.addWidget(self.restart_btn)
        row.addWidget(log_btn)
        row.addStretch()

        top = QHBoxLayout()
        self.st_icon = QLabel()
        top.addWidget(self.st_icon)
        col = QVBoxLayout()
        col.addWidget(self.st_state)
        col.addWidget(self.st_details)
        top.addLayout(col, 1)

        layout = QVBoxLayout(w)
        layout.addLayout(top)
        layout.addLayout(row)
        layout.addWidget(QLabel("Latest readings"))
        layout.addWidget(self.readings, 2)
        layout.addWidget(QLabel("Log (latest lines)"))
        layout.addWidget(self.log_view, 2)
        return w

    def _connection_tab(self):
        w = QWidget()
        self.host = QLineEdit()
        self.host.setPlaceholderText("e.g. 192.168.1.10 or homeassistant.local")
        self.port = QSpinBox()
        self.port.setMaximumWidth(120)
        self.port.setRange(1, 65535)
        self.user = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.test_btn = QPushButton("Test connection")
        self.test_btn.clicked.connect(self.do_test)
        self.test_result = QLabel()
        self.test_result.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Broker (IP or host name)", self.host)
        form.addRow("Port", self.port)
        form.addRow("User name", self.user)
        form.addRow("Password", self.password)
        where = ("Windows Credential Manager" if core.IS_WINDOWS
                 else "config.ini, readable only by you")
        layout = QVBoxLayout(w)
        layout.addLayout(form)
        layout.addWidget(_hint(f"The password is stored in {where}. "
                               "Leave the field empty to keep the current password."))
        row = QHBoxLayout()
        row.addWidget(self.test_btn)
        row.addWidget(self.test_result, 1)
        layout.addLayout(row)
        layout.addStretch()
        return w

    def _device_tab(self):
        w = QWidget()
        self.dev_name = QLineEdit()
        self.dev_id = QLineEdit()
        self.dev_id.setPlaceholderText(core.device_id_for(core.load_config(Path("-"))))
        self.lang = QComboBox()
        self.lang.addItem("English", "en")
        self.lang.addItem("Nederlands", "nl")
        form = QFormLayout()
        form.addRow("Name in Home Assistant", self.dev_name)
        form.addRow("Device ID", self.dev_id)
        form.addRow("Language of the entity names", self.lang)
        layout = QVBoxLayout(w)
        layout.addLayout(form)
        layout.addWidget(_hint(
            "Leave the device ID empty to use the computer name. Changing it gives a new "
            "device in Home Assistant with new entity IDs; the agent removes the old one. "
            "Use the old ID when you move a PC to another operating system."))
        layout.addStretch()
        return w

    def _features_tab(self):
        def box(text):
            return QCheckBox(text)
        self.interval = QSpinBox()
        self.interval.setMaximumWidth(120)
        self.interval.setRange(5, 3600)
        self.interval.setSuffix(" s")
        self.idle_min = QSpinBox()
        self.idle_min.setMaximumWidth(120)
        self.idle_min.setRange(1, 240)
        self.idle_min.setSuffix(" min")
        self.delay = QSpinBox()
        self.delay.setMaximumWidth(120)
        self.delay.setRange(0, 600)
        self.delay.setSuffix(" s")
        # config key -> checkbox ([agent] section)
        self.flags = {
            "camera_mic": box("'Camera in use' and 'Microphone in use'"),
            "network_speed": box("Network download and upload speed"),
            "media_info": box("What's playing (title, artist, app)"),
            "extra_disks": box("Usage of other drives"),
            "restart_pending": box("'Restart pending' after updates"),
            "windows_updates": box("Number of Windows updates waiting to be installed"),
            "allow_power_commands": box("Sleep, shut down, restart, log off, sleep timer"),
            "media_controls": box("Media buttons (play/pause, next, previous)"),
            "audio_control": box("Volume slider, mute and audio output choice"),
            "power_mode": box("Power mode (efficiency / balanced / performance)"),
            "clipboard": box("Send text from Home Assistant to the clipboard"),
            "notifications": box("Notifications from Home Assistant on this PC"),
        }
        self.allow_power = self.flags["allow_power_commands"]
        self.allow_power.toggled.connect(self.delay.setEnabled)
        self.tray_visible = box("Show the tray icon in the taskbar, not hidden under ^")
        self.check_updates = box("Tell me when a new version is available")

        general = QGroupBox("General")
        form = QFormLayout(general)
        form.addRow("Send the status every", self.interval)
        form.addRow("'In use' turns off after", self.idle_min)

        sensors = QGroupBox("Information sent to Home Assistant")
        fs = QFormLayout(sensors)
        for key in ("camera_mic", "network_speed", "media_info", "extra_disks", "restart_pending"):
            fs.addRow(self.flags[key])
        if core.IS_WINDOWS:
            fs.addRow(self.flags["windows_updates"])

        buttons = QGroupBox("Controls in Home Assistant")
        form2 = QFormLayout(buttons)
        form2.addRow(self.allow_power)
        form2.addRow("Wait before shut down/restart", self.delay)
        for key in ("media_controls", "audio_control", "power_mode", "clipboard", "notifications"):
            form2.addRow(self.flags[key])
        form2.addRow(_hint("Lock, Screen off and Privacy mode are always available. "
                           "Anyone who can publish to the broker can use these controls."))

        tray = QGroupBox("Tray icon")
        ft = QFormLayout(tray)
        if core.IS_WINDOWS:
            ft.addRow(self.tray_visible)
        ft.addRow(self.check_updates)

        temps = QGroupBox("Temperatures")
        tl = QFormLayout(temps)
        self.lhm = QCheckBox("Read temperatures from LibreHardwareMonitor")
        self.lhm_url = QLineEdit()
        self.lhm_cpu = QLineEdit()
        self.lhm_gpu = QLineEdit()
        self.lhm_load = QLineEdit()
        self.lhm_mem = QLineEdit()
        self.lhm_power = QLineEdit()
        self.lhm_fields = (self.lhm_url, self.lhm_cpu, self.lhm_gpu, self.lhm_load,
                           self.lhm_mem, self.lhm_power)
        if core.IS_WINDOWS:
            tl.addRow(self.lhm)
            tl.addRow("Web server URL", self.lhm_url)
            tl.addRow("CPU temperature path", self.lhm_cpu)
            tl.addRow("GPU temperature path", self.lhm_gpu)
            tl.addRow("GPU usage path", self.lhm_load)
            tl.addRow("GPU memory path", self.lhm_mem)
            tl.addRow("GPU power path", self.lhm_power)
            tl.addRow(_hint("Turn on Options → Remote Web Server → Run in LibreHardwareMonitor."))
            for field in self.lhm_fields:
                self.lhm.toggled.connect(field.setEnabled)
        else:
            tl.addRow(_hint("On Linux the temperatures, GPU memory and GPU power come straight "
                            "from the kernel; nothing to set up."))

        inner = QWidget()
        layout = QVBoxLayout(inner)
        for group in (general, sensors, buttons, tray, temps):
            layout.addWidget(group)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(inner)
        return scroll

    @staticmethod
    def _make_table(headers):
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        table.horizontalHeader().setStretchLastSection(True)
        table.setColumnWidth(0, 180)
        return table

    @staticmethod
    def _table_buttons(table):
        add = QPushButton("Add")
        remove = QPushButton("Remove")

        def do_add():
            r = table.rowCount()
            table.insertRow(r)
            table.setItem(r, 0, QTableWidgetItem(""))
            table.setItem(r, 1, QTableWidgetItem(""))
            table.editItem(table.item(r, 0))

        def do_remove():
            for r in sorted({i.row() for i in table.selectedIndexes()}, reverse=True):
                table.removeRow(r)
        add.clicked.connect(do_add)
        remove.clicked.connect(do_remove)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        return row

    def _commands_tab(self):
        w = QWidget()
        self.cmd_table = self._make_table(["Button name", "Command"])
        self.tray_table = self._make_table(["Menu name", "Action ID"])
        example = ("start steam://open/main" if core.IS_WINDOWS
                   else "steam steam://open/main")
        cmds = QGroupBox("Buttons in Home Assistant that run a command on this PC")
        cl = QVBoxLayout(cmds)
        cl.addWidget(_hint(
            "Home Assistant can only press the button; the command itself stays on this PC, "
            f"so nobody can send other commands over MQTT. Example: {example}"))
        cl.addWidget(self.cmd_table)
        cl.addLayout(self._table_buttons(self.cmd_table))
        tray = QGroupBox("Tray menu items that send an action to Home Assistant")
        tl = QVBoxLayout(tray)
        tl.addWidget(_hint(
            "Each item appears in the tray menu under Home Assistant. Clicking it fires the "
            "'Action' event of this PC with the action ID, for example kantoorlamp, which an "
            "automation can react to. Notification buttons fire the same event."))
        tl.addWidget(self.tray_table)
        tl.addLayout(self._table_buttons(self.tray_table))
        layout = QVBoxLayout(w)
        layout.addWidget(cmds, 3)
        layout.addWidget(tray, 2)
        return w

    # ---- load / save ----------------------------------------------------- #
    def load(self):
        cfg = core.load_config(CONFIG_FILE)
        self.cfg = cfg
        self.host.setText(cfg.get("mqtt", "host"))
        self.port.setValue(cfg.getint("mqtt", "port"))
        self.user.setText(cfg.get("mqtt", "username"))
        self.password.clear()
        self.password.setPlaceholderText(
            "•••••• (stored)" if stored_password(cfg) else "not set")
        self.dev_name.setText(cfg.get("device", "name"))
        self.dev_id.setText(cfg.get("device", "id"))
        idx = self.lang.findData(cfg.get("device", "language").strip().lower())
        self.lang.setCurrentIndex(max(0, idx))
        self.interval.setValue(cfg.getint("agent", "interval"))
        self.idle_min.setValue(cfg.getint("agent", "in_use_idle_minutes"))
        self.allow_power.setChecked(cfg.getboolean("agent", "allow_power_commands"))
        self.delay.setValue(cfg.getint("agent", "shutdown_delay"))
        for key, widget in self.flags.items():
            widget.setChecked(cfg.getboolean("agent", key))
        self.delay.setEnabled(self.allow_power.isChecked())
        self.tray_visible.setChecked(tray_should_be_visible())
        self.check_updates.setChecked(tray_setting("check_updates"))
        self.lhm.setChecked(cfg.getboolean("lhm", "enabled"))
        self.lhm_url.setText(cfg.get("lhm", "url"))
        self.lhm_cpu.setText(cfg.get("lhm", "cpu_temp"))
        self.lhm_gpu.setText(cfg.get("lhm", "gpu_temp"))
        self.lhm_load.setText(cfg.get("lhm", "gpu_load"))
        self.lhm_mem.setText(cfg.get("lhm", "gpu_mem"))
        self.lhm_power.setText(cfg.get("lhm", "gpu_power"))
        for field in self.lhm_fields:
            field.setEnabled(self.lhm.isChecked())
        for table, section in ((self.cmd_table, "commands"), (self.tray_table, "tray_actions")):
            table.setRowCount(0)
            for name, value in core.load_commands(CONFIG_FILE, section).values():
                r = table.rowCount()
                table.insertRow(r)
                table.setItem(r, 0, QTableWidgetItem(name))
                table.setItem(r, 1, QTableWidgetItem(value))
        self.saved_label.clear()
        self.refresh_status()

    @staticmethod
    def _rows(table, what):
        rows, seen = [], set()
        for r in range(table.rowCount()):
            name = (table.item(r, 0) or QTableWidgetItem()).text().strip()
            value = (table.item(r, 1) or QTableWidgetItem()).text().strip()
            if not name and not value:
                continue
            slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            if not slug or not value or "=" in name or ":" in name or "[" in name:
                raise ValueError(f"{what}, row {r + 1}: give every row a simple name "
                                 "(letters, numbers, spaces) and a value.")
            if slug in seen:
                raise ValueError(f"{what}: the name '{name}' is used twice.")
            seen.add(slug)
            rows.append((name, value))
        return rows

    def _commands(self):
        return self._rows(self.cmd_table, "Commands")

    def _tray_actions(self):
        rows = self._rows(self.tray_table, "Tray menu items")
        return [(name, core._clean_action_id(value)) for name, value in rows]

    def save(self):
        host = self.host.text().strip()
        if not host:
            self.tabs.setCurrentIndex(1)
            QMessageBox.warning(self, core.APP_NAME, "Fill in the broker address.")
            return
        try:
            commands = self._commands()
            tray_actions = self._tray_actions()
        except ValueError as exc:
            self.tabs.setCurrentIndex(4)
            QMessageBox.warning(self, core.APP_NAME, str(exc))
            return
        user = self.user.text().strip()
        new_pw = self.password.text()
        old_user = self.cfg.get("mqtt", "username")

        mqtt = {"host": host, "port": self.port.value(), "username": user}
        if core.IS_WINDOWS:
            try:
                import keyring
                if not new_pw and user != old_user:
                    new_pw = core.get_password(self.cfg)  # keep it under the new name
                if new_pw:
                    keyring.set_password(core.KEYRING_SERVICE, user, new_pw)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, core.APP_NAME,
                                     f"Could not store the password: {exc}")
                return
            mqtt["password"] = ""
        elif new_pw:
            mqtt["password"] = new_pw

        bool_s = lambda b: "true" if b else "false"  # noqa: E731
        updates = {
            "mqtt": mqtt,
            "device": {"name": self.dev_name.text().strip() or core.socket.gethostname(),
                       "id": self.dev_id.text().strip(),
                       "language": self.lang.currentData()},
            "agent": {"interval": self.interval.value(),
                      "in_use_idle_minutes": self.idle_min.value(),
                      "shutdown_delay": self.delay.value(),
                      **{key: bool_s(w.isChecked()) for key, w in self.flags.items()}},
            "tray": {"check_updates": bool_s(self.check_updates.isChecked())},
        }
        if core.IS_WINDOWS:
            updates["tray"]["always_visible"] = bool_s(self.tray_visible.isChecked())
        if core.IS_WINDOWS:
            updates["lhm"] = {"enabled": bool_s(self.lhm.isChecked()),
                              "url": self.lhm_url.text().strip(),
                              "cpu_temp": self.lhm_cpu.text().strip(),
                              "gpu_temp": self.lhm_gpu.text().strip(),
                              "gpu_load": self.lhm_load.text().strip(),
                              "gpu_mem": self.lhm_mem.text().strip(),
                              "gpu_power": self.lhm_power.text().strip()}
        old_id = core.device_id_for(self.cfg)
        try:
            save_config(CONFIG_FILE, updates,
                        {"commands": commands, "tray_actions": tray_actions})
        except OSError as exc:
            QMessageBox.critical(self, core.APP_NAME, f"Could not save config.ini: {exc}")
            return
        self.load()
        apply_tray_visibility()
        state, _ = read_status()
        if state == "stopped":
            self.saved_label.setText("Saved. The agent is not running: use Restart agent.")
        else:
            self.saved_label.setText("Saved. The agent applies it within a few seconds.")
        if core.device_id_for(self.cfg) != old_id:
            QMessageBox.information(
                self, core.APP_NAME,
                "The device ID changed. Home Assistant gets a new device; the old one "
                "is removed. Automations that use the old entity IDs need updating.")

    # ---- status ---------------------------------------------------------- #
    def refresh_status(self):
        if not self.isVisible() and self.st_state.text():
            return
        state, data = read_status()
        self.st_icon.setPixmap(make_icon(state).pixmap(48, 48))
        self.st_state.setText(STATUS_TEXT[state])
        details = []
        if data.get("broker"):
            details.append(f"Broker: {data['broker']}")
        if data.get("device_id"):
            details.append(f"Device: {data.get('device_name', '')} ({data['device_id']}), "
                           f"{data.get('entities', '?')} entities")
        if data.get("version"):
            details.append(f"Agent version {data['version']}")
        if data.get("last_error") and state != "connected":
            details.append(f"Last problem: {data['last_error']}")
        if state == "stopped":
            details.append("Start it with Restart agent.")
        self.st_details.setText("\n".join(details))
        readings = {k: v for k, v in (data.get("state") or {}).items()
                    if not isinstance(v, (dict, list))}
        self.readings.setRowCount(len(readings))
        for r, (key, value) in enumerate(readings.items()):
            label = READING_LABELS.get(key) or (
                f"Disk {key[5:].upper() if core.IS_WINDOWS else key[5:]} usage"
                if key.startswith("disk_") else key)
            self.readings.setItem(r, 0, QTableWidgetItem(label))
            self.readings.setItem(r, 1, QTableWidgetItem(format_reading(key, value)))
        self.log_view.setPlainText(tail(core.LOG_FILE, 60))
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def do_restart(self):
        self.restart_btn.setEnabled(False)
        self.restart_btn.setText("Restarting…")

        def work():
            try:
                restart_agent()
                self.relay.restarted.emit("")
            except Exception as exc:  # noqa: BLE001
                self.relay.restarted.emit(str(exc))
        threading.Thread(target=work, daemon=True).start()

    def _restarted(self, error):
        self.restart_btn.setEnabled(True)
        self.restart_btn.setText("Restart agent")
        if error:
            QMessageBox.warning(self, core.APP_NAME, f"Restart failed: {error}")
        QTimer.singleShot(1500, self.refresh_status)

    def do_test(self):
        host = self.host.text().strip()
        if not host:
            self.test_result.setText("Fill in the broker address first.")
            return
        password = self.password.text() or stored_password(self.cfg)
        args = (host, self.port.value(), self.user.text().strip(), password)
        self.test_btn.setEnabled(False)
        self.test_result.setText("Testing…")

        def work():
            try:
                ok, msg = test_connection(*args)
            except Exception as exc:  # noqa: BLE001
                ok, msg = False, str(exc)
            self.relay.tested.emit(ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _tested(self, ok, message):
        self.test_btn.setEnabled(True)
        color = COLORS["connected"] if ok else COLORS["error"]
        self.test_result.setText(f"<span style='color:{color}'>{'✔' if ok else '✘'} "
                                 f"{message}</span>")

    def show_window(self, tab=None):
        self.load()
        if tab is not None:
            self.tabs.setCurrentIndex(tab)
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.raise_()
        self.activateWindow()


READING_LABELS = {
    "cpu": "CPU usage", "ram": "Memory usage", "disk": "Disk usage", "idle": "Idle",
    "boot": "Last boot", "app": "Active app", "ip": "IP address", "locked": "Locked",
    "in_use": "In use", "battery": "Battery", "cpu_temp": "CPU temperature",
    "gpu_temp": "GPU temperature", "gpu_load": "GPU usage",
    "camera": "Camera in use", "microphone": "Microphone in use",
    "dnd": "Do not disturb", "net_down": "Network download", "net_up": "Network upload",
    "volume": "Volume", "muted": "Muted", "audio_output": "Audio output",
    "now_playing": "Now playing", "media_status": "Media status", "power_mode": "Power mode",
    "restart_pending": "Restart pending", "gpu_mem": "GPU memory usage",
    "gpu_power": "GPU power", "sleep_timer": "Sleep timer", "sleep_at": "Goes to sleep at",
    "privacy": "Privacy mode", "win_updates": "Windows updates",
}
_UNITS = {"cpu": " %", "ram": " %", "disk": " %", "battery": " %", "gpu_load": " %",
          "cpu_temp": " °C", "gpu_temp": " °C", "idle": " s",
          "net_down": " kB/s", "net_up": " kB/s", "volume": " %", "gpu_mem": " %",
          "gpu_power": " W"}


def format_reading(key, value):
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if key.startswith("disk_") and isinstance(value, (int, float)):
        return f"{value} %"
    if key in ("boot", "sleep_at"):
        from datetime import datetime
        try:
            return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return str(value)
    return f"{value}{_UNITS.get(key, '')}"


def tail(path: Path, count):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 16384))
            lines = fh.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return "(no log file yet)"
    return "\n".join(lines[-count:])


def open_log():
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(core.LOG_FILE)))


# --------------------------------------------------------------------------- #
# Tray icon
# --------------------------------------------------------------------------- #
GITHUB_REPO = "Vstromnerd/desktop-mqtt-agent-for-HomeAssistant"


def _version_tuple(text):
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def latest_release():
    """(version, url) of the newest version on GitHub's main branch, or None.
    Uses the agent's own check, so the tray and the update entity in Home Assistant agree."""
    found = core.latest_version()
    return (found, f"https://github.com/{GITHUB_REPO}/blob/main/CHANGELOG.md") if found else None


def _load_tray_state():
    try:
        return json.loads(TRAY_STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_tray_state(**changes):
    state = _load_tray_state()
    state.update(changes)
    try:
        TRAY_STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


class Tray(QObject):
    update_found = Signal(str, str)

    def __init__(self, app, window):
        super().__init__()
        self.app, self.window = app, window
        self.icons = {state: make_icon(state) for state in COLORS}
        self.tray = QSystemTrayIcon(self.icons["stopped"])
        self.menu = QMenu()
        self.status_action = QAction("…", self.menu)
        self.status_action.setEnabled(False)
        self.menu.addAction(self.status_action)
        self.update_action = QAction("", self.menu)
        self.update_action.setVisible(False)
        self.update_action.triggered.connect(self._ask_update)
        self.menu.addAction(self.update_action)
        self.menu.addSeparator()
        self.ha_menu = self.menu.addMenu("Home Assistant")
        self.ha_menu.aboutToShow.connect(self._fill_ha_menu)
        self.privacy_menu = self.menu.addMenu("Privacy mode")
        self.privacy_actions = {}
        for minutes, label in ((60, "On for 1 hour"), (0, "On until I turn it off"),
                               (-1, "Off")):
            action = self.privacy_menu.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked, m=minutes: self._set_privacy(m))
            self.privacy_actions[minutes] = action
        self.privacy_menu.aboutToShow.connect(self._update_privacy_menu)
        self.menu.addSeparator()
        self.menu.addAction("Settings…", lambda: window.show_window(1))
        self.menu.addAction("Status and log", lambda: window.show_window(0))
        self.menu.addAction("Open log file", open_log)
        self.menu.addAction("Restart agent", window.do_restart)
        self.menu.addSeparator()
        self.menu.addAction("Close tray icon (agent keeps running)", app.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self.state = None
        self.problem_since = None   # when the agent stopped being connected
        self.alerted = False
        self.update_url = None
        self.update_version = None
        self.update_found.connect(self._show_update)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(3000)
        self.refresh()
        self.tray.show()
        # Windows registers the icon's settings key a moment after it appears.
        self.visibility_tries = 0
        self.visibility_timer = QTimer(self)
        self.visibility_timer.timeout.connect(self._apply_visibility)
        self.visibility_timer.start(5000)
        # Right after an update this tray app restarts with the new files. If the agent
        # did not come back by itself (it is stopped and its last status is from the old
        # version), start it.
        QTimer.singleShot(45_000, self._start_after_update)
        # Update check: shortly after start, then once a day.
        QTimer.singleShot(30_000, self.check_update)
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.check_update)
        self.update_timer.start(24 * 3600 * 1000)

    def _apply_visibility(self):
        self.visibility_tries += 1
        try:
            done = apply_tray_visibility()
        except Exception:  # noqa: BLE001 - cosmetic, never crash the tray on it
            done = True
        if done or self.visibility_tries >= 24:  # give up after 2 minutes
            self.visibility_timer.stop()

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.window.show_window(0)

    # ---- Home Assistant favourites -------------------------------------- #
    def _fill_ha_menu(self):
        self.ha_menu.clear()
        items = core.load_commands(CONFIG_FILE, "tray_actions")
        if not items:
            empty = self.ha_menu.addAction("No items yet: add them under Settings → Commands")
            empty.setEnabled(False)
        for name, action_id in items.values():
            self.ha_menu.addAction(name, lambda a=action_id, n=name: self._send_action(a, n))

    def _send_action(self, action_id, name):
        try:
            core.queue_request({"type": "event", "action": action_id, "title": name,
                                "source": "tray"})
        except OSError as exc:
            QMessageBox.warning(None, core.APP_NAME, f"Could not send the action: {exc}")

    # ---- privacy mode ---------------------------------------------------- #
    def _set_privacy(self, minutes):
        core.queue_request({"type": "privacy", "minutes": None if minutes < 0 else minutes})
        QTimer.singleShot(2500, self.refresh)

    def _update_privacy_menu(self):
        until = core.privacy_until()
        current = -1 if until is None else (0 if until == 0 else 60)
        for minutes, action in self.privacy_actions.items():
            action.setChecked(minutes == current)
        if until:
            import datetime as _dt
            end = _dt.datetime.fromtimestamp(until).strftime("%H:%M")
            self.privacy_actions[60].setText(f"On until {end}")
        else:
            self.privacy_actions[60].setText("On for 1 hour")

    # ---- updates ---------------------------------------------------------- #
    def check_update(self):
        if not tray_setting("check_updates"):
            return

        def work():
            try:
                found = latest_release()
            except Exception:  # noqa: BLE001 - offline, no releases yet, rate limit
                return
            if found and _version_tuple(found[0]) > _version_tuple(core.VERSION):
                self.update_found.emit(*found)
        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, version, url):
        self.update_url, self.update_version = url, version
        self.update_action.setText(f"Install update (version {version})…")
        self.update_action.setVisible(True)
        if _load_tray_state().get("notified_version") != version:
            self.tray.showMessage(core.APP_NAME, f"Version {version} is available. Install it "
                                  "from the tray menu, or with the Agent update in Home "
                                  "Assistant.", self.icons["connected"], 10000)
            _save_tray_state(notified_version=version)

    def _ask_update(self):
        """Nothing installs by itself: the user chooses when, here or in Home Assistant."""
        box = QMessageBox()
        box.setWindowTitle(core.APP_NAME)
        box.setIcon(QMessageBox.Question)
        box.setText(f"Install version {self.update_version}? You are running {core.VERSION}.")
        box.setInformativeText("The agent downloads the new version from GitHub, keeps your "
                               "settings and restarts. This takes about a minute.")
        install = box.addButton("Install now", QMessageBox.AcceptRole)
        changes = box.addButton("What's new", QMessageBox.HelpRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is changes and self.update_url:
            QDesktopServices.openUrl(QUrl(self.update_url))
        elif box.clickedButton() is install:
            try:
                core.queue_request({"type": "update"})
            except OSError as exc:
                QMessageBox.warning(None, core.APP_NAME, f"Could not start the update: {exc}")
                return
            self.update_action.setText("Installing update…")
            self.update_action.setEnabled(False)
            self.tray.showMessage(core.APP_NAME, "Installing the update; the agent restarts "
                                  "in about a minute.", self.icons["connected"], 8000)
            # On success the new tray app replaces this one; otherwise offer it again.
            QTimer.singleShot(180_000, lambda: (
                self.update_action.setEnabled(True),
                self._show_update(self.update_version, self.update_url)))

    def _start_after_update(self):
        state, data = read_status()
        if state == "stopped" and data.get("version") and data["version"] != core.VERSION:
            self.tray.showMessage(core.APP_NAME, f"Starting the agent after the update to "
                                  f"version {core.VERSION}.", self.icons["connected"], 8000)
            self.window.do_restart()

    # ---- status ----------------------------------------------------------- #
    def refresh(self):
        state, data = read_status()
        text = STATUS_TEXT[state]
        if state == "connected" and data.get("broker"):
            text += f" to {data['broker'].split(':')[0]}"
        if (data.get("state") or {}).get("privacy"):
            text += " · privacy mode"
        self.status_action.setText(text)
        self.tray.setToolTip(f"{core.APP_NAME}\n{text}")
        if state != self.state:
            self.tray.setIcon(self.icons[state])
            self.state = state
        # Tell the user once when the connection has been gone for 3 minutes.
        if state == "connected":
            if self.alerted:
                self.tray.showMessage(core.APP_NAME, "Connected to Home Assistant again.",
                                      self.icons["connected"], 5000)
            self.problem_since, self.alerted = None, False
        else:
            self.problem_since = self.problem_since or time.time()
            if not self.alerted and time.time() - self.problem_since > 180:
                self.alerted = True
                message = ("The agent is not running." if state == "stopped" else
                           "No connection to Home Assistant for 3 minutes. "
                           + (data.get("last_error") or ""))
                self.tray.showMessage(core.APP_NAME, message.strip(), self.icons[state], 10000)


def main():
    parser = argparse.ArgumentParser(description=f"{core.APP_NAME} tray icon and settings")
    parser.add_argument("--settings", action="store_true", help="open the settings window")
    args = parser.parse_args()

    if core.IS_WINDOWS:
        # Own taskbar identity (and the same one as the notifications), so Windows
        # shows our logo instead of grouping the window under pythonw.exe.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(core.WIN_APP_ID)
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(core.APP_NAME)
    app.setWindowIcon(make_icon("connected"))
    app.setDesktopFileName("desktop-mqtt-agent")  # matches the .desktop file on Linux

    # Already running? Ask that copy to show its window and stop.
    probe = QLocalSocket()
    probe.connectToServer(INSTANCE_NAME)
    if probe.waitForConnected(500):
        probe.write(b"show")
        probe.waitForBytesWritten(500)
        probe.disconnectFromServer()
        return 0

    window = SettingsWindow()
    server = QLocalServer()
    QLocalServer.removeServer(INSTANCE_NAME)
    server.listen(INSTANCE_NAME)

    def incoming():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readyRead.connect(lambda: (conn.readAll(), window.show_window(1)))
    server.newConnection.connect(incoming)

    # Updated files (new version copied over the old one)? Start the new code.
    own_files = [Path(__file__).resolve(), Path(core.__file__).resolve()]
    start_sigs = [core.file_signature(f) for f in own_files]

    def check_update():
        if [core.file_signature(f) for f in own_files] == start_sigs:
            return
        if any(core.file_signature(f) is None for f in own_files):
            return  # being copied right now; try again later
        server.close()  # so the new copy doesn't hand over to this one
        exe = sys.executable
        args = [exe, str(own_files[0])] + (["--settings"] if window.isVisible() else [])
        kwargs = ({"creationflags": 0x00000008} if core.IS_WINDOWS
                  else {"start_new_session": True})
        subprocess.Popen(args, cwd=str(core.BASE_DIR), **kwargs)
        app.quit()
    update_timer = QTimer()
    update_timer.timeout.connect(check_update)
    update_timer.start(5000)

    first_run = not core.load_config(CONFIG_FILE).get("mqtt", "host")
    if QSystemTrayIcon.isSystemTrayAvailable():
        app.setQuitOnLastWindowClosed(False)
        tray = Tray(app, window)  # noqa: F841 - keep a reference
        if args.settings or first_run:
            window.show_window(1)
    else:
        # No system tray (rare): the window is the app.
        window.show_window(1 if (args.settings or first_run) else 0)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
