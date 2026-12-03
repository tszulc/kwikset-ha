# Weiser API investigation

The [static APK endpoint inventory](weiser-apk-endpoints.md) preserves the route
findings without retaining the APK, USB tools, or captured account traffic.
Halo read-only diagnostics and indexed CRC actions remain available. The
experimental setting/cleanup and device/home history actions were retired on
2026-12-03; existing history sensors still use normal per-lock polling. The
unrelated GDO log actions are excluded. Static findings remain documented.
The [diagnostic request formats](weiser-apk-request-formats.md) record the
2026-12-02 inspection of app headers, request bodies, query parameters, and
API-base differences, including the separate GDO log client.

## Confirmed behavior

- Indexed GET requests return an operation token, not the access-code record.
  The matching WebSocket `lockmqresponse` begins with that token. Attach a listener
  before requesting the data because the reply can arrive before the HTTP ACK.
- Slot, block-of-8, and block-of-64 replies use commands `1B`, `23`, and `21` and
  fields `accesscodebyindex`, `accesscodeeight`, and `accesscodesixtyfour`.
- Slot and block-of-8 URL indexes are uppercase hex; the app sends the block-of-64
  URL index as a decimal integer. Higher-index block-of-64 behavior is unverified.
- Overall and block checksums are opaque. Nonzero values and individual set bits
  do not establish occupied slots. A programming confirmation in the separate
  single-code CRC field is distinct from the overall checksum.
- Observed slot frames begin with command, payload length, and index bytes.
  Supported records have length values 4 or 5 in byte 5. The name follows the
  packed-code field, optionally after tag `01` with a four-byte opaque value,
  then tag `02`, a one-byte name length, and UTF-8 name bytes.
- Short slot frames ending in `FD` can echo zero or the requested index. They
  are reported as unavailable; the meaning of `FD` is not established.
- Discovery recognized all six app-created codes in a live Weiser test. This
  validates the observed layouts, not every firmware, schedule, or code length.

## Integration boundaries

Discovery validates observed slot names/occupancy independently of saved HA
programming metadata. Unavailable slots are excluded from the observed count
without deleting saved metadata. Unknown replies preserve previous observations;
unscanned slots remain last-known until refreshed. Confirmed programming actions
refresh the affected slot (or indexes 0–15 for unresolved automatic assignment).
Home shared users are separate from named keypad codes.

The cloud `GET devices/{id}/accesscode` returned HTTP 403 in testing. The app
declares create/edit/delete routes there, but a compatible list GET was not
established. Keep the diagnostic action for investigating other devices/accounts.

## Delete-message encoding

Read-only inspection of the APK identified in the endpoint inventory traced
`cs/b0.invokeSuspend` to the regular access-code deletion path:

```text
data = byteArrayOf(slot)
record = Tlv8Record(TxCommand.DeleteDeviceAccess, data)
message = Base64.encodeToString(record.toByteArray(), NO_WRAP)
DELETE devices/{id}/accesscode with {"message": message}
```

`TxCommand.DeleteDeviceAccess` has value `05`. `Tlv8Record.toByteArray` emits the
type byte, one-byte data length, then the data. For test slot 7 this is
`05 01 07` (Base64 `BQEH`). The separate fingerprint branch adds an extra data
byte; it is not used for keypad-code deletion.

The `aiokwikset==0.7.3` helper instead emits `05 07` (Base64 `BQc=`), missing the
TLV length byte. The integration now constructs the verified three-byte record
directly, retaining the existing authenticated request helper, confirmation,
and discovery flow. Payload tests cover slot boundaries and invalid values.
This format is verified against the APK and a successful live deletion: the lock
returned command `19`, confirmation completed, and the code disappeared from the
Weiser app. No lock commands were sent during static inspection.

## Live validation (2026-12-02)

The following results were reported for a Halo Select managed through Weiser.
They do not establish compatibility with every lock, firmware, schedule, or code
length.

| Flow | Observed result |
| --- | --- |
| Create | WebSocket command `11` confirmed automatic assignment to slot 7; discovery completed. |
| Edit | WebSocket command `15` confirmed; discovery completed and the updated PIN worked. |
| Delete | Corrected TLV8 message produced WebSocket command `19`; discovery completed and Weiser removed the code. |
| Reload | Count and slot observations persisted. |
| App-side changes | Discovery observed a disposable code appear and then disappear after app-side deletion. |
| Status GET | A create query returned message `030107`; an edit query returned an empty message. Earlier attempts returned HTTP 400. |

