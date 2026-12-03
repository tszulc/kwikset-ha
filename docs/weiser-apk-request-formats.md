# Weiser diagnostic request formats

Inspected 2026-12-02 by pulling the installed `com.weiser.blewifi` APK over
authorized USB debugging. APK SHA-256:
`155659a70c35b0d078ae4d7be746792dd644e9718151ff3aba7dcb919723de03`.
This matches the [endpoint inventory](weiser-apk-endpoints.md).

These findings come from static inspection of Retrofit interfaces, call sites,
and OkHttp interceptors in the installed APK, not a live HTTP capture. No lock
commands were sent and no account tokens were extracted. Header values sourced
from the app's private lock cache have not been read or verified on the wire.

## Methods, paths, and bodies

All four requests use GET, with only a path parameter. None declares a query
parameter, request body, form encoding, or endpoint-specific header parameter.

| HA action | Retrofit path | App response model |
| --- | --- | --- |
| `get_firmware_info` | `devices_v2/{id}/firmware` | `List<LockFirmwareResponse>`; each item contains `firmwarebundleurl` |
| `get_firmware_update_status` | `devices/{id}/otau/status` | `OtauStatusResponse`, with a `data` object |
| `get_home_feature_support` | `homes/{id}/feature-flags/support-check` | `HomeDevicesFeatureSupportedResponse` |
| `get_product_info` | `devices/{id}/productsku` | `List<SkuResponse>` |

The list response converter unwraps the server's `data` envelope. This is
response processing, not a JSON request body. In particular, the firmware
endpoint retrieves a firmware bundle URL rather than simply the current
installed firmware version.

The production app config supplies `https://app-endpoint.prod.kwikset.com/` as
the HHI base URL, directly to the Retrofit builder. The integration instead
uses `https://ynk95r1v52.execute-api.us-east-1.amazonaws.com/prod_v1/` from
`aiokwikset==0.7.3`. The APK evidence does not establish whether these front
doors behave identically. Do not prepend `/prod_v1/` to the app's configured
base URL without separate evidence.

## Shared authentication and transport

All four methods have `@NeedsAuth`. `AuthRestInterceptor` builds:

```http
Authorization: Bearer <primary-region ID token>
AuthorizationSecondary: Bearer <secondary-region ID token>
```

The app selects tokens by primary/secondary region. Its interceptor writes both
headers; a missing token becomes the literal string `Bearer null`. This
documents app behavior, not a recommendation to send a placeholder token.
The integration currently adds only the primary `Authorization` header.
Whether secondary authorization is required by these routes is unverified.

OkHttp's bridge adds `Host`, `Connection: Keep-Alive`,
`Accept-Encoding: gzip`, and `User-Agent: okhttp/5.0.0-alpha.14` when absent.
With these bodyless GET methods it does not add a JSON `Content-Type` or a
body-derived `Content-Length`. Actual protocol framing may differ for HTTP/2.

## Home feature support headers

`VersionRequestInterceptor` explicitly recognizes `feature-flags/support-check`
and adds the following headers. The Android version was read from the connected
phone using `getprop`.

```http
x-app-ver: 2.12.0
x-and-ver: 17
x-platform: android
x-app-name: Weiser
```

The version is the configured equivalent production version, not the package's
full `2.12.0-weiser` version name or numeric build code. The brand comes from
the enum's `.name()`, so `Weiser` is case-sensitive in this reconstruction.
This branch does not add firmware, hardware, or phone-model headers.

## Firmware information, firmware-update status, and product/SKU headers

All three use the same device-header branch. The interceptor extracts an
18-character lock ID following `devices/` or `devices_v2/`, then looks up
`LockSystemInfoDatabaseModel` in the app cache.

When a nonempty cached bundle firmware revision is available, it adds:

```http
x-app-ver: 2.12.0
x-and-ver: 17
x-platform: android
x-and-name: Pixel 10 Pro
x-fw-ver: <cached bundleFwRevision string>
x-dev-typ: <String.valueOf(cached bleAdvertisement)>
x-hw-var: <hardware variant as a decimal string>
```

