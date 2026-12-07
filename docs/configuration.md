# Configuration

[Back to the README](../README.md)

All settings are in `config.ini` in the agent's folder (on Linux `~/.local/share/desktop-mqtt-agent`). The installer creates it, and the [tray app](tray-app.md) edits it. `config.example.ini` lists every setting with a short explanation.

The agent watches the file and applies changes within a few seconds, without a restart. Entities that you turn off are removed from Home Assistant.

## [mqtt]

| Setting | Default | Description |
| --- | --- | --- |
| `host` | | IP address or host name of the broker |
| `port` | `1883` | Broker port |
| `username` | | MQTT user name |
| `password` | | Leave empty on Windows: the password is kept in Windows Credential Manager. A password typed here is moved there on the next start. On Linux the password stays here, in a file only you can read. |
| `discovery_prefix` | `homeassistant` | MQTT discovery prefix of Home Assistant |
| `keepalive` | `30` | MQTT keepalive in seconds |

## [device]

| Setting | Default | Description |
| --- | --- | --- |
| `name` | computer name | Device name in Home Assistant |
| `id` | computer name | Device ID, used in entity IDs and MQTT topics. Changing it creates a new device and removes the old one. To keep the entity IDs when you move a PC to another operating system, use the old ID: the part before `_cpu` in the unique ID of the CPU sensor. |
| `language` | `en` | Language of the entity names: `en` or `nl` |

## [agent]

| Setting | Default | Description |
| --- | --- | --- |
| `interval` | `15` | Seconds between status updates |
| `in_use_idle_minutes` | `5` | Minutes without input before *In use* turns off |
| `allow_power_commands` | `true` | Sleep, shut down, restart, log off, cancel shut down and sleep timer |
| `shutdown_delay` | `5` | Seconds to wait before shut down or restart |
| `media_controls` | `true` | Play/pause, next, previous, volume up/down and mute buttons |
| `notifications` | `true` | Notify entity |
| `camera_mic` | `true` | *Camera in use* and *Microphone in use* |
| `network_speed` | `true` | Download and upload speed |
| `audio_control` | `true` | Volume slider, mute switch and audio output choice |
| `media_info` | `true` | *Now playing* and *Media status* |
| `power_mode` | `true` | Power mode choice |
| `clipboard` | `true` | Clipboard text entity |
| `extra_disks` | `true` | Usage of drives other than the system drive |
| `restart_pending` | `true` | *Restart pending* after updates |
| `windows_updates` | `true` | *Windows updates*: number of updates waiting, checked every 4 hours (Windows only) |
| `updates` | `true` | *Agent* update entity: shows a new version on GitHub and installs it from Home Assistant. The tray menu can always install a new version, also with `updates = false` |

Lock, Screen off, Privacy mode and the Action event are always available.

## [lhm] (Windows)

Windows does not report temperatures itself. With [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) running and **Options → Remote Web Server → Run** turned on, the agent reads them from its web server.

| Setting | Default |
| --- | --- |
| `enabled` | `false` |
| `url` | `http://localhost:8085/data.json` |
| `cpu_temp` | `Temperatures/Core (Tctl/Tdie)` |
| `gpu_temp` | `Temperatures/GPU Core` |
| `gpu_load` | `Load/GPU Core` |
| `gpu_mem` | `Load/GPU Memory` |
| `gpu_power` | `Powers/GPU Package` |

The paths are suffixes of the sensor paths shown in LibreHardwareMonitor. The defaults match an AMD Ryzen CPU; change them if your hardware uses other names. On Linux, these values come from the kernel and need no setup.

## [commands]

Each line becomes a button in Home Assistant that runs the command on the PC:

```ini
[commands]
Open Steam = start steam://open/main
Backup = C:\Tools\backup.bat
```

Home Assistant only sends the button's name. The command is read from `config.ini` on the PC, so nothing else can be run over MQTT. Commands run as the logged-on user, in the home folder, without a console window.

## [tray_actions]

Each line becomes an item in the tray menu under *Home Assistant*. Clicking it fires the device's Action event with the given action ID. See [Notifications and actions](notifications.md#the-action-event).

```ini
[tray_actions]
Office light = office_light
```

## [tray]

| Setting | Default | Description |
| --- | --- | --- |
| `always_visible` | `true` | Windows 11: show the tray icon in the taskbar instead of the overflow area (applied once) |
| `check_updates` | `true` | Notify once per version when a new release is available on GitHub |

## Security

- Anyone who can publish to the broker can use the controls of the PC: power buttons, own commands, notifications, clipboard, and installing an update (always from this project's GitHub repository, never from a link in a message). Use a broker with authentication, and turn off what you don't need (for example `allow_power_commands = false`).
- Own commands only run what is in `config.ini`; MQTT can only choose one of them by name.
- The agent sends only the process name of the active app, never window titles. [Privacy mode](notifications.md#privacy-mode) stops sending the active app, media information and camera/microphone status.
- Windows: the MQTT password is kept in Windows Credential Manager. Linux: it stays in `config.ini`, readable only by you.