The create status message agrees with the programming acknowledgement: schedule
type `03`, enabled byte `01`, and slot `07`. An empty status message is not proof
of failure: the tested edit was confirmed over WebSocket and worked on the lock.
The cause of the intermittent HTTP 400 responses and any status-retention window
remain unresolved. Quote operation tokens to preserve leading zeroes. The status
action remains useful for diagnosis; programming confirmation uses token-matched
WebSocket success flags.

## Debugging and cleanup

Normal integration debug logs omit full WebSocket payloads and raw code frames.
For temporary capture, the separate `custom_components.kwikset.raw_payloads` logger
can be explicitly set to `debug`; inherited component debug logging is insufficient.
Set it back to `warning` after capturing. Raw logs may contain PINs and personal data.
Use the existing response-returning actions when raw data is needed, and redact
before sharing: hex can encode PINs and personal names. Diagnostics are not
removed just because discovery works.

Temporary APKs, traces, extraction scripts, Android tools, backup checkouts, and
investigation virtual environments are local artifacts, not runtime dependencies.
They can be deleted after validation and preservation of these findings.

On the phone, remove only the mitmproxy CA and WireGuard tunnel installed for
this investigation when no longer needed. Turn off USB debugging and revoke the
temporary computer authorization if it is no longer needed. These device-side
steps are separate from installing or merging the integration.

## Cleanup record (2026-12-01)

- Preserved all 142 static route declarations and the protocol findings above.
- Stopped the temporary ADB server and removed 72 inventoried paths under
  `/private/tmp`: APK/extraction files, traces, scripts, backup checkouts, tool
  downloads, virtual environments, and investigation caches.
- Removed the four local branches for merged PRs #8–#11. The active cleanup
  branch and `main` remain; remote branches were not deleted.
- Kept the final validation logs separately. The full suite passed with
  735 tests and 14 warnings; Mypy passed for the changed source modules.
- Verified action handlers, schemas, and constants match the base branch.
  Phone certificates, VPN tunnels, and debugging authorizations were not changed.

## Follow-up cleanup (2026-12-02)

- Removed 25 reviewed temporary paths: investigation test/lint logs, a backup
  checkout, and the disposable test virtual environment. APK/Android inspection
  tools had already been removed and the temporary ADB server stopped.
- Removed the local branches for merged PRs #12–#14. Remote branches, user-provided
  attachments, diagnostic actions, and regression tests remain untouched.
- Retained opt-in raw payload logging and its enable/disable documentation.
  No live HA logging settings or phone settings were changed by this cleanup.
- The last full automated run passed 759 tests with 14 warnings. This follow-up
  changes documentation only; tests were not rerun after removing the environment.

## Firmware investigation cleanup (2026-12-02)

- Recorded confirmed firmware-bundle retrieval and the no-update availability
  response in [request findings](weiser-apk-request-formats.md#live-no-update-validation-2026-12-02).
  Offered-version discovery, installation, and progress remain unvalidated;
  diagnostic actions and the work-in-progress entity are retained.
- Stopped the temporary ADB server. Removed and verified 29 reviewed temporary
  paths under `/private/tmp`: the installed APK copy, extracted sources, Android
  tools, JADX, Java runtime, test environment, investigation cache, test/lint logs,
  baseline source copies, temporary patches, and PR-description scratch file.
  The removed directories contained about 1.1 GB of files. These were not runtime
  dependencies. User attachments and the shared dependency cache were retained.
- Removed the inactive local branches for merged PRs #22 and #23 after checking
  their exact heads against the merged PRs. Remote branches, the unrelated
  validation-workflow branch, and other worktrees were retained.
- Preserved the latest validation summaries: full suite 866 passed with 21
  warnings; final affected suites 252 passed. Mypy and targeted formatting/lint
  checks passed before cleanup. These documentation-only changes were checked
  with `git diff --check`; tests were not rerun after removing the environment.
- HA logging levels could not be changed through the available connections.
  Run `logger.set_level` with `custom_components.kwikset.raw_payloads: warning`
  and `custom_components.kwikset: info` to finish runtime logging cleanup.
  Phone settings, certificates, VPN tunnels, and USB authorizations were unchanged.