`x-hw-var` is `String.valueOf(hwVariantState)` for non-Halo-3 models. For a
Halo-3 product ID it is `String.valueOf(productVariantObject.getValue())`,
falling back to `0` if that variant object is absent. `x-dev-typ` is a cached
BLE advertisement integer converted to text, not the model name; if the cached
integer is null, Java's conversion produces the literal `null`.

When no nonempty cached bundle firmware revision is available, the fallback is:

```http
x-app-ver: 2.12.0
x-and-ver: 17
x-and-name: Pixel 10 Pro
```

The fallback does not add `x-platform`, `x-fw-ver`, `x-dev-typ`, or `x-hw-var`.
Neither device branch adds `x-app-name`. The exact branch used for the user's
lock cannot be established from static inspection alone.

## Interpretation of the reported results

- Home feature support explicitly reported missing `x-app-ver`, `x-platform`,
  and `x-app-name`. The original integration request omitted these headers;
  the app's interceptor supplies them. The integration now adds the three
  required headers for this action, selecting the brand from the account's
  `brandname` and defaulting to Kwikset when absent. It omits the phone-specific
  Android version header, which the reported error did not require.
- Firmware information and product/SKU returned HTTP 400. Missing version or
  cached lock headers are plausible causes, but not proven. Base-URL and
  secondary-authorization differences also remain untested.
- Firmware-update status returned `data` with null `otaucurrentmodestate`, an
  empty `otauprogress`, and null `fwversion`. This establishes that the request
  received a response, not that firmware updates are unsupported or unavailable.

## Follow-up diagnostic changes

Live comparisons returned the same `BAD_ARGUMENT` / `GetFirmwareBundleURL`
error for firmware and `SKU_NOT_FOUND` / `getDeviceSKU` error for product/SKU
on both API hosts. Switching hosts alone did not resolve either lookup.

The firmware and product/SKU diagnostic actions now send `x-app-ver: 2.12.0`,
`x-platform: android`, and available lock metadata from the cached device-info
response: `firmwarebundleversion` for `x-fw-ver`, `bleadvertisement` for
`x-dev-typ`, and `productvariant` for Halo-3 `x-hw-var` or `hardwarevariant`
otherwise. Halo-3 product IDs in this APK are 22, 23, 25, 26, and 27. Missing
or malformed values are omitted rather than substituted with placeholders.
Firmware versions accept dotted hexadecimal components; numeric headers accept
up to ten decimal digits and are normalized to decimal strings.

The provided Halo Select diagnostics establish all three lock values are
available, and product ID 22 uses the product-variant branch. The subsequent
live results below validate firmware-bundle retrieval for this lock. The
implementation does not fabricate phone headers, add secondary authorization,
or change other actions.

The subsequent live test succeeded for firmware information after adding those
headers, returning a signed download URL for bundle `04.01.94.12`, matching the
reported installed version. This confirms bundle retrieval works for the tested
lock, not that a newer update exists. The update-status response remained empty,
and product/SKU still returned `SKU_NOT_FOUND` on both hosts. Device information
already supplies the SKU and explicit firmware-availability flag; normal metadata
entities use those fields instead. Signed download query strings are not retained.

## Latest-version discovery

The no-update dialog opened from Lock Settings does not perform an independent
latest-version lookup: `hp/e0.java` checks the availability flag and inserts
the cached `getBundleFwRevision()` value into `fw_is_up_to_date_description`.

Two additional metadata sources exist in this APK:

- `GET devices/{id}/otau` (`checkOtauAvailability`) returns
  `OtauAvailabilityResponse` with required boolean `otauavailable` and optional
  string `fwversion`, confirmed by its serializer. This differs from
  `devices/{id}/otau/status`, which carries update progress.
- `VersionResponseInterceptor` reads `x-fw-ver` from responses, calls
  `upsertLatestFirmwareVersion(lockId, value)` on the firmware cache, and updates
  `UpdateManager.setLatestFirmwareVersion`. The identically named request header
  carries the installed version; request and response roles differ.

The integration validates these values as dotted hexadecimal versions, prefers
the availability body over a successful-response header, and keeps installed
firmware separate. Unknown or installed-equal targets retain the work-in-progress
label when the device still reports an update. The no-update availability path
is now validated on the tested lock. Discovery of a target version during a real
update offer and firmware installation still need live validation.

