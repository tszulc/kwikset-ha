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
