"""
Desktop MQTT Agent for Home Assistant - publishes the status of a Windows or Linux PC to Home Assistant over MQTT.

Entities appear in Home Assistant automatically through MQTT discovery
(one device with sensors, binary sensors, buttons and a notify entity).

Usage:
    pythonw desktop_mqtt_agent.py            # run normally (no console window)
    python  desktop_mqtt_agent.py --dry-run  # print one reading + discovery, don't connect

The agent watches config.ini and applies changes on its own (no restart needed),
so the tray app (desktop_mqtt_agent_tray.py) only has to save the file.
"""

import argparse
import base64
import configparser
import ctypes
import glob
import json
import logging
import logging.handlers
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psutil

APP_NAME = "Desktop MQTT Agent for Home Assistant"
APP_SHORT = "Desktop MQTT Agent"   # older name; still used to recognise our tray icon
APP_SLUG = "desktop_mqtt_agent"
VERSION = "1.9.1"
BASE_DIR = Path(__file__).resolve().parent
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

# Files the tray app reads. status.json is rewritten every round.
STATUS_FILE = BASE_DIR / "status.json"
LOG_FILE = BASE_DIR / f"{APP_SLUG}.log"
# Which entities were announced last time, so removed ones can be cleaned up in HA.
PUBLISHED_FILE = BASE_DIR / ".published_components.json"
# The tray app and the notification buttons hand requests to the agent as small files here.
REQUESTS_DIR = BASE_DIR / "requests"
CACHE_DIR = BASE_DIR / "cache"            # downloaded notification images
PRIVACY_FILE = BASE_DIR / ".privacy.json"
PROTOCOL = "desktopmqttagent"             # Windows: notification buttons open this URI

# Identifiers from before the rename. They stay as they are, so existing
# installations keep their Home Assistant device and their stored password.
LEGACY_DEVICE_PREFIX = "ha_pc_agent_"
LEGACY_KEYRING_SERVICE = "ha_pc_agent"
KEYRING_SERVICE = APP_SLUG

CREATE_NO_WINDOW = 0x08000000  # Windows: don't flash a console window
STARTED = datetime.now(timezone.utc).isoformat()

log = logging.getLogger(APP_SLUG)

# Entity names shown in Home Assistant, per language ([device] language = en|nl).
NAMES = {
    "en": {
        "cpu": "CPU usage", "ram": "Memory usage", "disk": "Disk C: usage",
        "idle": "Idle", "boot": "Last boot", "app": "Active app",
        "locked": "Locked", "in_use": "In use",
        "lock_btn": "Lock", "sleep_btn": "Sleep", "shutdown_btn": "Shut down",
        "restart_btn": "Restart", "screen_off_btn": "Screen off",
        "play_pause_btn": "Play/pause", "next_btn": "Next track",
        "previous_btn": "Previous track", "volume_up_btn": "Volume up",
        "volume_down_btn": "Volume down", "mute_btn": "Mute",
        "notify": "Notification", "ip": "IP address", "battery": "Battery",
        "camera": "Camera in use", "microphone": "Microphone in use",
        "dnd": "Do not disturb", "net_down": "Network download", "net_up": "Network upload",
        "volume": "Volume", "muted": "Muted", "audio_output": "Audio output",
        "now_playing": "Now playing", "media_status": "Media status",
        "power_mode": "Power mode", "pm_saver": "Best power efficiency",
        "pm_balanced": "Balanced", "pm_performance": "Best performance",
        "restart_pending": "Restart pending", "disk_x": "Disk {} usage",
        "gpu_mem": "GPU memory usage", "gpu_power": "GPU power",
        "logoff_btn": "Log off", "sleep_timer": "Sleep timer", "timer_off": "Off",
        "cancel_btn": "Cancel shut down", "clipboard": "Clipboard",
        "action_event": "Action", "privacy": "Privacy mode", "update": "Agent",
        "win_updates": "Windows updates",
        "cpu_temp": "CPU temperature", "gpu_temp": "GPU temperature", "gpu_load": "GPU usage",
        "model": "Windows PC", "model_linux": "Linux PC",
        "disk_linux": "System disk usage",
        "shutdown_msg": "Shut down from Home Assistant",
        "restart_msg": "Restarted from Home Assistant",
    },
    "nl": {
        "cpu": "CPU-gebruik", "ram": "Geheugengebruik", "disk": "Schijf C: gebruik",
        "idle": "Inactief", "boot": "Opgestart", "app": "Actieve app",
        "locked": "Vergrendeld", "in_use": "In gebruik",
        "lock_btn": "Vergrendelen", "sleep_btn": "Slaapstand", "shutdown_btn": "Afsluiten",
        "restart_btn": "Herstarten", "screen_off_btn": "Scherm uit",
        "play_pause_btn": "Afspelen/pauzeren", "next_btn": "Volgend nummer",
        "previous_btn": "Vorig nummer", "volume_up_btn": "Volume omhoog",
        "volume_down_btn": "Volume omlaag", "mute_btn": "Dempen",
        "notify": "Melding", "ip": "IP-adres", "battery": "Accu",
        "camera": "Camera in gebruik", "microphone": "Microfoon in gebruik",
        "dnd": "Niet storen", "net_down": "Netwerk download", "net_up": "Netwerk upload",
        "volume": "Volume", "muted": "Gedempt", "audio_output": "Audio-uitvoer",
        "now_playing": "Speelt nu", "media_status": "Mediastatus",
        "power_mode": "Energiemodus", "pm_saver": "Beste energie-efficiëntie",
        "pm_balanced": "Gebalanceerd", "pm_performance": "Beste prestaties",
        "restart_pending": "Herstart nodig", "disk_x": "Schijf {} gebruik",
        "gpu_mem": "GPU-geheugengebruik", "gpu_power": "GPU-vermogen",
        "logoff_btn": "Afmelden", "sleep_timer": "Slaaptimer", "timer_off": "Uit",
        "cancel_btn": "Afsluiten annuleren", "clipboard": "Klembord",
        "action_event": "Actie", "privacy": "Privacymodus", "update": "Agent",
        "win_updates": "Windows-updates",
        "cpu_temp": "CPU-temperatuur", "gpu_temp": "GPU-temperatuur", "gpu_load": "GPU-gebruik",
        "model": "Windows-pc", "model_linux": "Linux-pc",
        "disk_linux": "Systeemschijf gebruik",
        "shutdown_msg": "Afgesloten via Home Assistant",
        "restart_msg": "Herstart via Home Assistant",
    },
}

# Media buttons: entity key -> MQTT payload, icon
MEDIA_BUTTONS = {
    "play_pause_btn": ("play_pause", "mdi:play-pause"),
    "next_btn": ("next", "mdi:skip-next"),
    "previous_btn": ("previous", "mdi:skip-previous"),
    "volume_up_btn": ("volume_up", "mdi:volume-plus"),
    "volume_down_btn": ("volume_down", "mdi:volume-minus"),
    "mute_btn": ("mute", "mdi:volume-mute"),
}


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
DEFAULTS = {
    "mqtt": {"host": "", "port": "1883", "username": "", "password": "",
             "discovery_prefix": "homeassistant", "keepalive": "30"},
    "device": {"name": socket.gethostname(), "id": "", "language": "en"},
    "agent": {"interval": "15", "in_use_idle_minutes": "5",
              "allow_power_commands": "true", "shutdown_delay": "5",
              "media_controls": "true", "notifications": "true",
              "camera_mic": "true", "network_speed": "true",
              "audio_control": "true", "media_info": "true", "power_mode": "true",
              "clipboard": "true", "extra_disks": "true", "restart_pending": "true",
              "windows_updates": "true", "updates": "true"},
    "lhm": {"enabled": "false", "url": "http://localhost:8085/data.json",
            "cpu_temp": "Temperatures/Core (Tctl/Tdie)",
            "gpu_temp": "Temperatures/GPU Core",
            "gpu_load": "Load/GPU Core",
            "gpu_mem": "Load/GPU Memory",
            "gpu_power": "Powers/GPU Package"},
}


def load_config(path: Path) -> configparser.ConfigParser:
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read_dict(DEFAULTS)
    if path.exists():
        cfg.read(path, encoding="utf-8-sig")  # -sig: PowerShell sometimes writes a BOM
    return cfg


def load_commands(path: Path, section="commands"):
    """[commands] section: 'Name = command line'. Returns {slug: (name, command)}.
    Also reads [tray_actions] ('Menu name = action id') with section="tray_actions".

    Read separately so the names keep their capitals.
    """
    raw = configparser.ConfigParser(interpolation=None)
    raw.optionxform = str
    if path.exists():
        try:
            raw.read(path, encoding="utf-8-sig")
        except configparser.Error as exc:
            log.error("config.ini could not be read: %s", exc)
            return {}
    commands = {}
    if raw.has_section(section):
        for name, command in raw.items(section):
            slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            if slug and command.strip():
                commands[slug] = (name.strip(), command.strip())
    return commands


def device_id_for(cfg) -> str:
    return cfg.get("device", "id").strip() or re.sub(
        r"[^a-z0-9_]", "_", socket.gethostname().lower())


def file_signature(path: Path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def write_json_atomic(path: Path, data):
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:  # e.g. the tray app has the file open on Windows
        log.debug("Could not write %s: %s", path.name, exc)


# --------------------------------------------------------------------------- #
# Linux helpers (systemd-logind + the desktop's org.freedesktop.ScreenSaver)
# --------------------------------------------------------------------------- #
def _run(cmd, timeout=3):
    """Run a command and return its stdout, or None when it fails."""
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def _linux_session():
    """ID of the user's graphical login session (the one logind calls 'Display')."""
    sid = _run(["loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value"])
    return sid or os.environ.get("XDG_SESSION_ID")


def _linux_session_prop(prop):
    sid = _linux_session()
    if not sid:
        return None
    return _run(["loginctl", "show-session", sid, "-p", prop, "--value"])


def _screensaver_call(method):
    out = _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.ScreenSaver",
                "--object-path", "/org/freedesktop/ScreenSaver",
                "--method", f"org.freedesktop.ScreenSaver.{method}"])
    return out  # e.g. "(uint32 1234,)" or "(true,)"


def _gvariant_string(text):
    """Quote text as a GVariant string literal, so gdbus never misreads it."""
    text = text.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
    return f"'{text}'"


class WaylandIdleMonitor(threading.Thread):
    """Tracks input idle time through the Wayland ext-idle-notify-v1 protocol.

    KDE Plasma on Wayland doesn't answer GetSessionIdleTime and doesn't set
    logind's IdleHint, but KWin does support this protocol. It is spoken here
    directly over the Wayland socket (a few messages), so no extra package is needed.
    The compositor reports "idled" after 1 second without input and "resumed" on
    the next input; the idle time is counted from there.
    """
    TIMEOUT_MS = 1000

    def __init__(self):
        super().__init__(daemon=True, name="wayland-idle")
        self.idle_since = None
        self.working = False

    def idle_seconds(self):
        if not self.working:
            return None
        since = self.idle_since
        return 0 if since is None else max(0, int(time.time() - since))

    # ---- wire protocol --------------------------------------------------- #
    @staticmethod
    def _msg(obj, opcode, args=b""):
        return struct.pack("=II", obj, ((8 + len(args)) << 16) | opcode) + args

    @staticmethod
    def _string(text):
        data = text.encode() + b"\0"
        return struct.pack("=I", len(data)) + data + b"\0" * (-len(data) % 4)

    def _read_messages(self, sock, buf):
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("compositor closed the connection")
        buf += chunk
        msgs = []
        while len(buf) >= 8:
            obj, size_op = struct.unpack_from("=II", buf)
            size = size_op >> 16
            if size < 8 or len(buf) < size:
                break
            msgs.append((obj, size_op & 0xFFFF, buf[8:size]))
            buf = buf[size:]
        return msgs, buf

    def _session(self):
        runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        display = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
        path = display if display.startswith("/") else os.path.join(runtime, display)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(path)
        # wl_display(1).get_registry -> 2, then sync -> callback 3
        sock.sendall(self._msg(1, 1, struct.pack("=I", 2)) + self._msg(1, 0, struct.pack("=I", 3)))
        globals_, buf, synced = {}, b"", False
        while not synced:
            msgs, buf = self._read_messages(sock, buf)
            for obj, op, body in msgs:
                if obj == 2 and op == 0:  # wl_registry.global(name, interface, version)
                    name, length = struct.unpack_from("=II", body)
                    iface = body[8:8 + length - 1].decode()
                    version = struct.unpack_from("=I", body, 8 + length + (-length % 4))[0]
                    globals_[iface] = (name, version)
                elif obj == 3 and op == 0:
                    synced = True
                elif obj == 1 and op == 0:
                    raise ConnectionError("Wayland protocol error")
        if "wl_seat" not in globals_ or "ext_idle_notifier_v1" not in globals_:
            raise ConnectionError("compositor has no ext_idle_notifier_v1")
        seat_name, _ = globals_["wl_seat"]
        notifier_name, notifier_version = globals_["ext_idle_notifier_v1"]
        notifier_version = min(notifier_version, 2)
        bind = lambda name, iface, ver, new_id: self._msg(  # noqa: E731
            2, 0, struct.pack("=I", name) + self._string(iface) + struct.pack("=II", ver, new_id))
        # Version 2 can ignore idle inhibitors (video players), like Windows' input idle.
        opcode = 2 if notifier_version >= 2 else 1
        sock.sendall(bind(seat_name, "wl_seat", 1, 4)
                     + bind(notifier_name, "ext_idle_notifier_v1", notifier_version, 5)
                     + self._msg(5, opcode, struct.pack("=III", 6, self.TIMEOUT_MS, 4)))
        self.working = True
        self.idle_since = None
        log.info("Idle time via Wayland ext-idle-notify (v%s)", notifier_version)
        while True:
            msgs, buf = self._read_messages(sock, buf)
            for obj, op, _body in msgs:
                if obj == 6 and op == 0:    # idled
                    self.idle_since = time.time() - self.TIMEOUT_MS / 1000
                elif obj == 6 and op == 1:  # resumed
                    self.idle_since = None
                elif obj == 1 and op == 0:
                    raise ConnectionError("Wayland protocol error")

    def run(self):
        while True:
            try:
                self._session()
            except Exception as exc:  # noqa: BLE001 - keep retrying, e.g. after re-login
                if self.working:
                    log.warning("Wayland idle monitor stopped (%s), retrying", exc)
                else:
                    log.debug("Wayland idle monitor not available: %s", exc)
            self.working = False
            time.sleep(30)