### Live no-update validation (2026-12-02)

The deployed availability action returned only `otauavailable: false`.
The update entity reported `state: off`, installed and latest versions both
`04.01.94.12`, `in_progress: false`, and `reported_target_version: null`.
Neither the availability body nor the captured response header supplied a
validated target. Latest matching installed represents the no-update state;
it is not an independently discovered target version.

The SKU sensor reports `9GED98000-001` from normal device information. The
separate SKU lookup still returns `SKU_NOT_FOUND` on both API hosts, now once per
explicit request. The OTA progress endpoint remains empty. Retain the diagnostic
actions and the update entity's work-in-progress label until an actual offered
version, installation, and device-side progress have been validated.

## APK source locations

Paths below are relative to JADX's `sources/` output; extracted APK and Java
files are temporary inspection artifacts, not repository dependencies.

- `com/spectrum/sdk/interfaces/rest/device/DeviceRestInterface.java`
- `com/spectrum/sdk/interfaces/rest/home/HomeRestInterface.java`
- `com/spectrum/sdk/interfaces/rest/interceptors/VersionRequestInterceptor.java`
- `com/spectrum/sdk/interfaces/rest/interceptors/AuthRestInterceptor.java`
- `com/spectrum/sdk/interfaces/rest/RestInterfaceBuilder.java`
- `com/spectrum/halo/core/KwiksetApp.java`
- `com/spectrum/halo/core/ServerEnvironment.java`
- `com/spectrum/sdk/SpectrumSdkConfig.java`
- `com/spectrum/sdk/module/caching/room/device/LockSystemInfoDatabaseModel.java`
- `com/spectrum/commonsdk/interfaces/rest/common/EnvelopedListConverter.java`
- `z4/z.java`, method `n` (lock ID extraction)
- `sx/a.java` (OkHttp bridge defaults)
- `xb/nx.java`, methods `a` and `b` (token region selection)

The corresponding thin request call sites are `cs/b1.java` (firmware),
`xs/i.java` (update status), `cs/h1.java` (home feature support), and
`cs/n1.java` / `zr/l.java` (product/SKU). They pass the ID to the Retrofit
method without adding a body or query parameters.

## Additional action request formats (2026-12-02)

A second authorized USB pull of the installed Weiser 2.12.0-weiser (58) APK
matched the SHA-256 above. The findings below come from Retrofit declarations,
Kotlin serialization descriptors, and the named call sites, not an HTTP capture.
No app-private account/cache data or credentials were read, and no lock commands,
settings changes, or cleanup requests were sent. These findings establish the
app's formats, not acceptance by every account/model/firmware.

### PATCH bodies (archived, no diagnostic write actions)

The following fields describe the APK request models. The corresponding
experimental HA write actions were removed on 2026-12-03 because their live
behavior/effects were not established. These formats are retained for static
research only. All listed fields are required by their serializers.

| Retired diagnostic action | APK request body | Evidence and limits |
| --- | --- | --- |
| `set_double_tap_locking` | `{"doubletapstatus": "true"}` or `"false"` | `DoubleTapEnabledRequest` uses `BooleanType`, whose enum serializes as strings `"true"`, `"false"`, or `""`. No application caller was found in the decompiled source; neither that absence nor the declaration establishes live support. |
| `set_brightness` | `{"brightness": 1}` | Integer. `cs/c2.java` uses the lock-cloud `Brightness` enum: Dim=0, Normal=1, Bright=2. The separate `BrightnessLevel` enum (10/30/50) is not used by this cloud caller. |
| `set_secure_mode` | `{"securemode": "false"}` or `"true"` | String. `cs/o2.java` explicitly constructs the value with `String.valueOf(boolean)`. Device access effects remain unverified. |
| `set_automatic_update_settings` | `{"otauenabledmode": 1, "otauautostarttime": 3}` | Both integers. `nt/d.java` defines manual=0, automatic=1. `tp/v0.java` passes the selected 24-hour clock hour through `mt/m.java`, `xs/q.java`, and `xs/p.java`; timezone interpretation and live scheduling remain unverified. |
| `set_device_notifications` | `{"LockNotification": {...}, "UnlockNotification": {...}}` | Both fields are maps of case-sensitive strings to JSON booleans. Keep the full current maps. UI method names include Manual, Remote, Keypad, Fingerprint, and Auto; availability varies by model. |
| `set_cloud_attributes` | `firmwareversion` (string), `hardwarevariant` (integer) | `ThingAttributesRequest` contains exactly these firmware/hardware metadata fields; `zr/d0.java` passes them to the API. The exact source/meaning of the revision string was not established, so do not substitute `firmwarebundleversion` or fabricate values. |

