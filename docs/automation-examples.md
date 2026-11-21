# Automation examples

[Back to the README](../README.md)

Replace `my_pc` with the device ID of your PC.

## Ideas

- **Lights that follow the PC.** Turn the office lights off when every PC in the room is locked or off, and on again when someone unlocks. Unlike a motion sensor, *Locked* does not turn off while you sit still.
- **Presence per room.** *In use* and *Locked* show that someone is at the desk, which complements phone or motion based presence.
- **Leaving home.** Lock every PC as part of a leaving-home or alarm automation, and put idle PCs to sleep after a while.
- **Night routine.** Put PCs that have been idle for a while to sleep when the house goes into night mode.
- **Wake and power.** Combine with the Wake-on-LAN integration and an NFC tag: one scan turns the PC on, the same tag shuts it down.
- **Scenes.** Use *Active app* or *Now playing* to switch to a gaming or film scene.
- **"In a call" light.** Turn on a light outside the door while *Camera in use* or *Microphone in use* is on.
- **Notifications where you are.** Send a notification to the PC while it is in use, and to the phone otherwise.
- **Maintenance.** Get notified when a drive is almost full, a restart is pending, or the CPU stays hot.

## Notification to the PC or the phone

```yaml
actions:
  - if:
      - condition: state
        entity_id: binary_sensor.my_pc_in_use
        state: "on"
      - condition: state
        entity_id: binary_sensor.my_pc_do_not_disturb
        state: "off"
    then:
      - action: notify.send_message
        target:
          entity_id: notify.my_pc_notification
        data:
          message: The washing machine is done
    else:
      - action: notify.mobile_app_my_phone
        data:
          message: The washing machine is done
```

## "In a call" light

```yaml
triggers:
  - trigger: state
    entity_id:
      - binary_sensor.my_pc_camera_in_use
      - binary_sensor.my_pc_microphone_in_use
actions:
  - if:
      - condition: or
        conditions:
          - condition: state
            entity_id: binary_sensor.my_pc_camera_in_use
            state: "on"
          - condition: state
            entity_id: binary_sensor.my_pc_microphone_in_use
            state: "on"
    then:
      - action: light.turn_on
        target:
          entity_id: light.office_door
        data:
          color_name: red
    else:
      - action: light.turn_off
        target:
          entity_id: light.office_door
```

## Tray menu item that toggles a light

With `Office light = office_light` under `[tray_actions]`:

```yaml
triggers:
  - trigger: state
    entity_id: event.my_pc_action
    attribute: action
    to: office_light
actions:
  - action: light.toggle
    target:
      entity_id: light.office
```

## Lock the PC when you leave the room

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.office_occupancy
    to: "off"
    for: "00:02:00"
conditions:
  - condition: state
    entity_id: binary_sensor.my_pc_locked
    state: "off"
actions:
  - action: button.press
    target:
      entity_id: button.my_pc_lock
```

Use a delay and a check on *Locked*, so a short gap in presence detection does not lock the PC while you are working.