_WAYLAND_IDLE = None


def _linux_idle_seconds():
    if _WAYLAND_IDLE is not None:
        value = _WAYLAND_IDLE.idle_seconds()
        if value is not None:
            return value
    out = _screensaver_call("GetSessionIdleTime")
    if out:
        match = re.search(r"(\d+)", out)
        if match:
            value = int(match.group(1))
            # KDE Plasma reports milliseconds, the freedesktop spec says seconds.
            if "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
                value //= 1000
            return value
    # Fallback: logind's idle hint (only set by some desktops).
    if _linux_session_prop("IdleHint") == "yes":
        since = _linux_session_prop("IdleSinceHint")  # microseconds since the epoch
        if since and since.isdigit() and int(since) > 0:
            return max(0, int(time.time() - int(since) / 1_000_000))
    return None


def _linux_locked():
    hint = _linux_session_prop("LockedHint")
    if hint in ("yes", "no"):
        return hint == "yes"
    out = _screensaver_call("GetActive")
    if out:
        return "true" in out
    return None


def _read_int(path):
    try:
        return int(Path(path).read_text().strip())
    except (OSError, ValueError):
        return None


def _linux_gpu_dir():
    """sysfs folder of the dedicated GPU: the card with the most video memory."""
    best, best_vram = None, -1
    for dev in glob.glob("/sys/class/drm/card[0-9]*/device"):
        if "-" in Path(dev).parent.name:  # skip connectors like card1-HDMI-A-1
            continue
        vram = _read_int(f"{dev}/mem_info_vram_total") or 0
        if vram > best_vram:
            best, best_vram = dev, vram
    return best


def read_linux_hw():
    """CPU temperature, GPU temperature and GPU load straight from the kernel."""
    result = {"cpu_temp": None, "gpu_temp": None, "gpu_load": None,
              "gpu_mem": None, "gpu_power": None}
    try:
        temps = psutil.sensors_temperatures()
    except (AttributeError, OSError):
        temps = {}
    for chip in ("k10temp", "zenpower", "coretemp"):
        for entry in temps.get(chip, []):
            if entry.label in ("Tctl", "Tdie", "Package id 0") or not entry.label:
                result["cpu_temp"] = round(entry.current, 1)
                break
        if result["cpu_temp"] is not None:
            break
    gpu = _linux_gpu_dir()
    if gpu:
        load = _read_int(f"{gpu}/gpu_busy_percent")
        if load is not None:
            result["gpu_load"] = float(load)
        used, total = _read_int(f"{gpu}/mem_info_vram_used"), _read_int(f"{gpu}/mem_info_vram_total")
        if used is not None and total:
            result["gpu_mem"] = round(used / total * 100, 1)
        for power_file in (sorted(glob.glob(f"{gpu}/hwmon/hwmon*/power1_average"))
                           + sorted(glob.glob(f"{gpu}/hwmon/hwmon*/power1_input"))):
            micro = _read_int(power_file)
            if micro is not None:
                result["gpu_power"] = round(micro / 1_000_000, 1)
                break
        for temp_file in sorted(glob.glob(f"{gpu}/hwmon/hwmon*/temp1_input")):
            milli = _read_int(temp_file)
            if milli is not None:
                result["gpu_temp"] = round(milli / 1000, 1)
                break
    return result


# --------------------------------------------------------------------------- #
# Readings (Windows + Linux)
# --------------------------------------------------------------------------- #
class _LastInputInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint32)]


def idle_seconds():
    """Seconds since the last mouse or keyboard input."""
    if IS_LINUX:
        return _linux_idle_seconds()
    if not IS_WINDOWS:
        return None
    lii = _LastInputInfo()
    lii.cbSize = ctypes.sizeof(lii)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return None
    kernel32 = ctypes.windll.kernel32
    kernel32.GetTickCount.restype = ctypes.c_uint32
    millis = (kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF
    return int(millis / 1000)


def is_locked():
    """Is the lock screen shown? (LogonUI.exe runs while it is.)"""
    if IS_LINUX:
        return _linux_locked()
    if not IS_WINDOWS:
        return None
    for proc in psutil.process_iter(["name"]):
        if (proc.info.get("name") or "").lower() == "logonui.exe":
            return True
    return False


def active_app():
    """Process name of the foreground window (not the window title, for privacy).

    Not available on Linux: Wayland deliberately hides other apps' windows.
    """
    if not IS_WINDOWS:
        return None
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def system_drive_usage():
    if IS_WINDOWS:
        paths = ["C:\\"]
    else:
        # On Fedora Atomic / Bazzite "/" is a read-only image; user data lives in /var.
        paths = ["/var/home", "/var", "/"]
    for path in paths:
        try:
            return round(psutil.disk_usage(path).percent, 1)
        except OSError:
            continue
    return None


def local_ip(broker_host, broker_port):
    """IP address of the network card that reaches the broker (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((broker_host, broker_port))
            return sock.getsockname()[0]
    except OSError:
        return None


def _win_capability_in_use(capability):
    """Is the webcam/microphone in use right now? (Windows privacy registry.)

    Every app that used the device has a key with LastUsedTimeStart/Stop;
    Stop is 0 while the app is still using it.
    """
    import winreg
    base = rf"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{capability}"

    def active(key):
        try:
            start, _ = winreg.QueryValueEx(key, "LastUsedTimeStart")
            stop, _ = winreg.QueryValueEx(key, "LastUsedTimeStop")
        except OSError:
            return False
        return bool(start) and stop == 0

    def subkeys(key):
        i = 0
        while True:
            try:
                yield winreg.EnumKey(key, i)
            except OSError:
                return
            i += 1

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            root = winreg.OpenKey(hive, base)
        except OSError:
            continue
        with root:
            for name in list(subkeys(root)):
                try:
                    with winreg.OpenKey(root, name) as app:
                        if name == "NonPackaged":
                            for exe in list(subkeys(app)):
                                with winreg.OpenKey(app, exe) as sub:
                                    if active(sub):
                                        return True
                        elif active(app):
                            return True
                except OSError:
                    continue
    return False


def _linux_camera_in_use():
    """Does one of your processes have a /dev/video* device open?"""
    if not glob.glob("/dev/video*"):
        return None
    for proc in os.scandir("/proc"):
        if not proc.name.isdigit():
            continue
        try:
            for fd in os.scandir(f"/proc/{proc.name}/fd"):
                try:
                    if os.readlink(fd.path).startswith("/dev/video"):
                        return True
                except OSError:
                    continue
        except OSError:
            continue  # another user's process, or it just ended
    return False


def _linux_microphone_in_use():
    """Is something recording? (PipeWire/PulseAudio recording streams.)"""
    out = _run(["pactl", "list", "short", "source-outputs"])
    if out is None:
        return None
    return bool(out.strip())


def camera_in_use():
    if IS_WINDOWS:
        try:
            return _win_capability_in_use("webcam")
        except Exception:  # noqa: BLE001
            return None
    return _linux_camera_in_use() if IS_LINUX else None


def microphone_in_use():
    if IS_WINDOWS:
        try:
            return _win_capability_in_use("microphone")
        except Exception:  # noqa: BLE001
            return None
    return _linux_microphone_in_use() if IS_LINUX else None


def do_not_disturb():
    """Would a notification be held back right now?

    Windows: a full-screen game or video, presentation mode or quiet hours
    (SHQueryUserNotificationState). Linux: the desktop's Do not disturb.
    """
    if IS_WINDOWS:
        state = ctypes.c_int(0)
        try:
            if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
                return None
        except (AttributeError, OSError):
            return None
        # 2 busy (full screen), 3 Direct3D full screen, 4 presentation, 6 quiet time, 7 app
        return state.value in (2, 3, 4, 6, 7)
    if IS_LINUX:
        out = _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                    "--object-path", "/org/freedesktop/Notifications",
                    "--method", "org.freedesktop.DBus.Properties.Get",
                    "org.freedesktop.Notifications", "Inhibited"])
        if out is None:
            return None
        return "true" in out
    return None


class NetworkSpeed:
    """Average download/upload speed (kB/s) since the previous reading."""

    def __init__(self):
        self.last = None

    @staticmethod
    def _totals():
        recv = sent = 0
        for name, c in psutil.net_io_counters(pernic=True).items():
            if name == "lo" or name.lower().startswith("loopback"):
                continue
            recv += c.bytes_recv
            sent += c.bytes_sent
        return recv, sent

    def read(self):
        now = time.time()
        recv, sent = self._totals()
        result = (None, None)
        if self.last:
            t0, r0, s0 = self.last
            span = now - t0
            if span > 0 and recv >= r0 and sent >= s0:
                result = (round((recv - r0) / span / 1000, 1), round((sent - s0) / span / 1000, 1))
        self.last = (now, recv, sent)
        return result


def battery_percent():
    try:
        batt = psutil.sensors_battery()
    except (AttributeError, OSError):
        return None
    return None if batt is None else round(batt.percent)


# --------------------------------------------------------------------------- #
# Actions (Windows + Linux)
# --------------------------------------------------------------------------- #
def screen_off():
    if IS_WINDOWS:
        # WM_SYSCOMMAND / SC_MONITORPOWER / 2 = off. The next input turns it back on.
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
        return
    if _run(["kscreen-doctor", "--dpms", "off"], timeout=5) is None:
        log.warning("Screen off needs kscreen-doctor (KDE Plasma)")


_WIN_MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1,
                   "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}


def _linux_mpris_player():
    """Bus name of the media player to control: a playing one if there is one."""
    out = _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
                "--object-path", "/org/freedesktop/DBus",
                "--method", "org.freedesktop.DBus.ListNames"])
    players = re.findall(r"'(org\.mpris\.MediaPlayer2\.[^']+)'", out or "")
    for player in players:
        status = _run(["gdbus", "call", "--session", "--dest", player,
                       "--object-path", "/org/mpris/MediaPlayer2",
                       "--method", "org.freedesktop.DBus.Properties.Get",
                       "org.mpris.MediaPlayer2.Player", "PlaybackStatus"])
        if status and "Playing" in status:
            return player
    return players[0] if players else None


def media_action(action):
    if IS_WINDOWS:
        vk = _WIN_MEDIA_KEYS[action]
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        return
    if action in ("play_pause", "next", "previous"):
        player = _linux_mpris_player()
        if not player:
            log.info("No media player found for '%s'", action)
            return
        method = {"play_pause": "PlayPause", "next": "Next", "previous": "Previous"}[action]
        _run(["gdbus", "call", "--session", "--dest", player,
              "--object-path", "/org/mpris/MediaPlayer2",
              "--method", f"org.mpris.MediaPlayer2.Player.{method}"])
        return
    # Volume: PipeWire's wpctl, with PulseAudio's pactl as a fallback.
    wpctl = {"volume_up": ["set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"],
             "volume_down": ["set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
             "mute": ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]}[action]
    if _run(["wpctl"] + wpctl) is not None:
        return
    pactl = {"volume_up": ["set-sink-volume", "@DEFAULT_SINK@", "+5%"],
             "volume_down": ["set-sink-volume", "@DEFAULT_SINK@", "-5%"],
             "mute": ["set-sink-mute", "@DEFAULT_SINK@", "toggle"]}[action]
    if _run(["pactl"] + pactl) is None:
        log.warning("Volume control needs wpctl (PipeWire) or pactl")


_WIN_TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
if ($env:DMA_CLEAR) {
    [Windows.UI.Notifications.ToastNotificationManager]::History.Remove(
        $env:DMA_CLEAR, 'dma', $env:DMA_APPID)
    return
}
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($env:DMA_XML)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
if ($env:DMA_TAG) { $toast.Tag = $env:DMA_TAG; $toast.Group = 'dma' }
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:DMA_APPID).Show($toast)
"""


WIN_APP_ID = "DesktopMqttAgent"
_POWERSHELL_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
_win_app_id = None


def _windows_app_id():
    r"""Registers the agent as a notification sender (name + icon) for this user.

    Windows shows toasts of an app ID registered under HKCU\Software\Classes\
    AppUserModelId with its DisplayName and IconUri. No admin rights needed.
    Falls back to PowerShell's ID when that fails.
    """
    global _win_app_id
    if _win_app_id:
        return _win_app_id
    try:
        import winreg
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               rf"Software\Classes\AppUserModelId\{WIN_APP_ID}")
        with key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            icon = BASE_DIR / "icon.png"
            if icon.exists():
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon))
        _win_app_id = WIN_APP_ID
    except OSError as exc:
        log.warning("Could not register the notification sender (%s); using PowerShell's", exc)
        _win_app_id = _POWERSHELL_APP_ID
    return _win_app_id


