# Notifications and actions

[Back to the README](../README.md)

## Simple notification

With `notifications = true`, the device has a notify entity:

```yaml
action: notify.send_message
target:
  entity_id: notify.my_pc_notification
data:
  message: The washing machine is done
```

On Windows it appears as a Windows notification, on Linux through the desktop's notification service.

## Title, buttons, image and priority

Publish JSON to `desktop_mqtt_agent/<id>/notify`. The layout follows the Home Assistant mobile app, so the same `actions` can be used for a phone and a PC.

```yaml
action: mqtt.publish
data:
  topic: desktop_mqtt_agent/my_pc/notify
  payload: >
    {{ {"title": "Washing machine",
        "message": "The laundry is done",
        "actions": [{"action": "laundry_done", "title": "On my way"}],
        "image": "https://example.com/laundry.png",
        "priority": "high"} | to_json }}
```

| Field | Description |
| --- | --- |
| `title` | Title; default `Home Assistant` |
| `message` | Text (required) |
| `actions` | Up to 5 buttons: `{"action": "<id>", "title": "<label>"}`. A press fires the Action event. |
| `image` | URL that the PC can download, or a file path on the PC. Shown large in the notification. |
| `priority` | `high` shows an important notification (Windows 11) or a critical one (Linux) |

Fields may also be placed under `data`, as with the mobile app.

## The Action event

The *Action* event entity fires when a notification button or a tray menu item is pressed. Its attributes are:

| Attribute | Description |
| --- | --- |
| `action` | Action ID |
| `title` | Label of the button or menu item |
| `source` | `notification` or `tray` |

Example trigger:

```yaml
triggers:
  - trigger: state
    entity_id: event.my_pc_action
    attribute: action
    to: laundry_done
```

## Privacy mode

While privacy mode is on, the agent does not send the active app or media information, and *Camera in use* and *Microphone in use* stay off. Everything else keeps working.

Turn it on from the tray menu (for an hour, or until turned off) or with the *Privacy mode* switch in Home Assistant.

## Limitations

- Windows may hold back notifications while a full-screen app runs or Do not disturb is on. The *Do not disturb* binary sensor shows when this is the case, so an automation can send the notification elsewhere.
- Notification buttons on Windows use a `desktopmqttagent:` link registered for the current user. On Linux they require a notification service that supports actions (KDE Plasma does).
