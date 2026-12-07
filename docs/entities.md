# Entities and MQTT topics

[Back to the README](../README.md)

All entities belong to one device. When the PC is off, asleep or nobody is logged on, they become **unavailable**: right away after the sleep or shut down button, otherwise within about 45 seconds.

The setting in brackets turns an entity on or off; see [Configuration](configuration.md).

## Sensors

| Entity | Description |
| --- | --- |
| CPU usage, Memory usage | Percentage |
| Disk usage | System drive: C: on Windows, `/var/home` on Linux |
| Disk usage of other drives | D:, E:, ... on Windows; drives under `/run/media`, `/mnt` and `/media` on Linux (`extra_disks`) |
| Idle | Seconds since the last mouse or keyboard input |
| Last boot | Time of the last start-up |
| Active app | Process name of the foreground window, for example `chrome.exe`. Never the window title. Windows only. |
| IP address | Address of the network card that reaches the broker |
| Battery | Percentage, only on devices with a battery |
| Network download, Network upload | kB/s since the previous reading (`network_speed`) |
| Now playing | Artist and title, with title, artist and app as attributes (`media_info`) |
| Media status | `playing`, `paused`, `stopped` or `idle` (`media_info`) |
| Windows updates | Number of updates Windows Update has found but not installed yet, checked every 4 hours; their titles are in the `updates` attribute. Windows only (`windows_updates`) |
| CPU temperature, GPU temperature, GPU usage, GPU memory usage, GPU power | Built in on Linux; on Windows through LibreHardwareMonitor |

## Binary sensors

| Entity | On when |
| --- | --- |
| Locked | The lock screen is shown |
| In use | The PC was used in the last 5 minutes and is not locked |
| Camera in use, Microphone in use | An app uses the webcam or records sound (`camera_mic`) |
| Do not disturb | Notifications would be held back: a full-screen game or video, presentation mode, quiet hours (Windows), or the desktop's Do not disturb (Linux) |
| Restart pending | Windows Update or a staged Fedora Atomic / Bazzite update waits for a restart (`restart_pending`) |

## Controls

| Entity | Type | Setting |
| --- | --- | --- |
| Lock, Screen off | Button | always |
| Sleep, Shut down, Restart, Log off, Cancel shut down | Button | `allow_power_commands` |
| Sleep timer (off, 15 minutes to 2 hours) | Select | `allow_power_commands` |
| Play/pause, Next track, Previous track, Volume up, Volume down, Mute | Button | `media_controls` |
| Volume | Number (slider) | `audio_control` |
| Muted | Switch | `audio_control` |
| Audio output | Select | `audio_control` |
| Power mode (best power efficiency, balanced, best performance) | Select | `power_mode` |
| Clipboard | Text | `clipboard` |
| Privacy mode | Switch | always |
| Notification | Notify | `notifications` |
| Action | Event | always |
| Agent | Update: installed and newest version, with *Install* | `updates` |
| One button per line in `[commands]` | Button | `[commands]` |

## MQTT topics

`<id>` is the device ID: the computer name in lower case, or `id` from `config.ini`.

| Topic | Contents |
| --- | --- |
| `homeassistant/device/<id>/config` | Discovery (retained) |
| `desktop_mqtt_agent/<id>/state` | JSON with all readings |
| `desktop_mqtt_agent/<id>/availability` | `online` / `offline` (retained, also the last will) |
| `desktop_mqtt_agent/<id>/update` | JSON with `installed_version` and `latest_version` (retained) |
| `desktop_mqtt_agent/<id>/command` | `update`, `lock`, `screen_off`, `sleep`, `shutdown`, `restart`, `logoff`, `cancel`, `play_pause`, `next`, `previous`, `volume_up`, `volume_down`, `mute`, `run:<name>` |
| `desktop_mqtt_agent/<id>/set/<name>` | `volume`, `muted`, `audio_output`, `power_mode`, `sleep_timer`, `clipboard`, `privacy` |
| `desktop_mqtt_agent/<id>/notify` | Text, or JSON with `title`, `message`, `actions`, `image`, `url`, `tag`, `priority` |
| `desktop_mqtt_agent/<id>/event` | Action events: JSON with `event_type`, `action`, `title`, `source` |
