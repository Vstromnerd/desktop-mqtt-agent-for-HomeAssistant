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
        "url": "https://homeassistant.local:8123/lovelace/laundry",
        "priority": "high"} | to_json }}
```

| Field | Description |
| --- | --- |
| `title` | Title; default `Home Assistant` |
| `message` | Text (required) |
| `actions` | Up to 5 buttons: `{"action": "<id>", "title": "<label>"}`. A press fires the Action event. A button with `"uri": "https://..."` opens that link instead, as in the mobile app. |
| `image` | URL that the PC can download, or a file path on the PC. Shown large in the notification. |
| `url` | Link that opens when the notification itself is clicked. `clickAction` (Android app layout) works too. Only `http` and `https` links are opened. |
| `tag` | A later notification with the same tag replaces this one. Send the message `clear_notification` with this tag to remove it. |
| `priority` | `high` shows an important notification (Windows 11) or a critical one (Linux) |

Fields may also be placed under `data`, as with the mobile app.

### Replacing and removing a notification

As in the mobile app, a `tag` ties notifications together. A new notification with the same tag replaces the old one, and the message `clear_notification` removes it:

```yaml
action: mqtt.publish
data:
  topic: desktop_mqtt_agent/my_pc/notify
  payload: '{"message": "clear_notification", "tag": "laundry"}'
```

### Through the notify entity

`notify.send_message` sends its message unchanged, so the same JSON can go in `message`. Home Assistant turns a message that reads as a Python dict into one before it is sent, so add a field with a `null` value (for example `"image": null`): the message then stays text.

```yaml
action: notify.send_message
target:
  entity_id: notify.my_pc_notification
data:
  message: >
    {{ dict(title="Front door", message="Someone is at the door",
            url="https://homeassistant.local:8123/lovelace/cameras", image=none) | to_json }}
```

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
