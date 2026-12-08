# Changelog

> **Linux:** the features added since 1.4 are written for Linux but not yet tested on a real Linux desktop. Windows is tested.

## 1.9.1

- Fixed: after installing an update (from Home Assistant or the tray) the agent did not start again on Windows. A console window opened with "Cannot find \\\\" instead, because `cmd.exe` misread the quoting. The restart now runs without `cmd.exe` and without a window.
- As a safety net, the tray app starts the agent when it finds it stopped right after an update. This also brings the agent back when updating from 1.8.0 or 1.9.0, which still use the old restart.

## 1.9.0

- **Windows updates:** a *Windows updates* sensor shows how many updates Windows Update has found but not installed yet, with their titles as the `updates` attribute. Checked every 4 hours in the background. Windows only; turn it off with `windows_updates = false`.
- **Install updates from the tray:** when a new version of the agent is available, the tray menu offers *Install update…*. Nothing installs by itself: you choose when, in the tray menu or with the *Agent* update in Home Assistant. The tray works even with `updates = false`, because someone at the PC asked for it.
- **Faster back online after sleep:** after a sleep longer than the keepalive, the agent closes the old connection right away instead of waiting for it to time out, so Home Assistant shows the PC as available again within seconds. That expected disconnect is logged as information, not as a warning.

## 1.8.0

- **Updates from Home Assistant:** an *Agent* update entity shows the installed version and the newest one on GitHub, checked every 6 hours. *Install* downloads the new version over the agent's folder (keeping `config.ini` and the stored password), updates the Python packages and restarts the agent. Turn it off with `updates = false`.
- **Notification tags:** `tag` replaces an earlier notification with the same tag, and the message `clear_notification` with that tag removes it, as in the mobile app.
- The tray app's "new version" check now looks at the main branch too (there were no GitHub releases, so it never found one).

## 1.7.0

- Notifications can open a link: `url` (or `clickAction`) opens when the notification is clicked, and a button with `uri` opens its link, in the same layout as the mobile app. Only http and https links are opened.
- Docs: sending JSON with buttons and links through the notify entity.

## 1.6.3

- Renamed to **Desktop MQTT Agent for Home Assistant** (title, tray app, window, notifications, Start menu and application menu entries, manufacturer in Home Assistant). Task names, folders, MQTT topics and entity IDs stay the same.
- Documentation moved to `docs/`; the README is a short overview.

## 1.6.2

- Fixed: with an extra drive (e.g. D:) the entities could not be announced (KeyError 'disk_d').

## 1.6.1

- Errors no longer stop the agent silently (pythonw has no console): the main loop, MQTT callbacks and threads log the full error to the log file and carry on.
- A reading that is cancelled (e.g. the media session) is caught like any other error.
- If announcing the entities fails, the agent still listens for commands and retries every round.

## 1.6.0

**New entities**
- Volume slider, Muted switch and Audio output choice (Windows: pycaw; Linux: wpctl/pactl).
- Now playing and Media status (Windows media sessions through winrt; Linux MPRIS).
- Power mode: best power efficiency / balanced / best performance (Windows power slider; Linux powerprofilesctl).
- Log off and Cancel shut down buttons, Sleep timer (15 min to 2 hours).
- Clipboard text entity, Privacy mode switch, Action event entity.
- Restart pending, usage of other drives, GPU memory and GPU power.

**Notifications**
- Buttons (fire the Action event), images and high priority, in the same layout as the mobile app.

**Tray app**
- Home Assistant submenu with your own items (fire the Action event), Privacy mode submenu.
- Notification when the connection has been gone for 3 minutes, and when a new version is on GitHub.
- Features tab regrouped (scrolls), Commands tab with tray menu items.

## 1.5.0

**New**
- *Camera in use* and *Microphone in use* binary sensors (Windows privacy registry; Linux `/dev/video*` and PipeWire recording streams).
- *Do not disturb* binary sensor: full-screen game or video, presentation mode, quiet hours (Windows) or the desktop's Do not disturb (Linux).
- *Network download* and *Network upload* sensors (kB/s).
- Windows 11: the tray icon is shown in the taskbar instead of under the ^ arrow (once; setting in the Features tab).

**Improved**
- Only one agent runs per user: a second copy stops right away instead of kicking the first one off the broker.
- A connection that keeps dropping right after connecting is reported as a likely duplicate client ID, also in the tray app.

## 1.4.1

- Tray app restarts itself when its files are updated; window title shows the version.
- Tray window and taskbar use the agent logo instead of the Python icon; icon.ico has all sizes.
- Windows notifications show "Desktop MQTT Agent" with its own icon instead of "Windows PowerShell".

## 1.4.0

**New**
- Tray app (`desktop_mqtt_agent_tray.py`, optional, PySide6): status icon in the system tray and a settings window with Status, Connection, Device, Features and Commands tabs, a login test and a log view. Windows and Linux (KDE Plasma on Wayland).
- Settings apply without a restart: the agent watches `config.ini`.
- Entities you switch off are removed from Home Assistant; changing the device ID removes the old device.
- Notify entity: notifications from Home Assistant show up on the PC.
- Screen off button; media and volume buttons (`media_controls`).
- Own commands as buttons (`[commands]` in `config.ini`).
- IP address sensor, and a battery sensor on PCs with a battery.
- `status.json` with the agent's current status (used by the tray app).

**Improved**
- Log file is rotated (about 1 MB, two older copies) and starts with a line showing version and platform.
- A disconnect is logged once (paho sometimes reports a keepalive timeout twice).
- *Lock* does nothing when the PC is already locked.
- No MQTT host, or an error in `config.ini`: the agent waits for the file to be fixed instead of stopping.
- Windows installer also finds Python through the `py` launcher and skips the Microsoft Store placeholder.
