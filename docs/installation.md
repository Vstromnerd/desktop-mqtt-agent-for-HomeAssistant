# Installation

[Back to the README](../README.md)

## Requirements

- Windows 10 or 11, or Linux with systemd (see [Linux](linux.md)).
- [Python 3](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH** during installation.
- An MQTT broker that Home Assistant uses, for example the **Mosquitto broker** app, with the [MQTT integration](https://www.home-assistant.io/integrations/mqtt/) set up.

## MQTT user

With the Mosquitto broker app, any Home Assistant user can log in to the broker. Go to **Settings → People → Users → Add user**, for example `pc-agent`, with *Can only log in from the local network* on and no administrator rights.

## Windows

1. Put the files in a fixed place, for example `C:\Tools\desktop-mqtt-agent`. The agent runs from that folder.
2. Run `INSTALL.bat`. It:
   - installs the Python packages from `requirements.txt`, and the optional packages for volume, audio output and media information (`requirements-windows.txt`);
   - offers to install the tray app (PySide6, about 85 MB);
   - asks for the broker address, a name for the PC, the language and the MQTT login;
   - stores the password in Windows Credential Manager, not in a file;
   - checks that the broker is reachable;
   - adds a scheduled task that starts the agent at every logon, and starts it right away;
   - with the tray app: adds a second task for the tray icon and a *Desktop MQTT Agent for Home Assistant* shortcut in the Start menu.

The PC then appears under **Settings → Devices & services → MQTT**.

### Upgrading

From version 1.8 on, Home Assistant shows an *Agent* update for each PC when a new version is on GitHub: press *Install*. The agent then updates itself and restarts within a minute. From version 1.9 on, the tray menu offers the same: *Install update…*. Nothing is installed without someone choosing to.

By hand: extract the new version over the existing folder and run `INSTALL.bat` again. The existing `config.ini`, the stored password and all entity IDs are kept.

Upgrading from *HA PC Agent*: run `INSTALL.bat` as well. It removes the old scheduled task, and the agent takes over the stored password. Add `language = nl` under `[device]` to keep Dutch entity names.

### Removing

In PowerShell:

```powershell
Unregister-ScheduledTask -TaskName "Desktop MQTT Agent" -Confirm:$false
Unregister-ScheduledTask -TaskName "Desktop MQTT Agent Tray" -Confirm:$false
```

Then delete the folder and the Start menu shortcut. The device stays in Home Assistant until you delete it there.

## Linux

```bash
git clone https://github.com/Vstromnerd/desktop-mqtt-agent-for-HomeAssistant
cd desktop-mqtt-agent-for-HomeAssistant
bash install-linux.sh
```

No sudo is needed. The installer:

- installs the agent in `~/.local/share/desktop-mqtt-agent` with its own Python environment;
- asks for the MQTT settings;
- runs the agent as a systemd user service that starts at every login;
- offers to install the tray app, with an autostart entry and an application menu entry;
- offers to turn on Wake-on-LAN for the wired connection.

Run `bash install-linux.sh` again to upgrade, and `bash install-linux.sh --uninstall` to remove it. See [Linux](linux.md) for differences from Windows.

## Running by hand

```powershell
python desktop_mqtt_agent.py --dry-run
```

Prints the discovery message and one reading without connecting. Useful to check what the agent sees, and to report problems.

```powershell
python desktop_mqtt_agent.py
```

Runs the agent in the foreground (stop with Ctrl+C). Only one agent can run at a time: stop the scheduled task or service first, otherwise the second copy exits.