The notification model's JSON shape has both preference maps directly at the
top level, without a `data` envelope/list. The static shape matches the provided
Halo Select preference read. No write was sent, and there is no diagnostic
notification-write action:

```json
{
  "LockNotification": {"Keypad": true, "Manual": false, "Remote": true},
  "UnlockNotification": {"Keypad": true, "Manual": false, "Remote": true}
}
```

### Name checking and read query parameters

`checkLockNameExistInHome` declares only `@Query("devicename") String`. It has no
home-ID parameter and no request body. The response model contains `data`, a list
of items with boolean `isdevicenamexists`, and `total`. A successful response and
its account/home scope still need live validation.

```yaml
action: kwikset.check_device_name
data:
  config_entry_id: YOUR_KWIKSET_CONFIG_ENTRY_ID
  query:
    devicename: Halo Select
```

Other GET declarations have these optional query parameters, with exact casing:

| Action | Parameters and app types |
| --- | --- |
| `get_in_app_notifications` | `top`, `startkey`, `filter`, `orderBy`: strings |
| Retired `get_home_history` / `get_home_history_v2` | `startkey`, `top`, `fromdate`, `toDate`, `filter`, `orderby`: strings |
| GDO log GET (excluded from HA actions) | `pageSize`, `recordId`: integers; recorded for the APK inventory only |

The home-history default wrappers pass null for omitted parameters. No in-app
notification caller/default values were found in the decompiled source. Date,
filter, ordering syntax, and server limits remain unverified. These routes use
bodyless GETs; adding a JSON body is not supported by their declarations.

The retained in-app notification action accepts its optional `query` object.
The diagnostic home-history actions and their query support have been removed.
Omitting the notification query or providing `{}` adds no parameters. Only name checking requires a nonempty query. For example, a
read-only pagination probe is:

```yaml
action: kwikset.get_in_app_notifications
data:
  config_entry_id: YOUR_KWIKSET_CONFIG_ENTRY_ID
  use_app_endpoint: true
  query:
    top: '10'
```

The user reported that this `top: '10'` probe also returned 403 on the app host.
It is not a fix for the rejection. In-app notifications still uses the HHI `UserRestInterface`
and shared authentication stack. The APK writes primary `Authorization` and
`AuthorizationSecondary`; the integration supplies primary authorization only.
Whether secondary authorization or other server requirements explain this
endpoint's rejection remains unresolved.

### Device logs are a GDO SDK route

The previously obfuscated `si/i.java` interface is created as the garage-door
history API in `vi/b.java`, alongside `DeviceRestApi` and `FirmwareRestApi` from
`gdosdk`. `mk/g.java` supplies `ServerEnvironment.getGdoCloudUrl()` and the GDO AWS
configuration. The production GDO base URL is
`https://66foq2lg28.execute-api.us-east-1.amazonaws.com/prod_v1/`, with the GDO
client's token manager and `GdoAuthInterceptor`.

Its GET declares `pageSize` and `recordId`; its DELETE has only the device-ID path
parameter. Both are bodyless. This route is not established as a source of Halo
Select lock logs. The experimental `get_device_logs` and `clear_device_logs`
actions were removed after this finding; the static inventory retains the
declarations so they are not mistaken for Halo routes again. No GDO routing,
account setup, credentials, or authorization flow has been added. The GDO client
distinction is a concrete mismatch with the earlier requests, not proof of the
exact server-side reason for their 403 responses.

### Cleanup request shapes

The history DELETE routes (`devices/{id}/history` and `/history_v2`), notification
DELETE routes (`users/me/inappnotifications` and `/{id}`), and GDO log DELETE route
have no body/query parameters in the inspected declarations. Notification deletion
uses the response field `notificationid` as its path identifier. They all have
`@NeedsAuth`. No deletion scope, reversibility, or successful live deletion was
validated by this inspection.

