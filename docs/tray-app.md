# Tray app

[Back to the README](../README.md)

The tray app is optional; the agent runs without it. It shows the agent's status in the system tray and opens a window to change the settings. The installer offers to install it.

## Tray icon

The screen of the monitor icon shows the status:

| Colour | Status |
| --- | --- |
| Green | Connected |
| Orange | Connecting |
| Red | Not connected |
| Grey | The agent is not running |

Click the icon to open the window. Right-click for the menu:

<img src="images/tray-menu.png" alt="Tray menu" width="300">

- **Home Assistant:** items from `[tray_actions]`. Each fires the device's [Action event](notifications.md#the-action-event).
- **Privacy mode:** on for an hour, on until turned off, or off. See [Privacy mode](notifications.md#privacy-mode).
- **Restart agent:** restarts the agent through its scheduled task or service.
- **Close tray icon:** closes only the tray app; the agent keeps running.

The tray app shows a notification when the connection has been gone for 3 minutes, and once per version when a new release is available on GitHub.

On Windows 11 the icon is placed in the taskbar instead of under the **^** arrow, once. If you move it back under the arrow, it stays there.

## Settings window

**Status:** connection, device, the latest readings and the last lines of the log.

<img src="images/settings-status.png" alt="Status tab" width="520">

**Connection:** broker, port, user name and password. *Test connection* checks that the broker accepts the login. Leave the password empty to keep the stored one.

<img src="images/settings-connection.png" alt="Connection tab" width="520">

**Device:** name in Home Assistant, device ID and language of the entity names.

**Features:** how often the status is sent, which information and controls Home Assistant gets, tray options and, on Windows, LibreHardwareMonitor.

<img src="images/settings-features.png" alt="Features tab" width="520">

**Commands:** buttons in Home Assistant that run a command on the PC, and items for the tray menu.

<img src="images/settings-commands.png" alt="Commands tab" width="520">

*Save* writes `config.ini` and keeps its comments. The agent applies the change within a few seconds.

## Good to know

- Only one copy of the tray app runs. Starting it again, for example from the Start menu, opens the window of the running copy.
- When you copy a new version of the files over the old ones, the tray app restarts itself.
