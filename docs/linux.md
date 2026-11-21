# Linux

[Back to the README](../README.md)

## Status

Linux support is **work in progress**.

- **Tested** on Bazzite (Fedora Atomic) with KDE Plasma 6 on Wayland: the functionality of version 1.3 — system readings, temperatures, *Locked*, *In use*, *Idle*, and the lock and power buttons.
- **Not yet tested on a Linux desktop:** everything added in 1.4 and later, including the tray app, notifications, media and audio controls, power mode, camera and microphone, clipboard and the updated installer.

Please report problems as an [issue](https://github.com/Vstromnerd/desktop-mqtt-agent-for-HomeAssistant/issues), with the output of:

```bash
python3 ~/.local/share/desktop-mqtt-agent/desktop_mqtt_agent.py --dry-run
```

and the log file `~/.local/share/desktop-mqtt-agent/desktop_mqtt_agent.log`.

## Differences from Windows

| Feature | On Linux |
| --- | --- |
| Temperatures, GPU usage, GPU memory and power | Read from the kernel (`k10temp`, `zenpower`, `coretemp`, `amdgpu`); no extra tool needed |
| Active app | Not available: Wayland does not let one app see another app's windows |
| Disk usage | `/var/home`, because `/` is a read-only image on Atomic distributions |
| Password | Stays in `config.ini`, readable only by you. A locked KDE Wallet at login would otherwise stop the agent from connecting. |
| Locked | systemd-logind |
| Idle | Wayland `ext-idle-notify` protocol (KDE Plasma and most compositors), with `org.freedesktop.ScreenSaver` and logind as fallbacks |
| Lock, sleep, shut down, restart, log off | `loginctl` and `systemctl`, allowed for the logged-on user without sudo |
| Screen off | `kscreen-doctor` (KDE Plasma) |
| Media buttons, Now playing | MPRIS (Spotify, browsers and most players) |
| Volume, mute | `wpctl` (PipeWire), with `pactl` as fallback |
| Audio output, Microphone in use | `pactl` |
| Camera in use | A process of yours has `/dev/video*` open |
| Do not disturb | The desktop's Do not disturb setting |
| Power mode | `powerprofilesctl` (power-profiles-daemon or tuned-ppd) |
| Restart pending | `/run/reboot-required`, or a staged deployment in `rpm-ostree` |
| Clipboard | `wl-copy`, `xclip` or KDE's Klipper |

## Moving a PC from Windows to Linux

To keep the entity IDs, automations and dashboards, enter the old device ID when the installer asks for it. It is the part before `_cpu` in the unique ID of the CPU sensor (**Settings → Entities →** the sensor **→ cog → Unique ID**).

## Useful commands

```bash
systemctl --user status desktop-mqtt-agent
journalctl --user -u desktop-mqtt-agent -f
bash install-linux.sh --uninstall
```
