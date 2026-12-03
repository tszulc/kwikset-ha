# Kwikset Smart Locks for Home Assistant

[![License](https://img.shields.io/github/license/explosivo22/kwikset-ha?style=for-the-badge)](https://opensource.org/licenses/Apache-2.0)
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge)](https://github.com/custom-components/hacs)
[![Validate](https://github.com/explosivo22/kwikset-ha/actions/workflows/validate.yml/badge.svg)](https://github.com/explosivo22/kwikset-ha/actions/workflows/validate.yml)
[![HA integration usage](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fanalytics.home-assistant.io%2Fcustom_integrations.json&query=%24.kwikset.total&style=for-the-badge&logo=home-assistant&label=integration%20usage&color=41BDF5)](https://analytics.home-assistant.io/custom_integrations.json)
[![Quality Scale](https://img.shields.io/badge/Quality%20Scale-Platinum-E5E4E2?style=for-the-badge)](https://developers.home-assistant.io/docs/core/integration-quality-scale)

<a href="https://www.buymeacoffee.com/Explosivo22" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-blue.png" alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;" ></a>

A custom Home Assistant integration for [Kwikset Smart Locks](https://www.kwikset.com/products/electronic/electronic-smart-locks) using the unofficial Kwikset cloud API. Control and monitor your Kwikset smart locks directly from Home Assistant.

---

## 🚨 Breaking Change Notice (v0.4.0)

> **⚠️ IMPORTANT: If you are upgrading from v0.3.x to v0.4.0, manual steps are required!**
>
> The integration folder has been renamed from `kwikset-ha` to `kwikset` to follow Home Assistant's domain naming conventions. **HACS cannot automatically upgrade** due to this change.
>
> **📖 [Read the Migration Guide](MIGRATION.md) before upgrading!**
>
> ### Quick Summary:
> 1. Remove the integration from Settings → Devices & Services
> 2. Uninstall via HACS
> 3. **Delete the old folder**: `custom_components/kwikset-ha`
> 4. Restart Home Assistant
> 5. Re-add the repository in HACS and download v0.4.0
> 6. Restart Home Assistant and re-configure the integration
>
> Your automations and entity IDs will continue to work after migration.

---

## 📋 Table of Contents

- [Breaking Change Notice (v0.4.0)](#-breaking-change-notice-v040)
- [Features](#-features)
- [Supported Devices](#-supported-devices)
- [Data Updates](#-data-updates)
- [Known Limitations](#️-known-limitations)
- [Requirements](#-requirements)
- [Installation](#-installation)
- [Configuration](#-configuration)
- [Entities](#-entities)
- [Use Cases & Automations](#-use-cases--automations)
- [Troubleshooting](#-troubleshooting)
- [Quality Scale Compliance](#-quality-scale-compliance)
- [Contributing](#-contributing)
- [Support](#-support)

---

## ✨ Features

### Lock Control
- **Lock/Unlock**: Control your Kwikset smart locks remotely
- **Live Status**: Receive cloud WebSocket state updates with polling as a fallback
- **Battery Monitoring**: Track battery percentage with low battery alerts

### Device Settings
- **LED Indicator**: Toggle the LED status light on/off
- **Audio Feedback**: Enable/disable keypad sounds
- **Secure Screen**: Control the secure screen display mode
- **Autolock**: Toggle automatic locking and configure its supported delay

### Access and History
- **Access Codes**: Create, edit, enable, disable, and delete individual keypad codes, with WebSocket confirmation for create/edit/delete
- **Code Schedules**: Submit all-day, date-range, weekly, and one-time access schedules; compatibility beyond the validated programming flows still needs testing
- **Code Discovery**: Discover observed slot names and occupancy without retrieving PINs; counts are last-known lower bounds
- **Lock History**: Last-event sensors and lock/unlock/jam events use cloud history, including user and method when supplied
- **Shared Users**: List, invite, update, and remove home members separately from keypad codes
- **Device Metadata**: Physical door position on supported locks, SKU, firmware availability, and an experimental firmware update entity

### Smart Features
- **Multi-Home Support**: Configure multiple Kwikset homes in a single HA instance
- **Dynamic Device Discovery**: New locks are automatically detected every 5 minutes
- **Stale Device Removal**: Devices removed from your account are automatically cleaned up
- **MFA Support**: Full multi-factor authentication support (SMS and authenticator apps)
- **Proactive Token Refresh**: Authentication tokens are refreshed before expiry

### Connection Modes

| Mode | Description | Polling Interval |
|------|-------------|------------------|
| Cloud WebSocket + Polling | Receives device events through the Kwikset cloud and polls for history/status | 30–900 seconds (configurable); 900-second heartbeat on locks without door sensing while WebSocket is connected |

> **Note**: This integration requires the cloud. Direct local/Bluetooth control is not implemented.

---

## 🔐 Supported Devices

Locks must be reachable through the Kwikset/Weiser cloud account and assigned to
a home. Feature support varies by model and firmware; a route appearing in the
APK does not establish compatibility. Direct Bluetooth, HomeKit, Z-Wave, and
Zigbee connections are not implemented by this integration.

### Reported Working Models
- Kwikset Halo Touch (WiFi + Fingerprint)
- Kwikset Halo (WiFi)
- Weiser Halo Select (live access-code create/edit/delete, discovery, and firmware-bundle lookup validated; other models/firmware need separate validation)

---

## 📡 Data Updates

This integration uses **cloud WebSocket events and polling**. Events update supplied
state fields; polling fetches device information and event history and reconciles
missed changes.

### Polling Behavior

| Aspect | Details |
|--------|---------|
| **Default Interval** | 30 seconds |
| **Configurable Range** | 30–900 seconds |
| **Update Method** | Cloud WebSocket events with REST polling |
| **Connected Heartbeat** | 900 seconds for locks without door sensing; supported door sensors retain the configured polling interval |
| **Device Discovery** | Every 5 minutes (automatic) |

### How It Works

1. **State Updates**: WebSocket events update lock state, battery, and settings when supplied. Polling fetches device information and history. Locks without door sensing use a 900-second polling heartbeat while connected; door-sensor locks retain the configured interval (default: 30 seconds). A disconnect restores configured polling; reconnecting also requests a catch-up refresh.

2. **Command Execution**: When you lock/unlock via Home Assistant, the command is sent to the Kwikset cloud, which then relays it to your lock over WiFi. The UI immediately shows "Locking" or "Unlocking" state for instant feedback.

3. **Device Discovery**: Every 5 minutes, the integration checks for new or removed devices and updates automatically.

4. **Token Refresh**: Authentication tokens are automatically refreshed before expiry (5 minutes buffer) to prevent authentication failures.

### Optimistic State Updates

When you issue a lock or unlock command, the integration uses **optimistic state updates** to provide immediate feedback:

1. **Instant Feedback**: The lock shows "Locking" or "Unlocking" state immediately after you click the button
2. **API Confirmation**: The actual command is sent to the Kwikset cloud and executed on the lock
3. **State Verification**: Cloud events and polling reconcile the final state
4. **Timeout Protection**: If the API doesn't respond within 30 seconds, the optimistic state resets

This provides a responsive user experience while maintaining accurate state representation.

### Latency Considerations

- **State Updates**: WebSocket delivery can reduce latency, but missing or delayed fields wait for polling. Door position can be delayed even while connected.
- **Command Latency**: Lock/unlock commands typically execute within 2-5 seconds, depending on your lock's WiFi connection.
- **History Updates**: WebSocket messages do not contain full event history. A detected lock-state change requests a REST history refresh, which can be slow or unavailable.

> **Tip**: The minimum polling interval is 30 seconds. Lower intervals increase API traffic; locks without door sensing use the connected heartbeat while WebSocket is active.

---

## ⚠️ Known Limitations

This section describes known limitations of the integration (not bugs).

### API Limitations

| Limitation | Description |
|------------|-------------|
| **Cloud-Only** | No local control available. All communication goes through Kwikset's cloud servers. |
| **Unofficial API** | This integration uses an undocumented API that Kwikset may change without notice. |
| **Partial Push Updates** | WebSocket events supply some state fields; REST polling is still required for history and reconciliation. |
| **Rate Limiting** | Excessive API calls may be rate-limited by Kwikset. The minimum polling interval is 30 seconds. |

### Feature Limitations

| Limitation | Description |
|------------|-------------|
| **Incomplete Code Inventory** | Single-code management works on the tested Weiser Halo Select. The cloud list returned HTTP 403; discovery reports last-known observed slots, not a guaranteed total or discovered PINs. Bulk deletion remains disabled. |
| **History Availability** | History is supported through the cloud API, but responses can be slow or fail. Last-event sensors retain cached values when history cannot be fetched. |
| **Schedule Validation** | Access-code actions support schedules, but not every schedule/model/firmware combination has been validated live. |
| **Firmware Updates** | The update entity remains work in progress; starting an installation and tracking its completion have not been validated on a live update. |
| **No Bluetooth** | Direct Bluetooth communication is not implemented; locks must be reachable through the cloud account. |
| **No HomeKit Sync** | HomeKit-paired locks must still use cloud API; HomeKit state is not synced. |

### Device Limitations

| Limitation | Description |
|------------|-------------|
| **WiFi Required** | Locks must be connected to WiFi (directly or via bridge) for remote control. |
| **Home Required** | Locks must be assigned to a "Home" in the Kwikset app before they appear in this integration. |
| **Single Account** | Each Home Assistant instance should use one Kwikset account per home to avoid token conflicts. |

### Secure Screen Switch

The **Secure Screen** switch is disabled by default because:
- It's a less commonly used feature
- Reduces resource usage for users who don't need it
- Can be enabled manually in entity settings if needed

To enable: **Settings** → **Devices & Services** → **Kwikset** → Select your lock → **Entities** → Enable "Secure Screen"

---

## 📌 Requirements

### Prerequisites

1. **Kwikset Account**: A valid Kwikset account with your locks registered
2. **Kwikset Home**: You must create a "Home" in the Kwikset app and add your locks to it
3. **Home Assistant**: Version 2024.1.0 or newer recommended
4. **HACS**: For easy installation (optional but recommended)

### Important Notes

> ⚠️ **KWIKSET DOESN'T PROVIDE AN OFFICIALLY SUPPORTED API**
> 
> This integration uses an unofficial API. Kwikset may change their API at any time, which could temporarily break this integration.

> ⚠️ **HOME SETUP REQUIRED**
> 
> This integration only works if you have created a Home in the Kwikset app or have been invited to a Home. Locks must be assigned to a Home.

---

## 📦 Installation

> ⚠️ **Upgrading from v0.3.x?** See the [Migration Guide](MIGRATION.md) for required steps.

### Option 1: HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=explosivo22&repository=kwikset-ha&category=integration)

1. Click the button above, or:
   - Open HACS in Home Assistant
   - Click "Integrations"
   - Click the three dots menu → "Custom repositories"
   - Add `https://github.com/explosivo22/kwikset-ha` as an Integration
2. Search for "Kwikset Smart Locks" and install
3. Restart Home Assistant
4. Continue to [Configuration](#-configuration)

### Option 2: Manual Installation

1. Download the latest release from [GitHub Releases](https://github.com/explosivo22/kwikset-ha/releases)
2. Extract and copy the `kwikset` folder to your `custom_components` directory:
   ```
   config/
   └── custom_components/
       └── kwikset/
           ├── __init__.py
           ├── config_flow.py
           ├── const.py
           └── ...
   ```
3. Restart Home Assistant
4. Continue to [Configuration](#-configuration)

> ⚠️ **Manual Installation Warning**: You won't receive automatic update notifications. Subscribe to repository releases for update alerts.

---

## ⚙️ Configuration

### Initial Setup

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=kwikset)

1. Click the button above, or:
   - Go to **Settings** → **Devices & Services**
   - Click **+ Add Integration**
   - Search for "Kwikset Smart Locks"
2. Enter your Kwikset account credentials (email and password)
3. If MFA is enabled, enter the verification code
4. Select the Kwikset Home to configure
5. Done! Your locks will appear as devices

### Installation Parameters

The following parameters are required during the integration setup:

| Parameter | Required | Description |
|-----------|----------|-------------|
| **Email** | Yes | The email address associated with your Kwikset account. This is the same email you use to log into the Kwikset mobile app. |
| **Password** | Yes | Your Kwikset account password. This is stored securely and used to authenticate with the Kwikset cloud API. |
| **Verification Code** | Conditional | A 6-digit code required if you have Multi-Factor Authentication (MFA) enabled on your Kwikset account. The code is sent via SMS or generated by your authenticator app, depending on your MFA configuration. |
| **Home** | Yes | Select which Kwikset home to configure. Each home is set up as a separate integration entry. Only homes that haven't been configured yet will be shown. |

> **Note**: Your credentials are used to authenticate with the Kwikset cloud API. Access and refresh tokens are stored locally and automatically renewed. Your password is only used during initial setup and reauthentication.

### Configuration Options

After setup, you can configure the integration options by going to **Settings** → **Devices & Services**, finding the Kwikset integration, and clicking **Configure**.

| Option | Description | Default | Range |
|--------|-------------|---------|-------|
| **Polling interval** | Polling interval when WebSocket is unavailable, and for supported door sensors even while connected. Other connected locks use a 900-second heartbeat. | 30 seconds | 30–900 seconds |

> **Tip**: Use 30 seconds for the fastest supported polling. Increasing the interval reduces cloud requests and delays polling-based state/history updates.

### Multiple Homes

To add additional Kwikset homes:
1. Go to **Settings** → **Devices & Services**
2. Click **+ Add Integration**
3. Search for "Kwikset Smart Locks"
4. Enter credentials and select the next home

Each home creates a separate integration entry.

---

## 🗑️ Removal

### Removing the Integration

To remove the Kwikset integration from Home Assistant:

1. Go to **Settings** → **Devices & Services**
2. Find the **Kwikset Smart Locks** integration
3. Click the three dots menu (⋮) on the integration card
4. Select **Delete**
5. Confirm the removal

This will remove all Kwikset devices and entities from Home Assistant. Your Kwikset account and locks are not affected.

### Uninstalling via HACS

To completely uninstall the integration:

1. First, remove the integration (steps above)
2. Open **HACS** → **Integrations**
3. Find "Kwikset Smart Locks"
4. Click the three dots menu (⋮)
5. Select **Remove** → **Remove**
6. Restart Home Assistant

### Manual Uninstallation

If you installed manually:

1. First, remove the integration from Settings (steps above)
2. Delete the `custom_components/kwikset` folder
3. Restart Home Assistant

---

## 🎛️ Entities

Each Kwikset lock creates the following entities:

### Lock Entity
| Entity | Type | Description |
|--------|------|-------------|
| `lock.<device_name>_lock` | Lock | Lock/unlock control and state |

### Sensor Entities
| Entity | Type | Category | Description |
|--------|------|----------|-------------|
| `sensor.<device_name>_battery` | Sensor | Diagnostic | Battery percentage (0-100%) |

### Door Position

Locks that report physical door position, including Halo Select with Door Status
enabled and calibrated in the Kwikset/Weiser app, expose:

| Entity | Type | Description |
|--------|------|-------------|
| `binary_sensor.<device_name>_door_position` | Door | Open/Closed, independently of the deadbolt's Locked/Unlocked state |

The sensor is attached to the existing lock device. It reports **Unknown** when
door sensing is disabled or its position is missing/unrecognized, and
**Unavailable** when device updates fail. Locks without door-position data do not
gain a door sensor.

Door position updates from cloud polling and from WebSocket events when supplied.
Supported locks retain your configured polling interval even with an active
WebSocket connection. Cloud updates can be delayed: verify the sensor follows your
physical door before using it for automatic locking.

For example, lock 30 seconds after the door changes from Open to Closed. Replace
both entity IDs with those shown on your lock's HA device page:

```yaml
alias: Lock after door closes
trigger:
  - platform: state
    entity_id: binary_sensor.front_door_door_position
    from: "on"
    to: "off"
    for: "00:00:30"
condition:
  - condition: state
    entity_id: binary_sensor.front_door_door_position
    state: "off"
  - condition: state
    entity_id: lock.front_door_lock
    state: "unlocked"
action:
  - service: lock.lock
    target:
      entity_id: lock.front_door_lock
mode: restart
```

In automations, a door sensor's `on` means Open and `off` means Closed. Unknown and
Unavailable do not satisfy the Closed condition. This example runs after a door
closure; customize the triggers separately if you also want locking after an
unlock while the door stays closed.

### Switch Entities
| Entity | Type | Category | Description |
|--------|------|----------|-------------|
| `switch.<device_name>_led` | Switch | Config | LED indicator on/off |
| `switch.<device_name>_audio` | Switch | Config | Audio feedback on/off |
| `switch.<device_name>_secure_screen` | Switch | Config | Secure screen mode on/off |

### Service Actions

This integration uses standard Home Assistant service actions:

#### Lock Actions
| Action | Description | Example |
|--------|-------------|---------|
| `lock.lock` | Lock the door | `service: lock.lock`<br>`target: entity_id: lock.front_door_lock` |
| `lock.unlock` | Unlock the door | `service: lock.unlock`<br>`target: entity_id: lock.front_door_lock` |

#### Switch Actions
| Action | Description | Example |
|--------|-------------|---------|
| `switch.turn_on` | Enable a setting | `service: switch.turn_on`<br>`target: entity_id: switch.front_door_led` |
| `switch.turn_off` | Disable a setting | `service: switch.turn_off`<br>`target: entity_id: switch.front_door_led` |
| `switch.toggle` | Toggle a setting | `service: switch.toggle`<br>`target: entity_id: switch.front_door_audio` |

> **Note**: This integration does not provide custom service actions. All functionality uses standard Home Assistant lock and switch services.

---

## 🏠 Use Cases & Automations

### Example 1: Auto-Lock at Night

```yaml
automation:
  - alias: "Auto-lock front door at night"
    trigger:
      - platform: time
        at: "22:00:00"
    condition:
      - condition: state
        entity_id: lock.front_door_lock
        state: "unlocked"
    action:
      - service: lock.lock
        target:
          entity_id: lock.front_door_lock
      - service: notify.mobile_app
        data:
          message: "Front door has been auto-locked for the night"
```

### Example 2: Low Battery Alert

```yaml
automation:
  - alias: "Kwikset low battery alert"
    trigger:
      - platform: numeric_state
        entity_id: sensor.front_door_battery
        below: 20
    action:
      - service: notify.mobile_app
        data:
          title: "🔋 Low Battery Alert"
          message: "Front door lock battery is at {{ states('sensor.front_door_battery') }}%"
```

### Example 3: Welcome Home Unlock

```yaml
automation:
  - alias: "Unlock when arriving home"
    trigger:
      - platform: zone
        entity_id: person.john
        zone: zone.home
        event: enter
    condition:
      - condition: state
        entity_id: lock.front_door_lock
        state: "locked"
      - condition: time
        after: "06:00:00"
        before: "23:00:00"
    action:
      - service: lock.unlock
        target:
          entity_id: lock.front_door_lock
```

### Example 4: Lock Status Dashboard Card

```yaml
type: entities
title: Front Door Lock
entities:
  - entity: lock.front_door_lock
  - entity: sensor.front_door_battery
  - entity: switch.front_door_led
  - entity: switch.front_door_audio
```

### Example 5: Guest Access Notification

```yaml
automation:
  - alias: "Notify when lock state changes"
    trigger:
      - platform: state
        entity_id: lock.front_door_lock
    action:
      - service: notify.mobile_app
        data:
          title: "🔐 Lock Status Changed"
          message: >
            Front door was {{ trigger.to_state.state }} at 
            {{ now().strftime('%I:%M %p') }}
```

---

## 🔧 Troubleshooting

### Common Issues

#### "Cannot connect" error during setup

**Cause**: Network issue or Kwikset API unavailable

**Solutions**:
1. Check your internet connection
2. Verify Kwikset app works on your phone
3. Try again in a few minutes (API may be temporarily down)
4. Check Kwikset server status

#### "Invalid authentication" error

**Cause**: Incorrect credentials or expired session

**Solutions**:
1. Verify email and password are correct
2. Try logging into the Kwikset app to confirm credentials
3. Reset your Kwikset password if needed

#### MFA verification code not working

**Cause**: Code expired or incorrect MFA type

**Solutions**:
1. Ensure you're using the most recent code
2. Check the correct MFA method (SMS vs authenticator app)
3. Codes expire quickly - enter within 30 seconds

#### "No available homes" error

**Cause**: No homes configured in Kwikset account

**Solutions**:
1. Open the Kwikset app
2. Create a new Home
3. Add your locks to the Home
4. Retry the integration setup

#### Locks not appearing after setup

**Cause**: Locks not assigned to the selected home

**Solutions**:
1. Open the Kwikset app
2. Verify locks are in the selected home
3. Wait 5 minutes for dynamic discovery
4. Use the "Reconfigure" option to trigger discovery

#### Lock shows "unavailable"

**Cause**: Communication issue with Kwikset cloud

**Solutions**:
1. Check if the lock is online in the Kwikset app
2. Verify the lock has good WiFi signal
3. Check lock battery level
4. Restart the integration

#### Actions fail with "Failed to lock/unlock"

**Cause**: API error or lock offline

**Solutions**:
1. Try the action in the Kwikset app
2. Check lock battery level
3. Verify lock WiFi connection
4. Check Home Assistant logs for details

### Comparing raw device status

Downloaded diagnostics include `raw_device_info` for each lock, with identifiers,
credentials, and access-code payloads redacted. These fields come from the most
recent device-info refresh; downloading diagnostics does not request new data.

To investigate a Halo Select door sensor:

1. Install this version and reload the Kwikset integration.
2. Keep the deadbolt unlocked and close the door.
3. Reload the integration to fetch current device info, then download diagnostics
   from **Settings → Devices & Services → Kwikset**.
4. Open the door, keep the deadbolt unlocked, reload again, and download a second
   diagnostics file.
5. Compare `raw_device_info` between the two files for fields that changed.

These snapshots contain device-info responses, not a WebSocket event capture.
Review diagnostics before sharing, since previously unknown API fields may contain
personal information.

### Device metadata

The SKU diagnostic sensor reads `sku` from the normal device-info response.
The Firmware update available binary sensor uses `firmwareupdateavailable` and
is created for locks that report a recognized availability flag at setup. Both
refresh through existing device polling and become unknown when their fields
are absent. The installed firmware remains in the device's information panel.
These entities do not query the separate SKU catalog or firmware bundle API and
do not offer firmware installation.

### Firmware update entity (work in progress)

Locks that report a recognized `firmwareupdateavailable` flag also get a
**Firmware (work in progress)** update entity. Its installed version comes from
`firmwarebundleversion` in normal device polling. When an update is offered,
the integration queries `GET devices/{id}/otau` for its optional `fwversion`
and reads the allowlisted `x-fw-ver` response header. A valid body version takes
precedence over the header. The target remains **Unknown (update available)**
when neither supplies a valid version different from the installed version.
No version number is invented.
The existing availability binary sensor remains available for automations.

The optional lookup runs during normal polling only when device information
reports an update. It has a five-second budget; failures keep normal lock state
usable with the unknown-target fallback. A valid `otauavailable: false` response
suppresses a stale positive device-info flag. Target metadata is invalidated on
an installed-version change or when no update is reported.

Selecting **Install** refreshes device information and checks availability again
before sending the APK's bodyless `POST devices/{id}/start-ota-update` once.
No firmware ZIP is downloaded or uploaded by this integration. The command uses
the authenticated integration session and verified app/device headers. There is
no automatic installation, command retry, redirect following, version selection,
or backup support. The signed firmware-bundle URL is not stored in the entity.

Progress reporting is incomplete: an accepted request stays pending until normal
polling observes a changed installed version. No percentage or phase is inferred
from the currently unvalidated OTA status fields. An empty status response or a
cleared availability flag does not prove installation completed.

A timeout, network error, or server error can hide an accepted start request.
The entity marks that outcome uncertain and blocks further starts, preserving
the pending guard across normal reloads/restarts when HA restore state is
available. Check the Weiser/Kwikset app to complete or investigate a stalled
update; pending status does not automatically clear after a timeout. A known
HTTP rejection clears the guard. Skipping applies to the unknown-version label,
so clear any skipped update in HA before checking for later offers.

This feature has been tested against mocks and a local HTTP server, not a live
firmware installation. The work-in-progress label is intentional.

### Experimental APK endpoint actions

These actions expose selected routes from the
[Weiser APK inventory](docs/weiser-apk-endpoints.md) for manual testing. Their
request formats have been inspected statically; device support and effects still
need live validation. They are actions only; no corresponding switches or number entities
are created. Garage-door SDK routes and fingerprint management are outside this
shortlist.

| Action | Method | Path | Target |
| --- | --- | --- | --- |
| `kwikset.set_double_tap_locking` | PATCH | `devices/{id}/doubletapstatus` | `device_id` |
| `kwikset.set_brightness` | PATCH | `devices/{id}/brightness` | `device_id` |
| `kwikset.set_secure_mode` | PATCH | `devices/{id}/securemode` | `device_id` |
| `kwikset.set_automatic_update_settings` | PATCH | `devices/{id}/otau/settings` | `device_id` |
| `kwikset.get_device_notifications` | GET | `devices/{id}/devicenotification` | `device_id` |
| `kwikset.set_device_notifications` | PATCH | `devices/{id}/devicenotification` | `device_id` |
| `kwikset.get_in_app_notifications` | GET | `users/me/inappnotifications` | `config_entry_id` |
| `kwikset.get_device_logs` | GET | `logs/devices/{id}` | `device_id` |
| `kwikset.get_device_history` | GET | `devices_v4/{id}/history_v4` | `device_id` |
| `kwikset.get_home_history` | GET | `homes/{id}/history` | `config_entry_id` |
| `kwikset.get_home_history_v2` | GET | `homes/{id}/history_v2` | `config_entry_id` |
| `kwikset.clear_in_app_notification` | DELETE | `users/me/inappnotifications/{notification_id}` | `config_entry_id`, `notification_id` |
| `kwikset.clear_in_app_notifications` | DELETE | `users/me/inappnotifications` | `config_entry_id` |
| `kwikset.get_device_metadata_v1` | GET | `devices/{id}` | `device_id` |
| `kwikset.get_home_devices_v2` | GET | `homes_v2/{id}/devices` | `config_entry_id` |
| `kwikset.set_cloud_attributes` | PATCH | `devices/{id}/thing-attributes` | `device_id` |
| `kwikset.check_device_name` | GET | `devices/checkdevicename` | `config_entry_id`, `query` |
| `kwikset.clear_device_logs` | DELETE | `logs/devices/{id}` | `device_id` |
| `kwikset.clear_device_history` | DELETE | `devices/{id}/history` | `device_id` |
| `kwikset.clear_device_history_v2` | DELETE | `devices/{id}/history_v2` | `device_id` |

Reload the integration after installation, then use **Developer Tools → Actions**.
For example, start with a read:

```yaml
action: kwikset.get_device_notifications
data:
  device_id: YOUR_HA_DEVICE_ID
```

Every PATCH action requires a `payload` JSON object, sent unchanged as the request
body. No default body is supplied. The [APK request-format notes](docs/weiser-apk-request-formats.md#additional-action-request-formats-2026-12-02)
record the verified keys/types: double-tap uses `doubletapstatus` as a string
`"true"`/`"false"`; secure mode uses `securemode` with the same string values;
brightness uses integer 0/1/2. Notification payloads contain both
`LockNotification` and `UnlockNotification` maps of JSON booleans. These are
top-level payload fields, without the GET response's `data` wrapper.
Writes can change real device/account settings, including
access behavior for secure mode and firmware policy for automatic-update settings.
In-app notifications are account-wide even though a home config entry selects
the credentials. `clear_in_app_notification` deletes the notification identified
by `notification_id` from `get_in_app_notifications`; the ID is URL-encoded as one
path segment. `clear_in_app_notifications` deletes the account's entire in-app
notification inbox, across homes. Both send a bodyless DELETE, without changing
the device notification preferences or clearing device logs/history. They can
remove information from the vendor app, so inspect the inbox before testing.

`get_device_metadata_v1` reads the legacy device-info route for comparison with
the normal `devices_v2/{id}` polling response. `get_home_devices_v2` reads the
alternate home-device list using the selected config entry's home ID. These
actions return raw responses without updating HA metadata or device discovery.

`set_cloud_attributes` requires an explicit `payload` JSON object with
`firmwareversion` (string) and `hardwarevariant` (integer). These report
firmware/hardware metadata. The exact revision source and live effects remain
unverified; do not fabricate values or assume the revision equals the bundle
version. Automatic-update bodies use integer `otauenabledmode` (0 manual, 1 auto)
and `otauautostarttime` (the app's selected 24-hour clock hour); timezone behavior
still needs validation.

`check_device_name` requires a nonempty `query` object mapping parameter names
to string values. The query is URL-encoded and sent without a request body.
The APK declares `devicename` as its only query parameter; it declares no home-ID
parameter. The config entry selects credentials. The raw response model includes
`data[].isdevicenamexists`, a boolean, and `total`; the action does not interpret
the response or update device names. For example:

```yaml
action: kwikset.check_device_name
data:
  config_entry_id: YOUR_KWIKSET_CONFIG_ENTRY_ID
  query:
    devicename: Halo Select
```

`get_device_history` returns the raw cloud response behind the existing history
sensors, with an optional positive `top` limit (default 200). It does not update
HA's cached history. Home-history v1/v2 are separate diagnostic reads using the
home ID from the selected config entry. Optional query keys are listed below;
filter/date syntax and server limits remain unverified.

| Read actions | Optional `query` fields (case-sensitive) |
| --- | --- |
| `get_in_app_notifications` | `top`, `startkey`, `filter`, `orderBy` (strings) |
| `get_home_history`, `get_home_history_v2` | `startkey`, `top`, `fromdate`, `toDate`, `filter`, `orderby` (strings) |
| `get_device_logs` | `pageSize`, `recordId` (integers, GDO SDK route) |

Omitting `query` or using `{}` preserves the previous bodyless GET request.
No pagination defaults are inferred. In-app notifications returned 403 on both
HHI hosts for the tested account; optional query parameters have not been live
validated as a remedy.

The log GET/DELETE routes belong to the bundled garage-door SDK, using a separate
GDO base URL and authentication client. The retained diagnostic actions still
target the two lock API hosts; GDO routing/authentication is not implemented.
They are not established as Halo Select log APIs. Their 403 responses on both
lock hosts do not establish that the lock has no logs. See the request-format
notes for the source trace and service distinction.

`clear_device_logs`, `clear_device_history`, and `clear_device_history_v2` send
one bodyless DELETE to their respective vendor routes. They can irreversibly
remove vendor logs/history; the exact deletion scope and effects remain
unverified. They do not delete HA recorder/logbook data or explicitly clear HA's
cached history. Subsequent cloud events/polling may reflect the vendor-side
changes. An HTTP success alone does not establish which records were removed;
check the vendor app before retrying an uncertain cleanup request.

For a home-wide history read:

```yaml
action: kwikset.get_home_history_v2
data:
  config_entry_id: YOUR_KWIKSET_CONFIG_ENTRY_ID
```

To clear one notification after inspecting its exact ID:

```yaml
action: kwikset.clear_in_app_notification
data:
  config_entry_id: YOUR_KWIKSET_CONFIG_ENTRY_ID
  notification_id: 'EXACT_ID_FROM_GET_IN_APP_NOTIFICATIONS'
```

All these actions accept `use_app_endpoint: true` to use
`https://app-endpoint.prod.kwikset.com/`; otherwise they use the integration's
default host under `/prod_v1/`. Device requests include the available app/lock
metadata headers described below. Secondary authorization is not added.
Each action sends one request without automatic retries or redirects and returns
`http_status` plus `response` (the parsed JSON body, text for a non-JSON body, or
null for an empty body). HTTP success only confirms cloud acceptance; these
actions do not wait for device confirmation or optimistically update HA settings.
Normal cloud events and polling can reflect any resulting changes.

Failures report an HTTP status or exception category without starting account-wide
reauthentication. A timed-out write may have reached the lock: check the app before
retrying. Responses are unredacted and may contain personal data; review before
sharing. No live test requests were sent while adding these actions.

### Cloud device and home diagnostics

These on-demand GET actions return the cloud JSON unchanged. They never change
lock configuration or start firmware updates. The availability action can refresh
version metadata and suppress a stale offer; the other actions preserve HA state. Endpoints were
identified in the Weiser app and still need validation against each lock/account.
The firmware query retrieves a bundle download URL, which may match the installed
version; it does not establish that a newer update exists. Treat its signed URL
as a temporary download credential and redact the query string before sharing.
The separate product/SKU action remains available for diagnostics even if the
vendor catalog returns `SKU_NOT_FOUND` for a lock with a known SKU.
Reload the integration after installing an update to register new actions.

| Action | Target field | GET path (under `/prod_v1/`) |
| --- | --- | --- |
| `kwikset.get_device_proof_of_status` | `device_id` | `devices/{id}/proofofstatus` |
| `kwikset.get_firmware_info` | `device_id` | `devices_v2/{id}/firmware` |
| `kwikset.get_firmware_update_availability` | `device_id` | `devices/{id}/otau` |
| `kwikset.get_firmware_update_status` | `device_id` | `devices/{id}/otau/status` |
| `kwikset.get_automatic_update_settings` | `device_id` | `devices/{id}/otau/settings` |
| `kwikset.get_product_info` | `device_id` | `devices/{id}/productsku` |
| `kwikset.get_home_feature_support` | `config_entry_id` | `homes/{id}/feature-flags/support-check` |

Run the actions from **Developer Tools → Actions**. `device_id` is the HA device
registry ID; `config_entry_id` selects the Kwikset integration entry for a home.
Failures report an HTTP status or error category without exposing the error body
or starting account-wide reauthentication. Responses may contain personal or
sensitive data; redact these values before sharing. Requests use the integration's
existing API host; live compatibility and response schemas remain unverified.

For `get_firmware_info`, `get_product_info`, and
`get_firmware_update_availability`, the optional
`use_app_endpoint: true` flag queries the APK's
`https://app-endpoint.prod.kwikset.com/` host for that request only. It defaults
to `false`. The app host uses the same route without the `/prod_v1/` prefix;
authentication and request headers are otherwise identical. Compare each action
with the flag off and on, using the same device:

```yaml
action: kwikset.get_firmware_info
data:
  device_id: YOUR_HA_DEVICE_ID
  use_app_endpoint: true
```

Repeat with `kwikset.get_product_info`. Enable the
[temporary error capture](#temporary-raw-websocket-and-http-error-logging) to
compare detailed error bodies from both hosts. Record which flag value produced
each result. This comparison does not change the integration's API host or lock
settings.

Firmware, availability, and product/SKU queries send `x-app-ver: 2.12.0` and
`x-platform: android`. They derive `x-fw-ver` from `firmwarebundleversion` and
`x-dev-typ` from `bleadvertisement` in the latest cached device information.
For Halo-3 product IDs (22, 23, 25, 26, 27), `x-hw-var` uses `productvariant`;
other models use `hardwarevariant`, following the APK's selection rule. Numeric
headers use decimal strings. Missing or malformed values are omitted. No phone
model, Android version, or secondary token is fabricated. Header values are
the same for both host choices and do not change lock configuration.

Home feature support sends the required `x-app-ver: 2.12.0` and
`x-platform: android` compatibility headers verified in the Weiser APK. It reads
the account's `brandname` to send `x-app-name: Weiser` or `Kwikset` (the default
when the brand is absent). See the [APK request findings](docs/weiser-apk-request-formats.md)
for the remaining device-header and API-host differences under investigation.

To inspect version discovery without starting an installation, run
`kwikset.get_firmware_update_availability` with your HA `device_id` and optionally
`use_app_endpoint: true`. It returns the raw body and refreshes validated metadata
on the update entity (`reported_target_version`). It cannot create an update
offer when primary device-info availability is false or unknown. Other read-only
actions preserve HA state; this action can update target metadata and suppress
an offer explicitly rejected by the availability endpoint.

### Checking cloud access codes and sync status

The following indexed queries complement the overall `get_access_code_crc`
action. Each requires a lock's HA `device_id` and a numeric `index` (0–255):

| Action | GET path suffix | URL index format |
| --- | --- | --- |
| `kwikset.get_access_code_slot_crc` | `remoteaccesscode/{index}` | Uppercase hex |
| `kwikset.get_access_code_block8_crc` | `remoteaccesscodeeight/{index}` | Uppercase hex |
| `kwikset.get_access_code_block64_crc` | `remoteaccesscodesixtyfour/{index}` | Decimal |

```yaml
action: kwikset.get_access_code_slot_crc
data:
  device_id: YOUR_HA_DEVICE_ID
  index: 0
```

Change the action name to query a block. Enter the index as a decimal number;
the integration formats it as the app does (for example, index 10 becomes `A`
for a slot/block-of-8 request and `10` for a block-of-64 request). These are
endpoint indexes, not a first-slot/count range; valid indexes and their meaning
still need confirmation for each lock. The 0–255 bound is an input guard, not a
claim that every index is supported by every endpoint.

By default, the response is returned unchanged, including operation tokens, empty
data, and vendor-specific fields. A returned token may require subsequent
subscription data; it is not confirmation of an occupied slot. `total` is the
number of response records, not a verified code count.

To capture the follow-up WebSocket reply with the same action:

```yaml
action: kwikset.get_access_code_block8_crc
data:
  device_id: YOUR_HA_DEVICE_ID
  index: 1
  wait_for_update: true
  timeout: 20
```

`wait_for_update` defaults to false. `timeout` is the reply wait after the HTTP
acknowledgement, in seconds (1–30, default 20); the HTTP request retains its
existing timeout/retry handling. An active integration WebSocket connection is
needed to receive replies.

The capture listener is attached before the GET so replies arriving before the
HTTP acknowledgement are retained. Matching uses the selected device, operation
token from `lockmqresponse`, command, and response field. The result contains:

| Field | Meaning |
| --- | --- |
| `response` | Original HTTP acknowledgement, unchanged |
| `requested_index` | Numeric index supplied to the action |
| `returned_index` | Index byte decoded from a valid reply frame, otherwise null |
| `reply` | Raw CRC field, `lockmqresponse`, and available sync-success/failure fields; otherwise null |
| `status` | `received`, `index_mismatch`, `timed_out`, `missing_token`, `malformed_reply`, or `unavailable` |

A token-matched reply with a different index is returned as `index_mismatch`,
rather than discarded. Short slot replies ending in `FD`, such as `1B0200FD` and `1B0207FD`,
are instead reported as `unavailable`, with a null `returned_index`: they may
echo zero or the requested index, and their precise meaning is unverified. Block-of-64
index-encoding differences are still reported as `index_mismatch`. `received`
means the reply frame arrived with a matching index, not that a slot is occupied
or a programming operation succeeded. Inspect the raw sync-success/failure fields
as well. On timeout or missing token, the acknowledgement is still returned.
Listeners are removed after completion, timeout, error, or cancellation.

Capture does not decode occupancy or write tracking data; normal integration
event handling continues. Reply fields may contain names or PIN data encoded as
hex. Review and redact before sharing, even though account email and device ID
are omitted from the captured reply.

Cloud diagnostic actions query the cloud directly without modifying the lock.
CRC actions leave HA's stored metadata unchanged; discovery also updates the local
access-code inventory. Run them from **Developer Tools → Actions** and select
your Kwikset device. Replace the device ID in these examples with the HA device
registry ID, not the lock's serial number.

To discover app-created codes and populate HA's access-code count:

```yaml
action: kwikset.discover_access_codes
data:
  device_id: YOUR_HA_DEVICE_ID
  start_index: 0
  end_index: 7
  timeout: 5
```

This queries each index sequentially, including indexes after unavailable replies.
The range is inclusive and limited to 16 slots per call; both bounds must be
between 0 and 255. Defaults are 0 through 7. The timeout applies to each WebSocket
wait after its HTTP acknowledgement; HTTP requests have their own timeout/retries.
An active WebSocket connection is required. A cloud request failure fails the
action; timeouts and other reply outcomes are reported per slot.

The response contains `start_index`, `end_index`, `confirmed_count`, and `slots`.
Each slot has `requested_index`, `returned_index`, and `status`. Confirmed
`occupied` slots also include `name`. Only a successful sync with a matching index
and a supported, valid name layout is counted. The decoder supports the observed
length values 4 and 5, locating the name after the variable-length packed-code
field without decoding or returning that field. An observed optional tag `01`
with a four-byte value is validated and skipped before reading the name; its
meaning is not interpreted. Other tags and lengths remain unsupported. Other statuses include
`unavailable`, `unrecognized_reply`, `sync_failed`, `sync_unconfirmed`,
`index_mismatch`, `malformed_reply`, `missing_token`, and `timed_out`.
Unavailable and unknown slots are **not confirmed empty**. `confirmed_count` is
only a lower bound within the requested range, not the lock's total code count.

After a completed scan, confirmed occupied slots and names are saved in HA's
existing access-code metadata store with `source: device` and an empty code.
The access-code count sensor and its slot/name attributes use a separate observed
inventory, never the union of saved HA programming records. A stale HA record or
pending slot 0 therefore does not inflate the count. `list_access_codes` still
includes saved programming metadata for management. They survive polling, integration
reloads, and restarts. HA-managed programming metadata is preserved; sensor names come from discovery.
Matching observed slots are counted once. Discovered entries cannot supply a PIN for edit/enable/disable
actions; those actions still require an explicit PIN for device-sourced codes.

Unavailable replies exclude a slot from the observed count, but do not delete
its saved name/PIN metadata or establish that it is empty. Malformed, unknown,
or timed-out replies preserve prior observations. Slots outside the requested
range are preserved. The sensor is unknown before any device-backed inventory
is available; its count is a lower bound, not proof of a complete inventory. A failed cloud request aborts
the scan without merging its partial results. A successful delete through HA
removes the corresponding entry. Deletions made in the app may leave stale
entries because no confirmed-empty reply is decoded yet; this sensor reports
last-known slots, not a complete live inventory. Discovery remains explicit;
there is no automatic scan at startup or during polling. Confirmed create/edit/
delete actions refresh the affected slot, or indexes 0–15 when automatic assignment
is unresolved. Scan other ranges explicitly when needed. Home-user counts are
unchanged.

Discovery returns and stores no discovered PINs or raw frames. Names are personal
data, saved locally and exposed in sensor attributes; redact them before sharing. Existing
raw CRC actions can include sensitive frames; normal integration debug logs omit
raw WebSocket/code payloads. Library debug logging may still expose raw data.
Block checksums are not used to infer occupancy. Compare discovery with your
app before relying on its count; other firmware layouts remain unverified.

To investigate the overall remote access-code checksum endpoint used by the
Weiser app:

```yaml
action: kwikset.get_access_code_crc
data:
  device_id: YOUR_HA_DEVICE_ID
```

This queries `GET /prod_v1/devices/{device_id}/remoteaccesscode` on the same API
host used by the integration. The cloud JSON response is returned unchanged,
including empty data and vendor-specific fields. The app expects an `accesscode`
string inside the `data` list. This is checksum/synchronization data, **not a code
count or a list of PINs**. The action does not update sensors or tracked codes.
This endpoint returned the expected checksum data in the live Weiser test; other
locks/accounts still need validation. An HTTP error is reported without starting
account-wide reauthentication. Reload the integration after
installing the change to register the action. Redact personal information and
sensitive values before sharing the response.

```yaml
action: kwikset.get_access_codes
data:
  device_id: YOUR_HA_DEVICE_ID
```

The response contains `access_codes` and `total` from the cloud. Compare this with
`kwikset.list_access_codes`, which returns HA's cached metadata and detected slots.

The access-code count sensor and `kwikset.list_access_codes` can omit codes created
in the Weiser/Kwikset app when the lock does not report their occupied slots. If
`kwikset.get_access_codes` returns HTTP 403, the cloud list is unavailable; HA's
local count is not a reliable total. Deleting an individual code uses the slot
you specify and does not require a complete local list. Any cloud rejection is
reported, and its tracked metadata is retained. Bulk deletion remains disabled.

`kwikset.list_users` and the home-user count refer to shared home members, not
people assigned keypad access codes. An empty shared-user response does not
establish that the lock has no app-created access codes.

To check a create or edit request, use the operation token returned by that action:

```yaml
action: kwikset.get_access_code_status
data:
  device_id: YOUR_HA_DEVICE_ID
  token: 'YOUR_OPERATION_TOKEN'
```

This returns the cloud status response unchanged, so vendor-specific fields remain
available for investigation. A token from create/edit alone does not confirm the
code was programmed successfully. These action responses are **not redacted** and
may contain PINs or personal information; remove sensitive values before sharing.
Query failures include the HTTP status when available, or an exception category
otherwise. Share that error text when troubleshooting. An endpoint returning
HTTP 403 does not by itself establish that your account password is incorrect;
these diagnostic queries do not start account-wide reauthentication.
Reload the integration after installing this update to register the new actions.

Investigation notes and the preserved static route catalog are available in
[Weiser API investigation](docs/weiser-api-investigation.md). All diagnostic
actions remain available for further debugging.

### Access-code programming confirmation

`create_access_code`, `edit_access_code`, and `delete_access_code` attach a listener
before submitting the request and wait up to 20 seconds after the HTTP ACK for a
WebSocket reply with the same operation token. An active WebSocket connection is
required. Only an explicit boolean sync-success flag confirms the outcome;
unsupported command payloads can still be confirmed by token and sync flag.
Normal logs and action responses do not include raw programming frames or PINs.

Responses include `token`, `slot`, `status`, and `confirmation_command` (numeric
command when available). Status is `confirmed`, `failed`, `unconfirmed` (timeout),
or `missing_token`. Metadata changes only on confirmed success. A confirmation
failure or timeout preserves existing metadata. An unconfirmed request may still
have reached the lock: use discovery/the app before retrying. The integration
does not automatically resubmit create/edit/delete on a request failure.

Confirmed actions refresh discovery and return a separate `discovery_status` of
`completed`, `unconfirmed`, or `failed`. A discovery problem does not turn a
confirmed programming operation into a failure or resubmit it. Create returns an
assigned slot only when the reply can be decoded; otherwise slot 0 remains an
unresolved assignment, and no new HA programming record is saved against a
guessed slot. Discovered names/counts still update. Existing unassigned slot-0
metadata is never attached to a later code without a correlated assignment.

Delete constructs the APK-verified TLV8 record (including its length byte) and
uses the authenticated request helper, bypassing the library's list-based pre-check
because the list GET returns 403 on the tested lock. The cloud still validates
single-slot deletion; bulk deletion stays blocked. Create, edit, delete, reload
persistence, and app-side discovery reconciliation have passed live Halo Select
validation. Other devices and firmware remain unverified.

`get_access_code_status` remains an unchanged raw diagnostic action. A create
query returned `message: '030107'`, agreeing with enabled slot 7; an edit query
returned an empty message even though the updated PIN worked. Earlier queries
returned HTTP 400, whose cause and timing remain unresolved. Programming
confirmation therefore continues to use WebSocket evidence. Always quote tokens
to preserve leading zeroes. See the [live validation notes](docs/weiser-api-investigation.md#live-validation-2026-12-02)
for the observed results and remaining protocol unknowns.

### Debug Logging

Enable debug logging to troubleshoot issues:

```yaml
# configuration.yaml
logger:
  default: info
  logs:
    custom_components.kwikset: debug
    aiokwikset: warning
```

### Temporary raw WebSocket and HTTP error logging

For protocol debugging, explicitly enable the sensitive logger in Tools → Actions
(Developer Tools on older HA versions) after installing this build:

```yaml
action: logger.set_level
data:
  custom_components.kwikset.raw_payloads: debug
```

This prints complete known-device WebSocket payloads, including fields the parser
cannot decode. It can expose PINs encoded as hex, names, email addresses, and
operation tokens. Keep captures private and redact before sharing. Ordinary
`custom_components.kwikset: debug` does not enable raw payload logging: the child
logger must be explicitly set to `debug`.

The same opt-in also captures HTTP error response bodies from
`kwikset.get_firmware_info`, `kwikset.get_firmware_update_availability`, and
`kwikset.get_product_info`. Enable it, rerun the
failing action, then look for `SENSITIVE cloud diagnostic error` in the HA logs.
The entry contains the endpoint name, API hostname, HTTP status, and up to 4096 characters
of the response body; longer bodies are marked `[truncated]`. Non-JSON error
responses are captured too. HTTP 400 responses from these diagnostic actions are not retried. Transient failures
such as HTTP 500 still retry and may produce repeated entries.

HTTP capture does not print request/response headers or successful response
bodies. Known ID tokens, access tokens, and refresh tokens are replaced with
`<REDACTED>` in the body. Other personal information or secrets echoed by the
server may still appear, so review and redact before sharing. Action results,
authentication, and retry behavior are unchanged. This diagnostic capture does
not itself change request headers or select a different API host.

Turn it off after capturing the event:

```yaml
action: logger.set_level
data:
  custom_components.kwikset.raw_payloads: warning
```

These runtime logger settings require no restart. They are not persisted by this
integration. If you explicitly enabled the raw logger in your logger configuration,
remove that entry or set it to `warning` there as well.

### Getting Help

1. Check the [GitHub Issues](https://github.com/explosivo22/kwikset-ha/issues) for known problems
2. Review Home Assistant logs for error details
3. Use the Diagnostics feature: **Settings** → **Devices & Services** → **Kwikset** → **Download Diagnostics**
4. Open a new issue with diagnostics file attached (sensitive data is automatically redacted)

---

## 📊 Quality Scale Compliance

This integration meets the [Home Assistant Integration Quality Scale](https://developers.home-assistant.io/docs/core/integration-quality-scale) **Platinum tier**.

### Current Status: Platinum ✅

| Tier | Status | Requirements Met |
|------|--------|------------------|
| **Bronze** | ✅ Complete | 18/18 |
| **Silver** | ✅ Complete | 10/10 |
| **Gold** | ✅ Complete | 18/18 |
| **Platinum** | ✅ Complete | 3/3 |

### Key Quality Features

- **Config Flow**: Full UI-based setup with MFA support
- **Reauthentication**: Automatic token refresh with reauth flow
- **Dynamic Discovery**: Automatic detection of new/removed devices
- **Stale Device Removal**: Cleanup of devices removed from account
- **Diagnostics**: Full diagnostic data with sensitive info redaction
- **Test Coverage**: Comprehensive pytest test suite with 95%+ coverage
- **Type Safety**: Full type annotations with `py.typed` marker
- **Strict Typing**: All modules pass mypy strict type checking
- **Async Dependency**: Uses fully async `aiokwikset` library
- **Inject WebSession**: Passes Home Assistant's aiohttp session to API client
- **Error Handling**: Proper exception handling with user-friendly messages

See [INTEGRATION_QUALITY_SCALE.md](INTEGRATION_QUALITY_SCALE.md) for detailed compliance tracking.

---

## 🤝 Contributing

Contributions are welcome! Please:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Make your changes
4. Run validation (`./scripts/validate`)
5. Commit your changes (`git commit -m 'feat: add amazing feature'`)
6. Push to the branch (`git push origin feature/amazing-feature`)
7. Open a Pull Request

### Development Setup

```bash
# Clone the repository
git clone https://github.com/explosivo22/kwikset-ha.git
cd kwikset-ha

# Create a Python 3.12 environment and install dependencies
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements_test.txt

# Enable the tracked pre-commit hook (once per clone)
git config --local core.hooksPath .githooks

# Run all local checks manually
./scripts/validate
```

The pre-commit hook runs Ruff linting, formatting checks, mypy, and the full
pytest suite before each commit, and blocks the commit if any check fails.
The script uses `.venv/bin/python` when available, otherwise `python3` from
your PATH. It checks the current working tree, including unstaged changes;
stage the changes you intend to commit before running validation.

Use `./scripts/validate lint` or `./scripts/validate test` to run just those
checks. CI uses these same commands. Hassfest and HACS validation remain in CI.
Local hooks can be bypassed and must be enabled separately in each clone.

---

## 💬 Support

- **Issues**: [GitHub Issues](https://github.com/explosivo22/kwikset-ha/issues)
- **Discussions**: [GitHub Discussions](https://github.com/explosivo22/kwikset-ha/discussions)
- **Buy Me a Coffee**: [Support Development](https://www.buymeacoffee.com/Explosivo22)

---

## 📄 License

This project is licensed under the Apache 2.0 License - see the [LICENSE](LICENSE) file for details.

---

## ⚠️ Disclaimer

This integration is not affiliated with, endorsed by, or connected to Kwikset or Spectrum Brands. Kwikset is a trademark of Spectrum Brands, Inc. This is an unofficial integration using an undocumented API that may change at any time
