# Troubleshooting

[Back to the README](../README.md)

## Log file

`desktop_mqtt_agent.log` in the agent's folder (on Linux `~/.local/share/desktop-mqtt-agent`), or the Status tab of the [tray app](tray-app.md). The log is kept below about 1 MB, with two previous files. Every start is logged with the version and platform; errors are logged with full details.

`python desktop_mqtt_agent.py --dry-run` prints the discovery message and one reading without connecting.

## Common problems

**The PC does not appear in Home Assistant.**
Check that the MQTT integration is set up, and use *Test connection* in the tray app. A refused login means the user name or password is wrong.

**The connection keeps dropping right after connecting.**
Another client uses the same client ID: a second copy of the agent, or another PC with the same device ID. The log mentions this. Only one agent can run per user; a copy started by hand while the scheduled task runs exits with a message.

**All entities are unavailable.**
The PC is off, asleep or nobody is logged on, or the agent is not running (grey tray icon). Use *Restart agent* in the tray menu.

**The sleep button hibernates the PC.**
With hibernation enabled, Windows hibernates instead of sleeping. Turn it off with `powercfg /hibernate off` in an administrator prompt.

**Screen off does not last.**
The screen turns on again with the next input. A mouse that moves slightly can wake it right away.

**Power mode has no effect on Windows.**
Windows hides the power mode slider when a custom power plan such as *High performance* is active. Select the *Balanced* plan.

**Volume, audio output or Now playing are missing on Windows.**
These need the packages in `requirements-windows.txt`. Run `INSTALL.bat` again, or install them with `python -m pip install -r requirements-windows.txt`.

**Notifications do not appear.**
Check that notifications are allowed for *Desktop MQTT Agent for Home Assistant* in the Windows notification settings, and whether Do not disturb is on.

**Shut down or restart by mistake.**
Press *Cancel shut down* within the delay (`shutdown_delay`, default 5 seconds). On Windows, `shutdown /a` does the same.