### Reported live read checks

For the user's Halo Select, legacy device metadata, the alternate home-device
list, device notification preferences, and per-lock history returned populated
200 responses. The alternate list groups records under `halo.haloDevices` and
`havasu.havDevices`. Per-lock history requested ten records and reported a total
of 1522; this total is separate from the requested page size. Both home-history
versions returned 200 with `data: []` and `total: 0`; that does not contradict the
populated device history or establish that home history is unsupported.

In-app notifications and device logs each returned 403 on both the integration's
default host and the app HHI host. Changing hosts alone did not resolve either.
Follow-up reports on 2026-12-03 confirmed empty 200 responses from both home
history versions on the app host with `top: '10'`, and continued 403 from in-app
notifications with the same limit. Name checking with `devicename` returned 400
on both hosts. None of these results establishes that a JSON body is needed.
The experimental diagnostic handler is now GET-only and uses a read-specific
error message; its generic write handling and warning were removed.

### Additional source references

All paths below are relative to the temporary JADX `sources/` directory:

- `com/spectrum/sdk/interfaces/rest/device/DeviceRestInterface.java`
- `com/spectrum/sdk/interfaces/rest/device/models/request/`:
  `DoubleTapEnabledRequest`, `SetBrightnessLevelRequest`,
  `SecureModeEnabledRequest`, `OtaSettingRequest`, `ThingAttributesRequest`, and
  each corresponding `$$serializer.java`
- `com/spectrum/commonsdk/interfaces/rest/common/BooleanType.java`
- `com/spectrum/commonsdk/service/lock/model/locks/Brightness.java`
- `com/spectrum/commonsdk/interfaces/rest/user/models/request/DeviceNotificationsRequest.java`
  and `DeviceNotificationsRequest$$serializer.java`
- `com/spectrum/commonsdk/interfaces/rest/user/UserRestInterface.java`
- `com/spectrum/commonsdk/interfaces/rest/user/models/response/InAppNotificationsResponse$$serializer.java`
- `com/spectrum/sdk/interfaces/rest/home/HomeRestInterface.java`
- `com/spectrum/sdk/interfaces/rest/history/HistoryRestInterface.java`
- `com/spectrum/halo/feature/lock/settings/notifications/NotificationsViewModel.java`
- `cs/c2.java`, `cs/o2.java`, `cs/y2.java`, `cs/s.java`, `xs/p.java`, `xs/q.java`,
  `mt/m.java`, `nt/d.java`, `tp/v0.java`, and `zr/d0.java`
- `si/i.java`, `vi/b.java`, `mk/g.java`,
  `com/spectrum/halo/core/ServerEnvironment.java`, and
  `com/spectrum/gdosdk/cloud/interceptor/GdoAuthInterceptor.java`

JADX reported errors in other methods during the full decompile. The declarations,
serializers, and straight-line call sites cited above were inspectable; an absent
caller in this output is therefore not proof that a route is unused at runtime.
Temporary APKs, generated Java, Java/JADX binaries, and Android tools remain local
inspection artifacts, not integration dependencies.


## Retired diagnostic actions (2026-12-03)

Removed all ten experimental PATCH/DELETE actions: `set_double_tap_locking`,
`set_brightness`, `set_secure_mode`, `set_automatic_update_settings`,
`set_device_notifications`, `set_cloud_attributes`, `clear_in_app_notification`,
`clear_in_app_notifications`, `clear_device_history`, and `clear_device_history_v2`.
The static payload fields do not establish safe live effects; the shapes above
are archival evidence, not available diagnostic write interfaces.

Also removed the redundant `get_device_history`, `get_home_history`, and
`get_home_history_v2` diagnostic actions and their paging/query controls.
Existing history sensors still use the coordinator/library per-lock history
fetch. Supported lock/settings controls, access-code programming, shared-user
management, and the existing firmware entity are separate workflows.

Five experimental bodyless GET actions remain: device notification preferences,
the in-app inbox, legacy device metadata, the alternate home-device list, and
name checking. The handler has no method selection, JSON payload, notification
identifier, or history-limit handling. It does not expose cleanup commands.
No settings changes or deletions were sent as part of this removal.
