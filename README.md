# Desktop MQTT Agent for Home Assistant

Publishes the status of a Windows or Linux PC to [Home Assistant](https://www.home-assistant.io/) over MQTT, and lets Home Assistant control it. Everything appears automatically as one device through MQTT discovery; no custom integration is needed.

<img src="docs/images/settings-status.png" alt="Settings window, Status tab" width="520">

## Features

- **Presence:** locked, in use, idle time, active app, camera and microphone in use, do not disturb.
- **System:** CPU, memory, disk and GPU usage, temperatures, network speed, restart pending, Windows updates waiting, battery.
- **Controls:** lock, sleep, shut down, restart, log off, sleep timer, screen off, volume, audio output, media keys, power mode, clipboard.
- **Notifications** from Home Assistant on the PC, with buttons, images and links, in the same layout as the mobile app. A tag replaces or removes an earlier notification.
- **Updates when you choose:** an update entity in Home Assistant and the tray menu show when a new version is on GitHub and install it.
- **Own buttons** that run a command on the PC, and tray menu items that trigger automations.
- **Tray app** with a settings window; changes apply without a restart.
- Entity names in English or Dutch.

## Platform support

| Platform | Status |
| --- | --- |
| Windows 10/11 | Supported and tested |
| Linux (systemd; tested distro: Bazzite / KDE Plasma 6) | **Work in progress.** The 1.3 functionality is tested; features added in 1.4 and later are not yet tested on a Linux desktop. |

## Quick start

**Requirements:** Python 3, and an MQTT broker used by Home Assistant (for example the Mosquitto broker app) with the MQTT integration set up.

**Windows**

1. Create a Home Assistant user for the agent, for example `pc-agent`.
2. Put the files in a fixed folder, for example `C:\Tools\desktop-mqtt-agent`.
3. Run `INSTALL.bat` and answer the questions.

**Linux**

```bash
git clone https://github.com/Vstromnerd/desktop-mqtt-agent-for-HomeAssistant
cd desktop-mqtt-agent-for-HomeAssistant
bash install-linux.sh
```

The PC then appears under **Settings → Devices & services → MQTT**.

## Documentation

| Topic | |
| --- | --- |
| [Installation](docs/installation.md) | Install, upgrade (also from Home Assistant), remove, run by hand |
| [Configuration](docs/configuration.md) | All `config.ini` settings |
| [Entities and MQTT topics](docs/entities.md) | What appears in Home Assistant |
| [Tray app](docs/tray-app.md) | Settings window and tray menu |
| [Notifications and actions](docs/notifications.md) | Buttons, images, links, tags, the Action event, privacy mode |
| [Automation examples](docs/automation-examples.md) | Ideas and YAML snippets |
| [Linux](docs/linux.md) | Differences and status on Linux |
| [Troubleshooting](docs/troubleshooting.md) | Log file, common problems |
| [Changelog](CHANGELOG.md) | Changes per version |

## Security

Anyone who can publish to your MQTT broker can use the controls of the PC. Use a broker with authentication, and turn off the controls you don't need. See [Configuration](docs/configuration.md#security).

## Author

Made by [Vstromnerd](https://github.com/Vstromnerd).

## License

[MIT](LICENSE). This is a community project and is not affiliated with or endorsed by Home Assistant or the Open Home Foundation.