def queue_request(data):
    """Hands a request to the running agent (used by the tray app and notification buttons)."""
    REQUESTS_DIR.mkdir(exist_ok=True)
    data = dict(data, created=time.time())
    name = f"{time.time_ns()}_{os.getpid()}"
    tmp = REQUESTS_DIR / f"{name}.tmp"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, REQUESTS_DIR / f"{name}.json")


def take_requests():
    """Requests waiting for the agent, oldest first; each file is removed when read."""
    try:
        files = sorted(REQUESTS_DIR.glob("*.json"))
    except OSError:
        return []
    out = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        try:
            f.unlink()
        except OSError:
            continue
        # Drop old ones, e.g. a button pressed while the agent wasn't running.
        if isinstance(data, dict) and time.time() - data.get("created", 0) < 300:
            out.append(data)
    return out


def _clean_action_id(text):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text))[:64] or "action"


def _clean_url(url):
    """Only http(s) links may be opened from a notification, nothing else (file:, ms-settings:...)."""
    url = str(url or "").strip()
    return url[:2000] if re.match(r"https?://[^\s\"<>]+$", url) else None


def open_url(url):
    url = _clean_url(url)
    if not url:
        return
    if IS_WINDOWS:
        os.startfile(url)  # noqa: S606 - http(s) only, see _clean_url
    else:
        subprocess.Popen(["xdg-open", url], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


_protocol_registered = False


def _register_protocol():
    """Windows: notification buttons open desktopmqttagent:..., which runs this script
    with --action; that only drops a request file for the running agent."""
    global _protocol_registered
    if _protocol_registered:
        return
    import winreg
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"
    command = f'"{exe}" "{BASE_DIR / "desktop_mqtt_agent.py"}" --action "%1"'
    root = rf"Software\Classes\{PROTOCOL}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f"URL:{APP_NAME}")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{root}\shell\open\command") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)
    _protocol_registered = True


def handle_action_uri(uri):
    """desktopmqttagent:action?id=...&title=... (from a notification button)."""
    query = urllib.parse.urlparse(uri).query or uri.partition("?")[2]
    params = urllib.parse.parse_qs(query)
    action = params.get("id", [""])[0]
    if action:
        queue_request({"type": "event", "action": _clean_action_id(action),
                       "title": params.get("title", [""])[0][:100],
                       "source": "notification"})


def _fetch_image(image):
    """Local file for a notification image: a path, or a downloaded http(s) URL."""
    if not image:
        return None
    image = str(image)
    if re.match(r"https?://", image):
        CACHE_DIR.mkdir(exist_ok=True)
        for old in CACHE_DIR.glob("img_*"):  # keep the cache small
            try:
                if time.time() - old.stat().st_mtime > 86400:
                    old.unlink()
            except OSError:
                pass
        ext = os.path.splitext(urllib.parse.urlparse(image).path)[1][:5] or ".png"
        target = CACHE_DIR / f"img_{uuid.uuid5(uuid.NAMESPACE_URL, image).hex[:16]}{ext}"
        try:
            with urllib.request.urlopen(image, timeout=8) as resp:
                target.write_bytes(resp.read(10_000_000))
            return target
        except Exception as exc:  # noqa: BLE001
            log.warning("Notification image could not be downloaded: %s", exc)
            return None
    path = Path(image)
    return path if path.is_file() else None


_LINUX_NOTIFY_ACTIONS = {}   # notification id -> {action id: label}
_linux_action_monitor = None


def _linux_watch_actions():
    """Listens for clicks on notification buttons (ActionInvoked) on the session bus."""
    while True:
        try:
            proc = subprocess.Popen(["gdbus", "monitor", "--session", "--dest",
                                     "org.freedesktop.Notifications"],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            for line in proc.stdout:
                match = re.search(r"ActionInvoked \(uint32 (\d+), '([^']*)'\)", line)
                if not match:
                    continue
                labels = _LINUX_NOTIFY_ACTIONS.pop(int(match.group(1)), None)
                if labels is None or match.group(2) not in labels:
                    continue
                label, link = labels[match.group(2)]
                if link:
                    open_url(link)
                else:
                    queue_request({"type": "event", "action": match.group(2),
                                   "title": label, "source": "notification"})
        except OSError as exc:
            log.debug("Notification button monitor: %s", exc)
        time.sleep(10)


_LINUX_NOTIFY_TAGS = {}      # tag -> notification id (to replace or close it)


def _clean_tag(tag):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(tag))[:64] if tag else None


def _run_toast_script(env_extra):
    encoded = base64.b64encode(_WIN_TOAST_SCRIPT.encode("utf-16-le")).decode()
    env = dict(os.environ, DMA_APPID=_windows_app_id(), **env_extra)
    subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive",
                      "-EncodedCommand", encoded], env=env,
                     creationflags=CREATE_NO_WINDOW)


def clear_notification(tag):
    """Removes the notification with this tag (from the screen and the notification centre)."""
    tag = _clean_tag(tag)
    if not tag:
        return
    if IS_WINDOWS:
        _run_toast_script({"DMA_CLEAR": tag})
        return
    nid = _LINUX_NOTIFY_TAGS.pop(tag, None)
    if nid is not None:
        _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
              "--object-path", "/org/freedesktop/Notifications",
              "--method", "org.freedesktop.Notifications.CloseNotification", str(nid)])


def show_notification(title, message, actions=None, image=None, high=False, url=None, tag=None):
    """Desktop notification, optionally with buttons, an image and high priority.

    The text travels as data (env/escaped), never as code.
    actions: [(id, label)] or [(id, label, link)]. A press is sent to Home Assistant as
    an 'Action' event; a button with an http(s) link opens that link instead.
    url: http(s) link opened when the notification itself is clicked.
    tag: a later notification with the same tag replaces this one; clear_notification(tag)
    removes it.
    """
    tag = _clean_tag(tag)
    actions = [(_clean_action_id(a[0]), str(a[1])[:60], _clean_url(a[2]) if len(a) > 2 else None)
               for a in (actions or [])][:5]
    url = _clean_url(url)
    picture = _fetch_image(image)
    if IS_WINDOWS:
        from xml.sax.saxutils import escape, quoteattr
        launch = f" launch={quoteattr(url)} activationType=\"protocol\"" if url else ""
        parts = [f'<toast{" scenario=" + quoteattr("urgent") if high else ""}{launch}>',
                 '<visual><binding template="ToastGeneric">',
                 f"<text>{escape(title)}</text><text>{escape(message)}</text>"]
        if picture:
            parts.append(f'<image placement="hero" src={quoteattr(picture.resolve().as_uri())}/>')
        parts.append("</binding></visual>")
        if any(not link for _a, _l, link in actions):
            try:
                _register_protocol()
            except OSError as exc:
                log.warning("Notification buttons unavailable: %s", exc)
                actions = [a for a in actions if a[2]]
        if actions:
            parts.append("<actions>")
            for action_id, label, link in actions:
                uri = link or f"{PROTOCOL}:action?" + urllib.parse.urlencode(
                    {"id": action_id, "title": label})
                parts.append(f'<action content={quoteattr(label)} activationType="protocol" '
                             f"arguments={quoteattr(uri)}/>")
            parts.append("</actions>")
        parts.append("</toast>")
        _run_toast_script({"DMA_XML": "".join(parts), "DMA_TAG": tag or ""})
        return
    global _linux_action_monitor
    linux_actions = [(a, label) for a, label, _link in actions]
    if url:
        linux_actions.insert(0, ("default", title or "Open"))
    action_list = "[" + ", ".join(_gvariant_string(x) for pair in linux_actions for x in pair) + "]"
    if action_list == "[]":
        action_list = "@as []"
    hints = []
    if high:
        hints.append("'urgency': <byte 2>")
    if picture:
        hints.append(f"'image-path': <{_gvariant_string(picture.resolve().as_uri())}>")
    hint_text = "{" + ", ".join(hints) + "}" if hints else "@a{sv} {}"
    res = _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                "--object-path", "/org/freedesktop/Notifications",
                "--method", "org.freedesktop.Notifications.Notify",
                _gvariant_string(APP_NAME), str(_LINUX_NOTIFY_TAGS.get(tag, 0)),
                _gvariant_string("dialog-information"),
                _gvariant_string(title), _gvariant_string(message), action_list,
                hint_text, "-1"])
    if res is None:
        log.warning("Notification could not be shown (no notification service?)")
        return
    if tag:
        match = re.search(r"(\d+)", res)
        if match:
            _LINUX_NOTIFY_TAGS[tag] = int(match.group(1))
            if len(_LINUX_NOTIFY_TAGS) > 50:
                _LINUX_NOTIFY_TAGS.pop(next(iter(_LINUX_NOTIFY_TAGS)))
    if linux_actions:
        match = re.search(r"(\d+)", res)
        if match:
            buttons = {a: (label, link) for a, label, link in actions}
            if url:
                buttons["default"] = (title, url)
            _LINUX_NOTIFY_ACTIONS[int(match.group(1))] = buttons
            if len(_LINUX_NOTIFY_ACTIONS) > 50:
                _LINUX_NOTIFY_ACTIONS.pop(next(iter(_LINUX_NOTIFY_ACTIONS)))
        if _linux_action_monitor is None:
            _linux_action_monitor = threading.Thread(target=_linux_watch_actions,
                                                     daemon=True, name="notify-actions")
            _linux_action_monitor.start()


# --------------------------------------------------------------------------- #
# Updates from GitHub (the 'Agent' update entity in Home Assistant)
# --------------------------------------------------------------------------- #
GITHUB_REPO = "Vstromnerd/desktop-mqtt-agent-for-HomeAssistant"
GITHUB_BRANCH = "main"
UPDATE_CHECK_HOURS = 6
UPDATE_KEEP = {"config.ini", "status.json", ".published_components.json"}  # never overwritten
UPDATE = {"latest": None, "checked": 0.0, "in_progress": False, "error": ""}
TASK_NAME = "Desktop MQTT Agent"   # Windows scheduled task made by setup.ps1


def _version_tuple(text):
    return tuple(int(x) for x in re.findall(r"\d+", str(text))[:3])


def latest_version():
    """VERSION of the agent on GitHub's main branch, or None."""
    url = (f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/"
           "desktop_mqtt_agent.py")
    req = urllib.request.Request(url, headers={"User-Agent": APP_SLUG})
    with urllib.request.urlopen(req, timeout=15) as resp:
        head = resp.read(8192).decode("utf-8", errors="ignore")
    match = re.search(r'^VERSION = "([^"]+)"', head, re.M)
    return match.group(1) if match else None


