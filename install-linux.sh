#!/usr/bin/env bash
# Desktop MQTT Agent for Home Assistant - installer for Linux (tested with Fedora Atomic / Bazzite, KDE Plasma).
#
# Installs the agent in ~/.local/share/desktop-mqtt-agent, asks for the MQTT
# settings and runs it as a systemd user service that starts at every login.
# Optionally adds the tray icon with the settings window. No sudo needed.
#
#   bash install-linux.sh             install or update
#   bash install-linux.sh --uninstall remove the service and the installed files
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/desktop-mqtt-agent"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="desktop-mqtt-agent.service"
MENU_FILE="$HOME/.local/share/applications/desktop-mqtt-agent.desktop"
AUTOSTART_FILE="$HOME/.config/autostart/desktop-mqtt-agent-tray.desktop"

stop_tray() { pkill -f "desktop_mqtt_agent_tray.py" 2>/dev/null || true; }

if [[ "${1:-}" == "--uninstall" ]]; then
    systemctl --user disable --now "$UNIT" 2>/dev/null || true
    stop_tray
    rm -f "$UNIT_DIR/$UNIT" "$MENU_FILE" "$AUTOSTART_FILE"
    systemctl --user daemon-reload
    rm -rf "$APP_DIR"
    echo "Removed. The device stays in Home Assistant until you delete it there."
    exit 0
fi

command -v python3 >/dev/null || { echo "python3 not found"; exit 1; }

echo "== Desktop MQTT Agent for Home Assistant: Linux installation =="
echo "Note: Linux support is work in progress. The basics are tested on Bazzite; the"
echo "features added since version 1.4 (tray app, notifications, media/audio, ...) are"
echo "not tested on Linux yet. Problems? Open an issue with the output of:"
echo "  python3 ~/.local/share/desktop-mqtt-agent/desktop_mqtt_agent.py --dry-run"
echo
mkdir -p "$APP_DIR" "$UNIT_DIR"
cp "$SRC_DIR/desktop_mqtt_agent.py" "$APP_DIR/"
for f in desktop_mqtt_agent_tray.py icon.png; do
    [[ -f "$SRC_DIR/$f" ]] && cp "$SRC_DIR/$f" "$APP_DIR/"
done

# Python packages in their own virtual environment (keyring is Windows-only here).
if [[ ! -x "$APP_DIR/venv/bin/python" ]]; then
    python3 -m venv "$APP_DIR/venv"
fi
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/venv/bin/pip" install --quiet "paho-mqtt>=2.0,<3" "psutil>=5.9,<8"

CONFIG="$APP_DIR/config.ini"
if [[ -f "$CONFIG" ]]; then
    echo "Keeping the existing config.ini ($CONFIG)."
else
    default_id="$(hostname | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9_]/_/g')"
    read -rp "MQTT broker (IP or host name): " host
    read -rp "MQTT port [1883]: " port; port="${port:-1883}"
    read -rp "MQTT user name: " user
    read -rsp "MQTT password: " password; echo
    read -rp "Device name in Home Assistant [$(hostname)]: " name; name="${name:-$(hostname)}"
    echo "Replacing an existing PC in Home Assistant? Enter its device ID (the part"
    echo "before _cpu in the unique ID of its CPU sensor) to keep all entity IDs."
    read -rp "Device ID [$default_id]: " dev_id; dev_id="${dev_id:-$default_id}"
    read -rp "Language, en or nl [en]: " lang; lang="${lang:-en}"

    umask 077
    cat > "$CONFIG" <<EOF
[mqtt]
host = $host
port = $port
username = $user
; Only readable by you (chmod 600).
password = $password

[device]
name = $name
id = $dev_id
language = $lang

[agent]
interval = 15
in_use_idle_minutes = 5
allow_power_commands = true
; Seconds to wait on shut down/restart
shutdown_delay = 5
media_controls = true
notifications = true
audio_control = true
media_info = true
power_mode = true
clipboard = true
EOF
    chmod 600 "$CONFIG"
fi

cat > "$UNIT_DIR/$UNIT" <<EOF
[Unit]
Description=Desktop MQTT Agent for Home Assistant (PC status)
After=network-online.target

[Service]
ExecStart=$APP_DIR/venv/bin/python $APP_DIR/desktop_mqtt_agent.py --config $CONFIG
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable "$UNIT" >/dev/null
systemctl --user restart "$UNIT"
sleep 3
if systemctl --user is-active --quiet "$UNIT"; then
    echo "Agent is running. Log: $APP_DIR/desktop_mqtt_agent.log"
else
    echo "Agent did not start. Check: journalctl --user -u $UNIT -n 50"
fi

# Tray icon with the settings window (PySide6, about 85 MB).
if [[ -f "$APP_DIR/desktop_mqtt_agent_tray.py" ]]; then
    read -rp "Install the tray icon with the settings window? (about 85 MB download) [Y/n] " tray
    if [[ "${tray:-Y}" =~ ^[Yy]$ ]]; then
        if "$APP_DIR/venv/bin/pip" install --quiet "PySide6-Essentials>=6.5,<7"; then
            mkdir -p "$(dirname "$MENU_FILE")" "$(dirname "$AUTOSTART_FILE")"
            tray_cmd="$APP_DIR/venv/bin/python $APP_DIR/desktop_mqtt_agent_tray.py"
            cat > "$MENU_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Desktop MQTT Agent for Home Assistant
Comment=Settings and status of the Home Assistant PC agent
Exec=$tray_cmd --settings
Icon=$APP_DIR/icon.png
Categories=Settings;Utility;
Terminal=false
EOF
            sed -e "s|--settings||" -e "s|^Categories=.*|X-GNOME-Autostart-enabled=true|" \
                "$MENU_FILE" > "$AUTOSTART_FILE"
            stop_tray
            setsid -f $tray_cmd >/dev/null 2>&1 || true
            echo "Tray icon started; 'Desktop MQTT Agent for Home Assistant' is in the application menu."
        else
            echo "Installing PySide6 failed; the agent works without the tray icon."
        fi
    fi
fi

# Wake-on-LAN: NetworkManager otherwise leaves the network card's setting to chance.
if command -v nmcli >/dev/null; then
    conn="$(nmcli -t -f NAME,TYPE connection show --active | awk -F: '$2=="802-3-ethernet"{print $1; exit}')"
    if [[ -n "$conn" ]]; then
        current="$(nmcli -g 802-3-ethernet.wake-on-lan connection show "$conn")"
        if [[ "$current" != *magic* ]]; then
            read -rp "Turn on Wake-on-LAN for wired connection '$conn'? [Y/n] " wol
            if [[ "${wol:-Y}" =~ ^[Yy]$ ]]; then
                nmcli connection modify "$conn" 802-3-ethernet.wake-on-lan magic \
                    && echo "Wake-on-LAN turned on (takes effect after the next reconnect or reboot)."
            fi
        fi
    fi
fi