def check_for_update(force=False):
    """Refreshes UPDATE['latest'] at most every few hours (in a thread)."""
    if not force and time.time() - UPDATE["checked"] < UPDATE_CHECK_HOURS * 3600:
        return
    UPDATE["checked"] = time.time()

    def work():
        try:
            found = latest_version()
            if found:
                if found != UPDATE["latest"]:
                    log.info("Newest version on GitHub: %s (running %s)", found, VERSION)
                UPDATE["latest"] = found
        except Exception as exc:  # noqa: BLE001 - offline, rate limit: try again later
            log.debug("Update check failed: %s", exc)
            UPDATE["checked"] = time.time() - UPDATE_CHECK_HOURS * 3600 + 900  # retry in 15 min
    threading.Thread(target=work, daemon=True, name="update-check").start()


def install_update(on_done):
    """Downloads the main branch from GitHub over the agent's folder, updates the Python
    packages and restarts the agent. config.ini and the stored password are kept.
    Only the fixed GitHub repository above is used, never a URL from MQTT."""
    import io
    import shutil
    import zipfile
    try:
        url = f"https://codeload.github.com/{GITHUB_REPO}/zip/refs/heads/{GITHUB_BRANCH}"
        req = urllib.request.Request(url, headers={"User-Agent": APP_SLUG})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read(50_000_000)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.namelist() if not n.endswith("/")]
            root = names[0].split("/", 1)[0] + "/"
            if f"{root}desktop_mqtt_agent.py" not in names:
                raise ValueError("unexpected archive layout")
            base = BASE_DIR.resolve()
            for name in names:
                rel = name[len(root):]
                target = (BASE_DIR / rel).resolve()
                if not rel or rel in UPDATE_KEEP or base not in target.parents:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        log.info("Update downloaded; updating Python packages")
        python = sys.executable
        if python.lower().endswith("pythonw.exe"):
            python = python[:-11] + "python.exe"
        reqs = ["requirements.txt"] + (["requirements-windows.txt"] if IS_WINDOWS else [])
        for req_file in reqs:
            if (BASE_DIR / req_file).is_file():
                try:
                    subprocess.run([python, "-m", "pip", "install", "--quiet", "--upgrade",
                                    "-r", str(BASE_DIR / req_file)], cwd=str(BASE_DIR),
                                   capture_output=True, timeout=600,
                                   creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    log.warning("Updating packages from %s failed: %s", req_file, exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("Update failed")
        UPDATE.update(in_progress=False, error=str(exc)[:200])
        on_done(False)
        return
    log.info("Update installed; restarting the agent")
    on_done(True)


# Runs in a separate pythonw process (no console window): waits until this agent has
# exited, then starts it again through the scheduled task, or directly if there is none.
_RESTART_HELPER = """
import subprocess, sys, time
import psutil
pid, task, script, folder = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
end = time.time() + 60
while psutil.pid_exists(pid) and time.time() < end:
    time.sleep(0.5)
time.sleep(1)
try:
    ok = subprocess.run(["schtasks", "/Run", "/TN", task], capture_output=True,
                        creationflags=0x08000000).returncode == 0
except (OSError, ValueError):
    ok = False
if not ok:
    subprocess.Popen([sys.executable, script], cwd=folder)
"""


def restart_agent():
    """Starts the agent again after this copy has stopped (the instance lock is freed then)."""
    if IS_WINDOWS:
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            exe = exe[:-10] + "pythonw.exe"
        # Arguments as a list, no cmd.exe: cmd does not understand the quoting Python
        # adds, which made 1.8.0 and 1.9.0 show "Cannot find \\" instead of restarting.
        subprocess.Popen([exe, "-c", _RESTART_HELPER, str(os.getpid()), TASK_NAME,
                          str(BASE_DIR / "desktop_mqtt_agent.py"), str(BASE_DIR)],
                         cwd=str(BASE_DIR), close_fds=True,
                         creationflags=subprocess.DETACHED_PROCESS
                         | subprocess.CREATE_NEW_PROCESS_GROUP)
    # Linux: the systemd service has Restart=on-failure; main() exits with code 3.


def run_custom_command(command):
    """Runs a command from the [commands] section of config.ini (never from MQTT)."""
    home = str(Path.home())
    if IS_WINDOWS:
        subprocess.Popen(command, shell=True, cwd=home, creationflags=CREATE_NO_WINDOW)
    else:
        subprocess.Popen(command, shell=True, cwd=home, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --------------------------------------------------------------------------- #
# Audio: volume, mute, output device (Windows: pycaw; Linux: wpctl/pactl)
# --------------------------------------------------------------------------- #
def _win_com():
    """pycaw's AudioUtilities, with COM started in the calling thread."""
    import comtypes
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities


def get_volume():
    """(volume 0-100, muted) of the default output, or (None, None)."""
    if IS_WINDOWS:
        try:
            vol = _win_com().GetSpeakers().EndpointVolume
            return round(vol.GetMasterVolumeLevelScalar() * 100), bool(vol.GetMute())
        except Exception:  # noqa: BLE001 - pycaw missing, no audio device, ...
            return None, None
    out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    if out:
        match = re.search(r"([\d.]+)", out)
        if match:
            return round(float(match.group(1)) * 100), "MUTED" in out
    vol = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
    mute = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
    if vol:
        match = re.search(r"(\d+)%", vol)
        if match:
            return int(match.group(1)), bool(mute and "yes" in mute)
    return None, None


def set_volume(percent):
    percent = max(0, min(100, int(round(float(percent)))))
    if IS_WINDOWS:
        _win_com().GetSpeakers().EndpointVolume.SetMasterVolumeLevelScalar(percent / 100, None)
        return
    if _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{percent / 100:.2f}"]) is None:
        _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%"])


def set_mute(muted):
    if IS_WINDOWS:
        _win_com().GetSpeakers().EndpointVolume.SetMute(1 if muted else 0, None)
        return
    if _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"]) is None:
        _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0"])


def list_audio_outputs():
    """([(device id, name)], current device id) of the active output devices."""
    if IS_WINDOWS:
        try:
            utils = _win_com()
            from pycaw.constants import DEVICE_STATE, EDataFlow
            devices = utils.GetAllDevices(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
            current = utils.GetSpeakers().id
            return [(d.id, d.FriendlyName or d.id) for d in devices], current
        except Exception:  # noqa: BLE001
            return [], None
    current = _run(["pactl", "get-default-sink"])
    out = _run(["pactl", "-f", "json", "list", "sinks"], timeout=5)
    if out:
        try:
            sinks = json.loads(out)
            return [(x["name"], x.get("description") or x["name"]) for x in sinks], current
        except (ValueError, KeyError, TypeError):
            pass
    out = _run(["pactl", "list", "short", "sinks"])
    if out:
        names = [line.split("\t")[1] for line in out.splitlines() if "\t" in line]
        return [(n, n) for n in names], current
    return [], None


def set_audio_output(device_id):
    if IS_WINDOWS:
        utils = _win_com()
        from pycaw.constants import ERole
        utils.SetDefaultDevice(device_id, roles=[ERole.eConsole, ERole.eMultimedia,
                                                 ERole.eCommunications])
        return
    _run(["pactl", "set-default-sink", device_id])


# --------------------------------------------------------------------------- #
# What's playing (Windows: media session API through winrt; Linux: MPRIS)
# --------------------------------------------------------------------------- #
def _win_media_info():
    import asyncio
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as Manager)

    async def read():
        manager = await Manager.request_async()
        session = manager.get_current_session()
        if session is None:
            return None
        props = await session.try_get_media_properties_async()
        status = int(session.get_playback_info().playback_status)
        app = session.source_app_user_model_id or ""
        app = app.split("!")[-1]
        app = app[:-4] if app.lower().endswith(".exe") else app
        return {"title": (props.title if props else "") or "",
                "artist": (props.artist if props else "") or "",
                "app": app,
                "status": {3: "stopped", 4: "playing", 5: "paused"}.get(status, "idle")}
    return asyncio.run(read())


def _gvariant_value(text, key):
    """Reads one string (or the first of a string list) from gdbus' GVariant output."""
    match = re.search(r"'%s': <\[?(?:'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\")" % re.escape(key),
                      text)
    if not match:
        return ""
    value = match.group(1) if match.group(1) is not None else match.group(2)
    return value.encode().decode("unicode_escape", errors="ignore") if "\\" in value else value


def _linux_media_info():
    player = _linux_mpris_player()
    if not player:
        return None

    def prop(name):
        return _run(["gdbus", "call", "--session", "--dest", player,
                     "--object-path", "/org/mpris/MediaPlayer2",
                     "--method", "org.freedesktop.DBus.Properties.Get",
                     "org.mpris.MediaPlayer2.Player", name]) or ""
    meta = prop("Metadata")
    status = prop("PlaybackStatus")
    app = player.split("org.mpris.MediaPlayer2.", 1)[-1].split(".")[0]
    return {"title": _gvariant_value(meta, "xesam:title"),
            "artist": _gvariant_value(meta, "xesam:artist"),
            "app": app,
            "status": ("playing" if "Playing" in status else
                       "paused" if "Paused" in status else "stopped")}


def media_info():
    """{'title', 'artist', 'app', 'status'} of the current media, or None."""
    try:
        if IS_WINDOWS:
            return _win_media_info()
        if IS_LINUX:
            return _linux_media_info()
    except BaseException as exc:  # noqa: BLE001 - incl. asyncio.CancelledError
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        log.debug("Media info not available: %r", exc)
    return None


def media_available():
    if IS_WINDOWS:
        import importlib.util
        try:
            return importlib.util.find_spec("winrt.windows.media.control") is not None
        except (ImportError, ValueError):
            return False
    return IS_LINUX and bool(shutil_which("gdbus"))


def shutil_which(cmd):
    import shutil
    return shutil.which(cmd)


# --------------------------------------------------------------------------- #
# Power mode (Windows 10/11 power slider; Linux power-profiles-daemon/tuned-ppd)
# --------------------------------------------------------------------------- #
POWER_MODES = ("saver", "balanced", "performance")
_WIN_OVERLAYS = {"saver": "961cc777-2547-4f9d-8174-7d86181b8a7a",
                 "balanced": "00000000-0000-0000-0000-000000000000",
                 "performance": "ded574b5-45a0-4f42-8737-46345c09c238"}
_WIN_OVERLAY_EXTRA = {"3af9b8d9-7c97-431d-ad78-34a8bfea439f": "balanced"}  # Win10 "better performance"
_LINUX_PROFILES = {"saver": "power-saver", "balanced": "balanced", "performance": "performance"}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


def get_power_mode():
    if IS_WINDOWS:
        try:
            guid = _GUID()
            if ctypes.windll.powrprof.PowerGetEffectiveOverlayScheme(ctypes.byref(guid)) != 0:
                return None
            value = str(uuid.UUID(bytes_le=bytes(guid)))
        except (AttributeError, OSError):
            return None
        for mode, gid in _WIN_OVERLAYS.items():
            if gid == value:
                return mode
        return _WIN_OVERLAY_EXTRA.get(value, "balanced")
    out = _run(["powerprofilesctl", "get"])
    if not out:
        return None
    for mode, name in _LINUX_PROFILES.items():
        if out.strip() == name:
            return mode
    return None


def set_power_mode(mode):
    if mode not in POWER_MODES:
        return
    if IS_WINDOWS:
        guid = _GUID.from_buffer_copy(uuid.UUID(_WIN_OVERLAYS[mode]).bytes_le)
        result = ctypes.windll.powrprof.PowerSetActiveOverlayScheme(guid)
        if result != 0:
            log.warning("Power mode could not be set (error %s). With a custom power plan "
                        "(e.g. High performance) Windows hides the power mode slider.", result)
        return
    if _run(["powerprofilesctl", "set", _LINUX_PROFILES[mode]]) is None:
        log.warning("Power mode needs powerprofilesctl (power-profiles-daemon or tuned-ppd)")


# --------------------------------------------------------------------------- #
# Restart pending, extra drives, clipboard, log off
# --------------------------------------------------------------------------- #
def restart_pending():
    """Is the PC waiting for a restart to finish updates?"""
    if IS_WINDOWS:
        import winreg
        for path in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
                     r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending"):
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path))
                return True
            except OSError:
                continue
        return False
    if os.path.exists("/run/reboot-required"):
        return True
    out = _run(["rpm-ostree", "status", "--json"], timeout=20)
    if out:
        try:
            deployments = json.loads(out).get("deployments") or []
            # Atomic distros: a newer image is staged as the first deployment.
            return bool(deployments) and not deployments[0].get("booted", True)
        except ValueError:
            return None
    return None


# Windows Update: which updates are waiting to be installed. The search asks the
# Windows Update service and can take a minute, so it runs in a thread a few times a day.
WINUPDATE_CHECK_HOURS = 4
WINUPDATE = {"count": None, "titles": [], "checked": 0, "running": False}
_WIN_UPDATE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$searcher = (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher()
$result = $searcher.Search("IsInstalled=0 and IsHidden=0")
$titles = @($result.Updates | ForEach-Object { $_.Title })
ConvertTo-Json -Compress -InputObject @{ count = $titles.Count; titles = $titles }
"""


def windows_updates():
    """(count, titles) of updates Windows Update has found but not installed yet,
    or (None, []) when the search fails. Slow: call it from a thread."""
    if not IS_WINDOWS:
        return None, []
    encoded = base64.b64encode(_WIN_UPDATE_SCRIPT.encode("utf-16-le")).decode()
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive",
                              "-EncodedCommand", encoded], capture_output=True,
                             timeout=300, creationflags=CREATE_NO_WINDOW)
        data = json.loads(out.stdout.decode("utf-8", errors="ignore").strip() or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        log.debug("Windows Update search failed: %s", exc)
        return None, []
    if "count" not in data:
        log.debug("Windows Update search failed: %s",
                  out.stderr.decode("utf-8", errors="ignore").strip()[:300])
        return None, []
    titles = data.get("titles") or []
    if isinstance(titles, str):
        titles = [titles]
    return int(data["count"]), [str(t)[:200] for t in titles][:20]


def check_windows_updates(on_change=None, force=False):
    """Refreshes WINUPDATE at most every few hours, in a thread."""
    if WINUPDATE["running"] or (not force and time.time() - WINUPDATE["checked"]
                                < WINUPDATE_CHECK_HOURS * 3600):
        return
    WINUPDATE.update(running=True, checked=time.time())

    def work():
        try:
            count, titles = windows_updates()
            if count is None:
                WINUPDATE["checked"] = time.time() - WINUPDATE_CHECK_HOURS * 3600 + 1800
                return  # keep the last result; try again in 30 min
            changed = (count, titles) != (WINUPDATE["count"], WINUPDATE["titles"])
            WINUPDATE.update(count=count, titles=titles)
            if changed:
                log.info("Windows updates waiting: %s", count)
                if on_change:
                    on_change()
        finally:
            WINUPDATE["running"] = False
    threading.Thread(target=work, daemon=True, name="windows-updates").start()


_SKIP_FS = {"squashfs", "tmpfs", "overlay", "devtmpfs", "proc", "sysfs", "iso9660",
            "fuse.portal", "nsfs", "autofs"}


def extra_drives():
    """{key: (label, mountpoint)} for drives other than the system drive."""
    drives = {}
    try:
        parts = psutil.disk_partitions(all=False)
    except OSError:
        return drives
    for part in parts:
        mount = part.mountpoint
        if IS_WINDOWS:
            if "fixed" not in part.opts or mount.upper().startswith("C:"):
                continue
            letter = mount[:1].upper()
            drives[f"disk_{letter.lower()}"] = (f"{letter}:", mount)
        else:
            if not mount.startswith(("/run/media/", "/mnt/", "/media/")) or part.fstype in _SKIP_FS:
                continue
            label = os.path.basename(mount.rstrip("/")) or mount
            key = "disk_" + (re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "extra")
            drives.setdefault(key, (label, mount))
    return drives


def set_clipboard(text):
    if IS_WINDOWS:
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        data = text.encode("utf-16-le") + b"\0\0"
        for _ in range(5):  # another program may have the clipboard open
            if user32.OpenClipboard(None):
                break
            time.sleep(0.1)
        else:
            raise OSError("clipboard is busy")
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
            ptr = kernel32.GlobalLock(handle)
            ctypes.memmove(ptr, data, len(data))
            kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(13, handle)  # CF_UNICODETEXT
        finally:
            user32.CloseClipboard()
        return
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil_which(cmd[0]):
            subprocess.run(cmd, input=text, text=True, timeout=5)
            return
    if _run(["gdbus", "call", "--session", "--dest", "org.kde.klipper", "--object-path",
             "/klipper", "--method", "org.kde.klipper.klipper.setClipboardContents",
             _gvariant_string(text)]) is None:
        log.warning("Clipboard needs wl-copy, xclip or KDE's Klipper")


def log_off():
    if IS_WINDOWS:
        subprocess.Popen(["shutdown", "/l"], creationflags=CREATE_NO_WINDOW)
        return
    sid = _linux_session()
    subprocess.Popen(["loginctl", "terminate-session"] + ([sid] if sid else []))


# --------------------------------------------------------------------------- #
# Privacy mode: temporarily don't report the active app, media, camera and microphone
# --------------------------------------------------------------------------- #
def privacy_until():
    """None = off, 0 = on until turned off, else a time stamp."""
    try:
        data = json.loads(PRIVACY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    until = data.get("until")
    if until and until > 0 and time.time() > until:
        return None
    return until


def set_privacy(minutes):
    """minutes: None/negative = off, 0 = until turned off, N = for N minutes."""
    if minutes is None or minutes < 0:
        try:
            PRIVACY_FILE.unlink()
        except OSError:
            pass
        return
    write_json_atomic(PRIVACY_FILE, {"until": 0 if minutes == 0 else time.time() + minutes * 60})


# --------------------------------------------------------------------------- #
# LibreHardwareMonitor (optional, for temperatures and GPU)
# --------------------------------------------------------------------------- #
_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")


def _walk_lhm(node, path, found):
    text = node.get("Text", "")
    new_path = path + [text]
    children = node.get("Children") or []
    if not children and node.get("Value"):
        found.append(("/".join(new_path), node["Value"]))
    for child in children:
        _walk_lhm(child, new_path, found)


def read_lhm(url, wanted):
    """Returns {key: value} for every path suffix in `wanted`."""
    result = {key: None for key in wanted}
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            tree = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - LHM is optional, never crash on it
        log.debug("LibreHardwareMonitor not reachable: %s", exc)
        return result
    leaves = []
    _walk_lhm(tree, [], leaves)
    for key, suffix in wanted.items():
        for leaf_path, value in leaves:
            if leaf_path.endswith(suffix):
                match = _NUMBER.search(value)
                if match:
                    result[key] = float(match.group().replace(",", "."))
                break
    return result


# --------------------------------------------------------------------------- #
# Agent
# --------------------------------------------------------------------------- #
SLEEP_TIMER = {"end": None, "minutes": 0}   # survives a config reload
SLEEP_TIMER_OPTIONS = (0, 15, 30, 45, 60, 90, 120)
_PENDING_POWER = None                        # Linux: the waiting shut down/restart


class Agent:
    def __init__(self, cfg: configparser.ConfigParser, config_path: Path = None):
        global _WAYLAND_IDLE
        self.cfg = cfg
        self.config_path = config_path
        self.config_sig = file_signature(config_path) if config_path else None
        self.interval = max(5, cfg.getint("agent", "interval"))
        self.in_use_idle = cfg.getint("agent", "in_use_idle_minutes") * 60
        self.allow_power = cfg.getboolean("agent", "allow_power_commands")
        self.media = cfg.getboolean("agent", "media_controls")
        self.notifications = cfg.getboolean("agent", "notifications")
        self.lhm_enabled = cfg.getboolean("lhm", "enabled")
        self.commands = load_commands(config_path) if config_path else {}
        # On Linux the kernel reports temperatures itself, no extra tool needed.
        self.native_hw = IS_LINUX and any(v is not None for v in read_linux_hw().values())
        self.has_battery = battery_percent() is not None
        self.camera_mic = cfg.getboolean("agent", "camera_mic")
        self.has_camera = self.camera_mic and camera_in_use() is not None
        self.has_mic = self.camera_mic and microphone_in_use() is not None
        self.has_dnd = do_not_disturb() is not None
        self.network_speed = cfg.getboolean("agent", "network_speed")
        self.net = NetworkSpeed()
        if self.network_speed:
            self.net.read()  # prime
        self.disconnects = []
        self.woke_at = 0            # when the PC last woke up from sleep
        self.duplicate_warned = 0
        self.audio = cfg.getboolean("agent", "audio_control")
        self.has_volume = self.audio and get_volume()[0] is not None
        self.output_map = self._output_map(list_audio_outputs()[0]) if self.audio else {}
        self.media_info = cfg.getboolean("agent", "media_info") and media_available()
        self.power_mode = cfg.getboolean("agent", "power_mode") and get_power_mode() is not None
        self.clipboard = cfg.getboolean("agent", "clipboard")
        self.drives = extra_drives() if cfg.getboolean("agent", "extra_disks") else {}
        self.check_restart = cfg.getboolean("agent", "restart_pending")
        self.win_updates = IS_WINDOWS and cfg.getboolean("agent", "windows_updates")
        self.updates = cfg.getboolean("agent", "updates")
        self.update_published = None
        self.restart_state, self.restart_checked = None, 0
        if self.check_restart:
            self.restart_state, self.restart_checked = restart_pending(), time.time()
        self.hw_extra = set()
        if self.native_hw:
            hw = read_linux_hw()
            self.hw_extra = {k for k in ("gpu_mem", "gpu_power") if hw.get(k) is not None}
        elif cfg.getboolean("lhm", "enabled"):
            extra = read_lhm(cfg.get("lhm", "url"), {k: cfg.get("lhm", k)
                                                     for k in ("gpu_mem", "gpu_power")})
            self.hw_extra = {k for k, v in extra.items() if v is not None}
        self.round = 0
        self.refresh_now = threading.Event()   # a setting changed: send the status right away
        if IS_LINUX and _WAYLAND_IDLE is None:
            _WAYLAND_IDLE = WaylandIdleMonitor()
            _WAYLAND_IDLE.start()

        lang = cfg.get("device", "language").strip().lower()
        if lang not in NAMES:
            log.warning("Unknown language '%s', using English", lang)
            lang = "en"
        self.t = NAMES[lang]

        self.device_name = cfg.get("device", "name")
        self.device_id = device_id_for(cfg)
        self.prefix = cfg.get("mqtt", "discovery_prefix")
        self.host = cfg.get("mqtt", "host")
        self.port = cfg.getint("mqtt", "port")

        base = f"{APP_SLUG}/{self.device_id}"
        self.state_topic = f"{base}/state"
        self.avail_topic = f"{base}/availability"
        self.command_topic = f"{base}/command"
        self.notify_topic = f"{base}/notify"
        self.set_topic = f"{base}/set"        # set/<name>: volume, muted, audio_output, ...
        self.event_topic = f"{base}/event"    # 'Action' events (notification + tray buttons)
        self.update_topic = f"{base}/update"  # installed and newest version (update entity)
        self.discovery_topic = f"{self.prefix}/device/{self.device_id}/config"

        self.client = None
        self.connected = False
        self.last_error = ""
        self.last_state = {}
        self.suspended_at = None
        self.stop_event = threading.Event()
        self.stop_reason = ""
        self.discovery_pending = False
        self.reload_requested = False   # set when config.ini changed
        self.update_restart = False     # set after an update was installed
        self.retire_device = False      # set when the device ID changed
        psutil.cpu_percent(interval=None)  # prime the first CPU reading

    # ---- discovery ------------------------------------------------------- #
    def _sensor(self, key, **extra):
        comp = {
            "p": "sensor",
            "name": extra.pop("name", None) or self.t[key],
            "unique_id": f"{self.device_id}_{key}",
            "state_topic": self.state_topic,
            "value_template": "{{ value_json.%s }}" % key,
        }
        comp.update(extra)
        return comp

    def _button(self, key, payload, icon, name=None):
        return {
            "p": "button", "name": name or self.t[key],
            "unique_id": f"{self.device_id}_{key}",
            "command_topic": self.command_topic, "payload_press": payload,
            "icon": icon,
        }

    def components(self):
        cmps = {
            "cpu": self._sensor("cpu", unit_of_measurement="%",
                                state_class="measurement", icon="mdi:cpu-64-bit"),
            "ram": self._sensor("ram", unit_of_measurement="%",
                                state_class="measurement", icon="mdi:memory"),
            "disk": self._sensor("disk", unit_of_measurement="%",
                                 name=self.t["disk_linux"] if IS_LINUX else self.t["disk"],
                                 state_class="measurement", icon="mdi:harddisk",
                                 entity_category="diagnostic"),
            "idle": self._sensor("idle", unit_of_measurement="s",
                                 device_class="duration", state_class="measurement"),
            "boot": self._sensor("boot", device_class="timestamp",
                                 entity_category="diagnostic"),
            "app": self._sensor("app", icon="mdi:application"),
            "ip": self._sensor("ip", icon="mdi:ip-network", entity_category="diagnostic"),
            "locked": {
                "p": "binary_sensor", "name": self.t["locked"],
                "unique_id": f"{self.device_id}_locked",
                "state_topic": self.state_topic,
                "value_template": "{{ 'ON' if value_json.locked else 'OFF' }}",
                "icon": "mdi:monitor-lock",
            },
            "in_use": {
                "p": "binary_sensor", "name": self.t["in_use"],
                "unique_id": f"{self.device_id}_in_use",
                "state_topic": self.state_topic,
                "value_template": "{{ 'ON' if value_json.in_use else 'OFF' }}",
                "device_class": "occupancy",
            },
            "lock_btn": self._button("lock_btn", "lock", "mdi:lock"),
            "screen_off_btn": self._button("screen_off_btn", "screen_off", "mdi:monitor-off"),
        }
        def binary(key, icon):
            return {"p": "binary_sensor", "name": self.t[key],
                    "unique_id": f"{self.device_id}_{key}",
                    "state_topic": self.state_topic,
                    "value_template": "{{ 'ON' if value_json.%s else 'OFF' }}" % key,
                    "icon": icon}
        if self.has_camera:
            cmps["camera"] = binary("camera", "mdi:webcam")
        if self.has_mic:
            cmps["microphone"] = binary("microphone", "mdi:microphone")
        if self.has_dnd:
            cmps["dnd"] = binary("dnd", "mdi:bell-off")
        if self.network_speed:
            for key, icon in (("net_down", "mdi:download-network"),
                              ("net_up", "mdi:upload-network")):
                cmps[key] = self._sensor(key, unit_of_measurement="kB/s",
                                         device_class="data_rate",
                                         state_class="measurement", icon=icon)
        if self.has_battery:
            cmps["battery"] = self._sensor("battery", unit_of_measurement="%",
                                           device_class="battery", state_class="measurement")

        def control(platform, key, icon, **extra):
            comp = {"p": platform, "name": self.t[key],
                    "unique_id": f"{self.device_id}_{key}",
                    "state_topic": self.state_topic,
                    "command_topic": f"{self.set_topic}/{key}", "icon": icon}
            comp.update(extra)
            return comp
        if self.has_volume:
            cmps["volume"] = control("number", "volume", "mdi:volume-high",
                                     value_template="{{ value_json.volume }}",
                                     min=0, max=100, step=1, mode="slider",
                                     unit_of_measurement="%")
            cmps["muted"] = control("switch", "muted", "mdi:volume-off",
                                    value_template="{{ 'ON' if value_json.muted else 'OFF' }}")
        if self.output_map:
            cmps["audio_output"] = control("select", "audio_output", "mdi:speaker",
                                           options=list(self.output_map),
                                           value_template="{{ value_json.audio_output }}")
        if self.media_info:
            cmps["now_playing"] = self._sensor(
                "now_playing", icon="mdi:music",
                json_attributes_topic=self.state_topic,
                json_attributes_template="{{ (value_json.media or {}) | tojson }}")
            cmps["media_status"] = self._sensor(
                "media_status", icon="mdi:play-circle", device_class="enum",
                options=["playing", "paused", "stopped", "idle"])
        if self.power_mode:
            cmps["power_mode"] = control("select", "power_mode", "mdi:speedometer",
                                         options=[self.t[f"pm_{m}"] for m in POWER_MODES],
                                         value_template="{{ value_json.power_mode }}")
        if self.check_restart and self.restart_state is not None:
            cmps["restart_pending"] = {
                "p": "binary_sensor", "name": self.t["restart_pending"],
                "unique_id": f"{self.device_id}_restart_pending",
                "state_topic": self.state_topic,
                "value_template": "{{ 'ON' if value_json.restart_pending else 'OFF' }}",
                "icon": "mdi:restart-alert", "entity_category": "diagnostic"}
        if self.win_updates:
            cmps["win_updates"] = self._sensor(
                "win_updates", icon="mdi:microsoft-windows", state_class="measurement",
                entity_category="diagnostic",
                json_attributes_topic=self.state_topic,
                json_attributes_template="{{ {'updates': value_json.win_update_titles or []}"
                                         " | tojson }}")
        for key, (label, _mount) in self.drives.items():
            cmps[key] = self._sensor(key, name=self.t["disk_x"].format(label),
                                     unit_of_measurement="%", state_class="measurement",
                                     icon="mdi:harddisk", entity_category="diagnostic")
        if self.clipboard:
            cmps["clipboard"] = {"p": "text", "name": self.t["clipboard"],
                                 "unique_id": f"{self.device_id}_clipboard",
                                 "command_topic": f"{self.set_topic}/clipboard",
                                 "max": 255, "icon": "mdi:clipboard-text"}
        cmps["privacy"] = control("switch", "privacy", "mdi:incognito",
                                  value_template="{{ 'ON' if value_json.privacy else 'OFF' }}")
        cmps["action_event"] = {"p": "event", "name": self.t["action_event"],
                                "unique_id": f"{self.device_id}_action_event",
                                "state_topic": self.event_topic, "event_types": ["action"],
                                "icon": "mdi:gesture-tap-button"}
        if self.allow_power:
            cmps["sleep_btn"] = self._button("sleep_btn", "sleep", "mdi:sleep")
            cmps["shutdown_btn"] = self._button("shutdown_btn", "shutdown", "mdi:power")
            cmps["restart_btn"] = self._button("restart_btn", "restart", "mdi:restart")
            cmps["logoff_btn"] = self._button("logoff_btn", "logoff", "mdi:logout")
            cmps["cancel_btn"] = self._button("cancel_btn", "cancel", "mdi:cancel")
            cmps["sleep_timer"] = {
                "p": "select", "name": self.t["sleep_timer"],
                "unique_id": f"{self.device_id}_sleep_timer",
                "state_topic": self.state_topic,
                "command_topic": f"{self.set_topic}/sleep_timer",
                "options": [self._timer_label(m) for m in SLEEP_TIMER_OPTIONS],
                "value_template": "{{ value_json.sleep_timer }}", "icon": "mdi:timer-sand"}
        if self.media:
            for key, (payload, icon) in MEDIA_BUTTONS.items():
                cmps[key] = self._button(key, payload, icon)
        if self.updates:
            cmps["update"] = {
                "p": "update", "name": self.t["update"],
                "unique_id": f"{self.device_id}_update",
                "state_topic": self.update_topic,
                "command_topic": self.command_topic, "payload_install": "update",
                "entity_category": "config", "device_class": "firmware",
                "icon": "mdi:update",
            }
        if self.notifications:
            cmps["notify"] = {
                "p": "notify", "name": self.t["notify"],
                "unique_id": f"{self.device_id}_notify",
                "command_topic": self.notify_topic, "icon": "mdi:message-text",
            }
        for slug, (name, _cmd) in self.commands.items():
            cmps[f"cmd_{slug}"] = self._button(f"cmd_{slug}", f"run:{slug}",
                                               "mdi:console", name=name)
        if self.lhm_enabled or self.native_hw:
            cmps["cpu_temp"] = self._sensor("cpu_temp", unit_of_measurement="°C",
                                            device_class="temperature",
                                            state_class="measurement")
            cmps["gpu_temp"] = self._sensor("gpu_temp", unit_of_measurement="°C",
                                            device_class="temperature",
                                            state_class="measurement")
            cmps["gpu_load"] = self._sensor("gpu_load", unit_of_measurement="%",
                                            state_class="measurement",
                                            icon="mdi:expansion-card")
        if "gpu_mem" in self.hw_extra:
            cmps["gpu_mem"] = self._sensor("gpu_mem", unit_of_measurement="%",
                                           state_class="measurement", icon="mdi:memory")
        if "gpu_power" in self.hw_extra:
            cmps["gpu_power"] = self._sensor("gpu_power", unit_of_measurement="W",
                                             device_class="power", state_class="measurement")
        return cmps

    def _timer_label(self, minutes):
        return self.t["timer_off"] if not minutes else f"{minutes} min"

    @staticmethod
    def _output_map(outputs):
        """{unique display name: device id} for the audio output select."""
        names = {}
        for dev_id, name in outputs:
            label, n = name, 2
            while label in names:
                label, n = f"{name} ({n})", n + 1
            names[label] = dev_id
        return names

    def discovery_payload(self, removed=None):
        cmps = self.components()
        # Entities that were announced before but are now switched off: an entry with
        # only "p" removes them from the device in Home Assistant.
        for key, platform in (removed or {}).items():
            cmps[key] = {"p": platform}
        return {
            "dev": {"ids": [f"{LEGACY_DEVICE_PREFIX}{self.device_id}"],
                    "name": self.device_name,
                    "mf": APP_NAME, "sw": VERSION,
                    "mdl": self.t["model_linux"] if IS_LINUX else self.t["model"]},
            "o": {"name": APP_SLUG, "sw": VERSION},
            "availability_topic": self.avail_topic,
            "qos": 1,
            "cmps": cmps,
        }

    # ---- state ----------------------------------------------------------- #
    def _in_use(self, idle, locked):
        if locked:
            return False
        if idle is None:
            # Linux desktop without an idle reading: unlocked counts as in use.
            return IS_LINUX
        return idle < self.in_use_idle

    def collect_state(self):
        idle = idle_seconds()
        locked = is_locked()
        state = {
            "cpu": round(psutil.cpu_percent(interval=None), 1),
            "ram": round(psutil.virtual_memory().percent, 1),
            "disk": system_drive_usage(),
            "idle": idle,
            "boot": datetime.fromtimestamp(psutil.boot_time(), tz=timezone.utc).isoformat(),
            "app": active_app(),
            "ip": local_ip(self.host or "192.0.2.1", self.port),
            "locked": bool(locked),
            "in_use": self._in_use(idle, locked),
        }
        self.round += 1
        privacy = privacy_until() is not None
        state["privacy"] = privacy
        if privacy:  # the user asked not to share what they're doing right now
            state["app"] = None
        if self.has_camera:
            state["camera"] = False if privacy else bool(camera_in_use())
        if self.has_mic:
            state["microphone"] = False if privacy else bool(microphone_in_use())
        if self.has_volume:
            state["volume"], state["muted"] = get_volume()
        if self.output_map:
            outputs, current = list_audio_outputs()
            new_map = self._output_map(outputs)
            if outputs and list(new_map) != list(self.output_map):
                log.info("Audio outputs changed: %s", ", ".join(new_map))
                self.output_map = new_map
                if self.client is not None and self.client.is_connected():
                    self._publish_discovery(self.client)
            state["audio_output"] = next(
                (name for name, dev in self.output_map.items() if dev == current), None)
        if self.media_info:
            info = None if privacy else media_info()
            state["media"] = info or {}
            if info and (info.get("title") or info.get("artist")):
                artist, title = info.get("artist") or "", info.get("title") or ""
                state["now_playing"] = f"{artist} – {title}" if artist and title else (title or artist)
            else:
                state["now_playing"] = None
            state["media_status"] = (info or {}).get("status", "idle") if not privacy else None
        if self.power_mode:
            mode = get_power_mode()
            state["power_mode"] = self.t[f"pm_{mode}"] if mode else None
        if self.check_restart and self.restart_state is not None:
            if time.time() - self.restart_checked > 600:
                self.restart_state = restart_pending()
                self.restart_checked = time.time()
            state["restart_pending"] = bool(self.restart_state)
        if self.win_updates:
            check_windows_updates(on_change=self.refresh_now.set)
            state["win_updates"] = WINUPDATE["count"]
            state["win_update_titles"] = WINUPDATE["titles"]
        for key, (_label, mount) in self.drives.items():
            try:
                state[key] = round(psutil.disk_usage(mount).percent, 1)
            except OSError:
                state[key] = None
        if self.allow_power:
            state["sleep_timer"] = self._timer_label(SLEEP_TIMER["minutes"] if SLEEP_TIMER["end"] else 0)
            state["sleep_at"] = (datetime.fromtimestamp(SLEEP_TIMER["end"], tz=timezone.utc).isoformat()
                                 if SLEEP_TIMER["end"] else None)
        if self.has_dnd:
            state["dnd"] = bool(do_not_disturb())
        if self.network_speed:
            state["net_down"], state["net_up"] = self.net.read()
        if self.has_battery:
            state["battery"] = battery_percent()
        if self.native_hw:
            state.update(read_linux_hw())
        elif self.lhm_enabled:
            state.update(read_lhm(self.cfg.get("lhm", "url"), {
                "cpu_temp": self.cfg.get("lhm", "cpu_temp"),
                "gpu_temp": self.cfg.get("lhm", "gpu_temp"),
                "gpu_load": self.cfg.get("lhm", "gpu_load"),
                **{k: self.cfg.get("lhm", k) for k in self.hw_extra},
            }))
        return state

    def write_status(self):
        write_json_atomic(STATUS_FILE, {
            "version": VERSION, "pid": os.getpid(),
            "platform": "windows" if IS_WINDOWS else "linux",
            "started": STARTED,
            "updated": time.time(), "interval": self.interval,
            "connected": self.connected, "broker": f"{self.host}:{self.port}",
            "device_id": self.device_id, "device_name": self.device_name,
            "suspended": bool(self.suspended_at),
            "last_error": self.last_error,
            "entities": len(self.components()),
            "state": self.last_state,
        })

    # ---- commands -------------------------------------------------------- #
    def _go_offline(self):
        """Report offline right away, so HA doesn't wait for the keepalive timeout."""
        self.suspended_at = time.time()
        info = self.client.publish(self.avail_topic, "offline", qos=1, retain=True)
        info.wait_for_publish(timeout=3)

    def publish_update_state(self, force=False):
        if not self.updates or self.client is None or not self.client.is_connected():
            return
        check_for_update()
        latest = UPDATE["latest"] or VERSION
        if _version_tuple(latest) < _version_tuple(VERSION):
            latest = VERSION  # running a newer copy than GitHub's main branch
        state = {"installed_version": VERSION, "latest_version": latest,
                 "title": APP_NAME, "in_progress": UPDATE["in_progress"],
                 "release_url": f"https://github.com/{GITHUB_REPO}/blob/{GITHUB_BRANCH}/CHANGELOG.md"}
        if force or state != self.update_published:
            self.client.publish(self.update_topic, json.dumps(state), qos=1, retain=True)
            self.update_published = state

    def start_update(self, local=False):
        """Installs the newest version. From Home Assistant only with updates = true;
        from the tray app (someone at this PC asked for it) always."""
        if not self.updates and not local:
            log.warning("Update refused (updates = false)")
            return
        if UPDATE["in_progress"]:
            return
        UPDATE.update(in_progress=True, error="")
        self.publish_update_state()

        def done(ok):
            if ok:
                self.update_restart = True
                self.stop_event.set()
            else:
                self.publish_update_state()
        threading.Thread(target=install_update, args=(done,), daemon=True,
                         name="update").start()

    def handle_command(self, payload: str):
        log.info("Command received: %s", payload)
        if payload == "lock":
            if is_locked():
                log.info("Already locked, nothing to do")
                return
            if IS_LINUX:
                sid = _linux_session()
                subprocess.Popen(["loginctl", "lock-session"] + ([sid] if sid else []))
            else:
                ctypes.windll.user32.LockWorkStation()
            return
        if payload == "screen_off":
            screen_off()
            return
        if payload in _WIN_MEDIA_KEYS:
            if not self.media:
                log.warning("Media command '%s' refused (media_controls = false)", payload)
                return
            media_action(payload)
            return
        if payload == "update":
            self.start_update()
            return
        if payload.startswith("run:"):
            slug = payload[4:]
            if slug not in self.commands:
                log.warning("Unknown custom command '%s' (not in [commands])", slug)
                return
            name, command = self.commands[slug]
            log.info("Running custom command '%s'", name)
            run_custom_command(command)
            return
        if payload not in ("sleep", "shutdown", "restart", "logoff", "cancel"):
            log.warning("Unknown command: %s", payload)
            return
        if not self.allow_power:
            log.warning("Power command '%s' refused (allow_power_commands = false)", payload)
            return
        if payload == "cancel":
            self.cancel_power()
            return
        if payload == "logoff":
            self._go_offline()
            log_off()
            return
        delay = str(self.cfg.getint("agent", "shutdown_delay"))
        if IS_LINUX:
            self._handle_linux_power(payload, delay)
            return
        self._go_offline()
        if payload == "sleep":
            # Note: with hibernation enabled, Windows hibernates instead of sleeping.
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        elif payload == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", delay, "/c", self.t["shutdown_msg"]])
        else:
            subprocess.Popen(["shutdown", "/r", "/t", delay, "/c", self.t["restart_msg"]])

    def _handle_linux_power(self, payload, delay):
        # logind lets the logged-in user do this without sudo.
        actions = {"sleep": "suspend", "shutdown": "poweroff", "restart": "reboot"}
        self._go_offline()
        wait = "0" if payload == "sleep" else delay
        global _PENDING_POWER
        # The Cancel shut down button (or: pkill -f "systemctl poweroff|systemctl reboot") stops it.
        _PENDING_POWER = subprocess.Popen(
            ["sh", "-c", f"sleep {int(wait)}; systemctl {actions[payload]}"],
            start_new_session=True)

    def cancel_power(self):
        """Cancels a waiting shut down/restart and the sleep timer."""
        global _PENDING_POWER
        SLEEP_TIMER.update(end=None, minutes=0)
        if IS_WINDOWS:
            subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=CREATE_NO_WINDOW)
        elif _PENDING_POWER is not None and _PENDING_POWER.poll() is None:
            try:
                os.killpg(_PENDING_POWER.pid, 15)
            except OSError:
                pass
        _PENDING_POWER = None
        log.info("Shut down/restart and sleep timer cancelled")
        self.suspended_at = None
        if self.client is not None:
            self.client.publish(self.avail_topic, "online", qos=1, retain=True)
        self.refresh_now.set()

    def handle_set(self, name, payload):
        """Values set from Home Assistant: set/<name>."""
        if name == "clipboard":
            log.info("Clipboard text received")
        else:
            log.info("Setting received: %s = %s", name, payload[:60])
        if name == "volume" and self.has_volume:
            set_volume(payload)
        elif name == "muted" and self.has_volume:
            set_mute(payload.upper() == "ON")
        elif name == "audio_output" and payload in self.output_map:
            set_audio_output(self.output_map[payload])
        elif name == "power_mode" and self.power_mode:
            for mode in POWER_MODES:
                if self.t[f"pm_{mode}"] == payload:
                    set_power_mode(mode)
        elif name == "sleep_timer" and self.allow_power:
            for minutes in SLEEP_TIMER_OPTIONS:
                if self._timer_label(minutes) == payload:
                    SLEEP_TIMER.update(end=time.time() + minutes * 60 if minutes else None,
                                       minutes=minutes)
                    log.info("Sleep timer: %s", payload)
        elif name == "clipboard" and self.clipboard:
            set_clipboard(payload)
        elif name == "privacy":
            set_privacy(0 if payload.upper() == "ON" else None)
        else:
            log.warning("Unknown or switched off setting: %s", name)
            return
        self.refresh_now.set()

    def handle_request(self, req):
        """A request file from the tray app or a notification button."""
        kind = req.get("type")
        if kind == "event":
            event = {"event_type": "action", "action": _clean_action_id(req.get("action", "")),
                     "title": str(req.get("title", ""))[:100],
                     "source": str(req.get("source", ""))[:20]}
            log.info("Action '%s' (%s)", event["action"], event["source"])
            if self.client is not None and self.client.is_connected():
                self.client.publish(self.event_topic, json.dumps(event), qos=1)
        elif kind == "update":
            log.info("Update requested from the tray app")
            self.start_update(local=True)
        elif kind == "privacy":
            minutes = req.get("minutes")
            set_privacy(minutes)
            log.info("Privacy mode %s", "off" if minutes is None or minutes < 0 else
                     "on" if minutes == 0 else f"on for {minutes} min")
            self.refresh_now.set()

    def handle_notification(self, payload: str):
        if not self.notifications:
            return
        title, message, actions, image, high, url, tag = ("Home Assistant", payload, [], None,
                                                          False, None, None)
        try:  # JSON from mqtt.publish: title, message, actions, image, priority
            data = json.loads(payload)
        except ValueError:
            data = None
        if isinstance(data, dict):
            # also accept the mobile app layout: {"data": {"actions": [...], ...}}
            extra = data.get("data") if isinstance(data.get("data"), dict) else {}
            title = str(data.get("title") or title)
            message = str(data.get("message") or "")
            for item in data.get("actions") or extra.get("actions") or []:
                if isinstance(item, dict) and (item.get("action") or item.get("id")):
                    action = item.get("action") or item.get("id")
                    actions.append((action, item.get("title") or action, item.get("uri")))
                elif isinstance(item, str):
                    actions.append((item, item))
            image = data.get("image") or extra.get("image")
            # click opens a link: 'url' (iOS app layout) or 'clickAction' (Android app layout)
            url = (data.get("url") or extra.get("url") or data.get("clickAction")
                   or extra.get("clickAction"))
            tag = data.get("tag") or extra.get("tag")
        if message == "clear_notification":  # as in the mobile app: remove by tag
            if tag:
                log.info("Notification removed (tag)")
                clear_notification(tag)
            return
            high = str(data.get("priority") or extra.get("priority") or "").lower() in (
                "high", "urgent", "critical")
        if message:
            log.info("Notification received")
            show_notification(title[:200], message[:2000], actions, image, high, url, tag)

    # ---- MQTT ------------------------------------------------------------ #
    def _publish_discovery(self, client):
        try:
            published = json.loads(PUBLISHED_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            published = {}
        before = published.get(self.device_id, {})
        current = {key: comp["p"] for key, comp in self.components().items()}
        removed = {k: p for k, p in before.items() if k not in current}
        if removed:
            log.info("Removing entities from Home Assistant: %s", ", ".join(sorted(removed)))
        client.publish(self.discovery_topic, json.dumps(self.discovery_payload(removed)),
                       qos=1, retain=True)
        client.publish(self.avail_topic, "online", qos=1, retain=True)
        self.update_published = None  # send the update state again after discovery
        published[self.device_id] = current
        write_json_atomic(PUBLISHED_FILE, published)

    def _retire(self):
        """The device ID changed: remove the old device from Home Assistant."""
        log.info("Device ID changes, removing the old device '%s' from Home Assistant",
                 self.device_id)
        self.client.publish(self.discovery_topic, "", qos=1, retain=True)
        info = self.client.publish(self.avail_topic, "", qos=1, retain=True)
        info.wait_for_publish(timeout=3)
        try:
            published = json.loads(PUBLISHED_FILE.read_text(encoding="utf-8"))
            published.pop(self.device_id, None)
            write_json_atomic(PUBLISHED_FILE, published)
        except (OSError, ValueError):
            pass

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        try:
            self._handle_connect(client, reason_code)
        except Exception:  # noqa: BLE001 - paho would otherwise end its thread silently
            log.exception("Error after connecting")

    def _handle_connect(self, client, reason_code):
        if reason_code.is_failure:
            self.last_error = f"Connection refused: {reason_code}"
            log.error("MQTT connection refused: %s", reason_code)
            self.write_status()
            return
        self.connected = True
        self.last_error = ""
        log.info("Connected to MQTT broker")
        client.subscribe(self.command_topic, qos=1)
        client.subscribe(self.notify_topic, qos=1)
        client.subscribe(f"{self.set_topic}/#", qos=1)
        client.subscribe(f"{self.prefix}/status", qos=1)
        self.discovery_pending = True
        self._try_discovery(client)
        self.write_status()

    def _try_discovery(self, client):
        """Announce the entities; on an error, log it and try again next round."""
        try:
            self._publish_discovery(client)
            self.discovery_pending = False
        except Exception:  # noqa: BLE001
            log.exception("Announcing the entities to Home Assistant failed; retrying")

    def _on_message(self, client, userdata, msg):
        payload = msg.payload.decode("utf-8", errors="ignore").strip()
        if msg.topic == f"{self.prefix}/status":
            if payload == "online":  # HA restarted: send discovery again
                log.info("Home Assistant online, discovery published again")
                try:
                    self._publish_discovery(client)
                except Exception:  # noqa: BLE001
                    log.exception("Publishing discovery failed")
            return
        try:
            if msg.topic == self.command_topic:
                self.handle_command(payload)
            elif msg.topic == self.notify_topic:
                self.handle_notification(payload)
            elif msg.topic.startswith(self.set_topic + "/"):
                self.handle_set(msg.topic[len(self.set_topic) + 1:], payload)
        except Exception:  # noqa: BLE001
            log.exception("Handling '%s' failed", payload[:50])

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        try:
            self._handle_disconnect(reason_code)
        except Exception:  # noqa: BLE001
            log.exception("Error after disconnecting")

    def _handle_disconnect(self, reason_code):
        # paho sometimes reports one disconnect twice (keepalive timeout): log it once.
        if self.connected and time.time() - self.woke_at < 90:
            # Expected: the broker dropped the connection while the PC slept.
            log.info("Connection from before sleep closed (%s); reconnecting", reason_code)
        elif self.connected:
            log.warning("Disconnected from MQTT broker (%s); paho reconnects automatically",
                        reason_code)
            self.last_error = f"Disconnected: {reason_code}"
            now = time.time()
            self.disconnects = [t for t in self.disconnects if now - t < 60] + [now]
            # The broker drops a client when another one logs in with the same client ID.
            if len(self.disconnects) >= 3 and now - self.duplicate_warned > 600:
                self.duplicate_warned = now
                self.last_error = ("Connection keeps dropping: another client uses the same "
                                   f"client ID ({APP_SLUG}_{self.device_id})")
                log.warning("The connection keeps dropping right after connecting. Is a second "
                            "copy of the agent running, or does another PC use device ID '%s'?",
                            self.device_id)
        self.connected = False
        self.write_status()

    def _config_changed(self):
        if not self.config_path:
            return False
        sig = file_signature(self.config_path)
        if sig == self.config_sig:
            return False
        time.sleep(0.5)  # let the writer finish
        self.config_sig = file_signature(self.config_path)
        return True

    def _wait(self, seconds):
        """Wait for the next round, but react within a second to a changed config.ini."""
        deadline = time.time() + seconds
        while not self.stop_event.is_set() and time.time() < deadline:
            if self._config_changed():
                new_cfg = load_config(self.config_path)
                self.retire_device = device_id_for(new_cfg) != self.device_id
                self.reload_requested = True
                log.info("config.ini changed, applying the new settings")
                self.stop_event.set()
                return
            for req in take_requests():
                try:
                    self.handle_request(req)
                except Exception:  # noqa: BLE001
                    log.exception("Request failed: %s", req.get("type"))
            if SLEEP_TIMER["end"] and time.time() >= SLEEP_TIMER["end"]:
                SLEEP_TIMER.update(end=None, minutes=0)
                log.info("Sleep timer finished")
                if self.client is not None and self.client.is_connected():
                    self.handle_command("sleep")
            if self.refresh_now.is_set():
                self.refresh_now.clear()
                self.stop_event.wait(1)  # let the change settle, then send the status
                return
            self.stop_event.wait(1)

    def run(self):
        import paho.mqtt.client as mqtt

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"{APP_SLUG}_{self.device_id}")
        user = self.cfg.get("mqtt", "username")
        if user:
            self.client.username_pw_set(user, get_password(self.cfg))
        self.client.will_set(self.avail_topic, "offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(min_delay=2, max_delay=60)

        keepalive = self.cfg.getint("mqtt", "keepalive")

        # Keep trying until the broker is reachable (e.g. network not ready right after logon).
        while not self.stop_event.is_set():
            try:
                self.client.connect(self.host, self.port, keepalive)
                break
            except OSError as exc:
                self.last_error = f"Broker not reachable: {exc}"
                log.warning("Broker %s:%s not reachable (%s), retrying in 15 s",
                            self.host, self.port, exc)
                self.write_status()
                self._wait(15)

        self.client.loop_start()
        last_tick = time.time()
        try:
            while not self.stop_event.is_set():
                try:
                    last_tick = self._round(last_tick)
                except (KeyboardInterrupt, SystemExit):
                    raise
                except BaseException:  # noqa: BLE001 - incl. asyncio.CancelledError: log, go on
                    log.exception("Unexpected error in the main loop; carrying on")
                    self._wait(5)
        except KeyboardInterrupt:
            pass
        finally:
            self._shutdown()

    def _round(self, last_tick):
        """One round: read and send the status, then wait for the next one."""
        now = time.time()
        # A gap in time means the PC has been asleep.
        woke_up = now - last_tick > self.interval + 20
        if woke_up:
            log.info("PC woke up from sleep")
            self.woke_at = now
            self._drop_stale_connection(now - last_tick)
        # After a sleep command, send nothing until the PC has actually slept
        # (or, if sleep didn't happen, carry on after 2 minutes).
        if self.suspended_at and (woke_up or now - self.suspended_at > 120):
            self.suspended_at = None
        if self.client.is_connected() and self.discovery_pending:
            self._try_discovery(self.client)
        if self.client.is_connected() and not self.suspended_at:
            try:
                self.last_state = self.collect_state()
                # Report "online" every round: this also restores the status when
                # the connection survived sleep (no new on_connect).
                self.client.publish(self.avail_topic, "online", qos=1, retain=True)
                self.client.publish(self.state_topic,
                                    json.dumps(self.last_state, default=str), qos=0)
                self.publish_update_state()
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException:  # noqa: BLE001
                log.exception("Reading or sending the status failed")
        self.write_status()
        self._wait(self.interval)
        return now

    def _drop_stale_connection(self, slept):
        """After a long sleep the broker has already dropped us (keepalive), but paho only
        notices after a while, so Home Assistant shows the PC as unavailable for up to a
        minute. Closing the old socket makes paho reconnect within seconds."""
        keepalive = self.cfg.getint("mqtt", "keepalive")
        if slept < keepalive * 1.5 or not self.client.is_connected():
            return  # short sleep: the connection may well still be alive
        sock = self.client.socket()
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)  # the network thread sees this as a lost connection
        except OSError:
            return
        # Give paho a few seconds to reconnect, so this round's status goes out right away.
        self.stop_event.wait(1)
        for _ in range(8):
            if self.stop_event.is_set() or self.client.is_connected():
                break
            self.stop_event.wait(1)

    def _shutdown(self):
        try:
            if self.client.is_connected():
                if self.retire_device:
                    self._retire()
                elif not self.reload_requested:
                    self._go_offline()
        except Exception:  # noqa: BLE001
            log.exception("Error while disconnecting")
        finally:
            self.connected = False
            self.client.loop_stop()
            self.client.disconnect()
            if not self.reload_requested:
                self.write_status()


# --------------------------------------------------------------------------- #
# Password in Windows Credential Manager (via keyring)
# --------------------------------------------------------------------------- #
def get_password(cfg):
    """Password from Windows Credential Manager; config.ini only as a fallback."""
    plain = cfg.get("mqtt", "password")
    if plain or not IS_WINDOWS:
        return plain
    user = cfg.get("mqtt", "username")
    try:
        import keyring
        password = keyring.get_password(KEYRING_SERVICE, user)
        if password:
            return password
        # Installed before the rename? Take the password over from the old entry.
        password = keyring.get_password(LEGACY_KEYRING_SERVICE, user)
        if password:
            keyring.set_password(KEYRING_SERVICE, user, password)
            log.info("Password taken over from the old Credential Manager entry")
            return password
        return ""
    except Exception as exc:  # noqa: BLE001
        log.error("Could not read the password from Credential Manager: %s", exc)
        return ""


def migrate_password(cfg, config_path: Path):
    """Is the password still readable in config.ini? Move it to Credential Manager."""
    plain = cfg.get("mqtt", "password")
    if not IS_WINDOWS:
        # Linux: the password stays in config.ini, readable only by you (chmod 600).
        return
    if not plain or not config_path.exists():
        return
    user = cfg.get("mqtt", "username")
    try:
        import keyring
        keyring.set_password(KEYRING_SERVICE, user, plain)
        if keyring.get_password(KEYRING_SERVICE, user) != plain:
            raise RuntimeError("check after saving failed")
    except Exception as exc:  # noqa: BLE001
        log.warning("Password not moved to Credential Manager (%s); it stays in config.ini", exc)
        return
    text = config_path.read_text(encoding="utf-8-sig")
    text = re.sub(r"(?m)^password\s*=.*$", "password =", text)
    config_path.write_text(text, encoding="utf-8")
    cfg.set("mqtt", "password", "")
    log.info("Password moved to Windows Credential Manager and removed from config.ini")


_INSTANCE_LOCK = None


def acquire_instance_lock(wait=15):
    """Only one agent per user: a second copy would keep kicking the first off the broker.

    Waits a little, so a restart (old copy still closing) doesn't fail.
    """
    global _INSTANCE_LOCK
    deadline = time.time() + wait
    if IS_WINDOWS:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        while True:
            handle = kernel32.CreateMutexW(None, False, f"Local\\{APP_SLUG}")
            if handle and ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
                _INSTANCE_LOCK = handle  # released by Windows when the process ends
                return True
            if handle:
                kernel32.CloseHandle(handle)
            if time.time() > deadline:
                return False
            time.sleep(1)
    import fcntl
    lock_file = open(BASE_DIR / ".agent.lock", "w")  # noqa: SIM115 - kept open on purpose
    while True:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _INSTANCE_LOCK = lock_file
            return True
        except OSError:
            if time.time() > deadline:
                lock_file.close()
                return False
            time.sleep(1)


def _log_uncaught(exc_type, exc, tb):
    if not issubclass(exc_type, KeyboardInterrupt):
        log.critical("Uncaught error", exc_info=(exc_type, exc, tb))


def _log_thread_error(args):
    if args.exc_type is not SystemExit:
        log.critical("Uncaught error in thread %s", getattr(args.thread, "name", "?"),
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def setup_logging():
    handlers = [logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    if sys.stdout:  # pythonw has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def main():
    parser = argparse.ArgumentParser(description="Publishes PC status to Home Assistant over MQTT")
    parser.add_argument("--config", default=str(BASE_DIR / "config.ini"))
    parser.add_argument("--dry-run", action="store_true",
                        help="print one reading and the discovery message without connecting")
    parser.add_argument("--action", metavar="URI", help=argparse.SUPPRESS)  # notification button
    args = parser.parse_args()
    config_path = Path(args.config)
    if args.action:
        handle_action_uri(args.action)
        return

    setup_logging()
    # pythonw has no console: send every uncaught error to the log file instead.
    sys.excepthook = _log_uncaught
    threading.excepthook = _log_thread_error

    if args.dry_run:
        agent = Agent(load_config(config_path), config_path)
        time.sleep(1)
        print("Discovery topic:", agent.discovery_topic)
        print(json.dumps(agent.discovery_payload(), indent=2, ensure_ascii=False))
        print("\nState topic:", agent.state_topic)
        print(json.dumps(agent.collect_state(), indent=2, ensure_ascii=False))
        return

    if not acquire_instance_lock():
        log.error("Another copy of the agent is already running; this copy stops. "
                  "(Started by hand while the scheduled task or service also runs it?)")
        sys.exit(0)
    log.info("%s %s starting (%s, Python %s, pid %s)", APP_NAME, VERSION,
             "Windows" if IS_WINDOWS else "Linux", sys.version.split()[0], os.getpid())
    # Each round builds a fresh Agent from config.ini; a changed file starts a new round.
    while True:
        problem = None
        try:
            cfg = load_config(config_path)
            migrate_password(cfg, config_path)
            if not cfg.get("mqtt", "host"):
                problem = "No MQTT host set"
            else:
                agent = Agent(cfg, config_path)
        except (configparser.Error, ValueError) as exc:
            problem = f"config.ini has an error: {exc}"
        if problem:
            # Don't exit: wait until the settings are fixed (e.g. in the tray app).
            log.error("%s; waiting for config.ini to change", problem)
            write_json_atomic(STATUS_FILE, {"version": VERSION, "pid": os.getpid(),
                                            "updated": time.time(), "interval": 3600,
                                            "connected": False, "last_error": problem})
            sig = file_signature(config_path)
            while file_signature(config_path) == sig:
                time.sleep(2)
            continue
        try:
            agent.run()
        except Exception:  # noqa: BLE001 - never stop silently under pythonw
            log.exception("The agent stopped because of an error; starting again in 10 s")
            time.sleep(10)
            continue
        if agent.update_restart:
            restart_agent()
            log.info("Agent stops for the update and starts again")
            sys.exit(3)  # Linux: systemd (Restart=on-failure) starts the new version
        if not agent.reload_requested:
            log.info("Agent stopped (%s)", agent.stop_reason or "end of run")
            break


if __name__ == "__main__":
    main()
