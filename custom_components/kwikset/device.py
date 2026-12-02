"""Kwikset device coordinator module.

DataUpdateCoordinator for Kwikset smart locks. Each device has its own
coordinator handling polling, token refresh, retry logic, and device actions.

Entities use coordinator methods/properties, never the API directly.

Quality Scale:
    Silver: parallel_updates (via platform modules), action_exceptions
    Gold: diagnostics support via data properties
    Platinum: strict_typing, async_dependency (aiokwikset)
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Awaitable
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from logging import DEBUG
from re import fullmatch
from typing import TYPE_CHECKING
from typing import Any
from typing import NoReturn
from typing import TypedDict
from typing import TypeVar

from aiohttp import ClientError
from aiohttp import ClientResponse
from aiohttp import ClientResponseError
from aiokwikset import API
from aiokwikset import AccessCodeResult  # type: ignore[attr-defined]
from aiokwikset import AccessCodeSchedule  # type: ignore[attr-defined]
from aiokwikset import MqttCommandType  # type: ignore[attr-defined]
from aiokwikset import parse_lock_mq_response  # type: ignore[attr-defined]
from aiokwikset import parse_single_access_code_crc  # type: ignore[attr-defined]
from aiokwikset.const import API_BASE_URL
from aiokwikset.errors import ConnectionError as KwiksetConnectionError
from aiokwikset.errors import RequestError
from aiokwikset.errors import TokenExpiredError
from aiokwikset.errors import Unauthenticated
from homeassistant.core import HomeAssistant
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .access_code_discovery import decode_access_code_slot
from .const import APP_API_BASE_URL
from .const import AUTH_CALL_TIMEOUT_SECONDS
from .const import DOMAIN
from .const import HISTORY_FETCH_TIMEOUT_SECONDS
from .const import HISTORY_MAX_RETRY_ATTEMPTS
from .const import LOGGER
from .const import MAX_RETRY_ATTEMPTS
from .const import RAW_PAYLOAD_LOGGER
from .const import RETRY_DELAY_SECONDS
from .const import WEBSOCKET_FIELD_DEVICE_STATUS

if TYPE_CHECKING:
    from . import KwiksetConfigEntry

# Type variable for generic API call return type
_T = TypeVar("_T")


class FirmwareUpdateStartUncertainError(HomeAssistantError):
    """The firmware request may have reached the server; do not resend it blindly."""


# API response keys (avoid magic strings throughout the code)
_KEY_DOOR_STATUS = "doorstatus"
_KEY_DOOR_POSITION = "doorposition"
_KEY_DOOR_SENSOR_ENABLED = "isdoorstatusenabled"
_KEY_BATTERY = "batterypercentage"
_KEY_MODEL = "modelnumber"
_KEY_SERIAL = "serialnumber"
_KEY_FIRMWARE = "firmwarebundleversion"
_KEY_LED = "ledstatus"
_KEY_AUDIO = "audiostatus"
_KEY_SECURE_SCREEN = "securescreenstatus"
_KEY_AUTOLOCK = "autolockstate"

# API response keys for access code fields
_KEY_ACCESS_CODE_CRC = "accesscodecrc"
_KEY_ACCESS_CODE_64 = "accesscodesixtyfour"
_KEY_ACCESS_CODE_8 = "accesscodeeight"
_KEY_ACCESS_CODE_BY_INDEX = "accesscodebyindex"
_KEY_LOCK_MQ_RESPONSE = "lockmqresponse"
_KEY_SINGLE_ACCESS_CODE_CRC = "singleAccessCodeCrc"


class AccessCodeEntry(TypedDict):
    """Metadata for a single access code slot."""

    slot: int
    name: str
    code: str
    schedule_type: str
    enabled: bool
    source: str
    created_at: str | None
    last_updated: str | None


class AccessCodeSlotData(TypedDict):
    """Raw slot occupancy data parsed from device info fields."""

    slot: int
    occupied: bool
    crc_token: str | None
    raw_data: str | None


class KwiksetDeviceData(TypedDict, total=False):
    """Type definition for coordinator data."""

    device_info: dict[str, Any]
    door_status: str
    door_position: str | None
    door_sensor_enabled: bool | None
    battery_percentage: int | None
    model_number: str
    serial_number: str
    firmware_version: str
    led_status: bool | None
    audio_status: bool | None
    secure_screen_status: bool | None
    autolock_status: bool | None
    history_events: list[dict[str, Any]]


class KwiksetDeviceDataUpdateCoordinator(DataUpdateCoordinator[KwiksetDeviceData]):
    """Coordinator for a single Kwikset device.

    Centralizes API communication and retry logic.
    Entities use coordinator methods/properties, never the API directly.

    Token refresh is now handled automatically by the aiokwikset library
    via the token_update_callback passed during API initialization.
    """

    config_entry: KwiksetConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        api_client: API,
        device_id: str,
        device_name: str,
        update_interval: int,
        *,
        config_entry: KwiksetConfigEntry,
        access_code_store: Store | None = None,
        access_code_data: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            name=f"{DOMAIN}-{device_id}",
            update_interval=timedelta(seconds=update_interval),
            config_entry=config_entry,
        )
        self.api_client = api_client
        self.device_id = device_id
        self._device_name = device_name
        self._device_info: dict[str, Any] = {}
        self._firmware_target_version: str | None = None
        self._firmware_target_installed_version: str | None = None
        self._firmware_offer_available: bool | None = None
        self._last_history_events: list[dict[str, Any]] = []
        self._history_failure_count: int = 0

        # Access code tracking
        self._access_code_store: Store | None = access_code_store
        self._access_code_store_data: dict[str, dict[str, Any]] = (
            access_code_data if access_code_data is not None else {}
        )
        self._device_reported_slots: dict[int, AccessCodeSlotData] = {}
        self._first_refresh_done: bool = False
        self._preserve_door_status: bool = False
        self._access_code_reply_listeners: set[Callable[[dict[str, Any]], None]] = set()

    # -------------------------------------------------------------------------
    # API Call Wrapper
    # -------------------------------------------------------------------------

    async def _api_call_with_retry(
        self,
        api_call: Callable[..., Awaitable[_T]],
        *args: Any,
        reauth_on_failure: bool = True,
        retry_bad_request: bool = True,
        **kwargs: Any,
    ) -> _T:
        """Execute API call with retry logic.

        Token refresh is handled automatically by the aiokwikset library.
        """
        last_error: Exception | None = None
        relogin_attempted = False

        for attempt in range(MAX_RETRY_ATTEMPTS):
            try:
                async with asyncio.timeout(AUTH_CALL_TIMEOUT_SECONDS):
                    return await api_call(*args, **kwargs)
            except TokenExpiredError as err:
                # Try one in-place re-login using a stored password before
                # forcing the user through the reauth flow (issue #122).
                if not relogin_attempted:
                    relogin_attempted = True
                    # Local import avoids a circular import at module load.
                    from . import async_relogin_with_stored_password  # noqa: PLC0415

                    if await async_relogin_with_stored_password(
                        self.hass, self.config_entry, self.api_client
                    ):
                        continue
                if not reauth_on_failure:
                    raise
                self._raise_auth_failed(err)
            except Unauthenticated as err:
                if not reauth_on_failure:
                    raise
                self._raise_auth_failed(err)
            except TimeoutError as err:
                # Treat as transient: retry, then escalate to UpdateFailed via
                # HomeAssistantError mapping below.
                last_error = err
                if attempt < MAX_RETRY_ATTEMPTS - 1:
                    LOGGER.debug(
                        "API call timed out after %ss (attempt %d/%d)",
                        AUTH_CALL_TIMEOUT_SECONDS,
                        attempt + 1,
                        MAX_RETRY_ATTEMPTS,
                    )
                    await asyncio.sleep(RETRY_DELAY_SECONDS)
            except (RequestError, KwiksetConnectionError) as err:
                if (
                    not retry_bad_request
                    and isinstance(err.__cause__, ClientResponseError)
                    and err.__cause__.status == 400
                ):
                    raise
                last_error = err
                if attempt < MAX_RETRY_ATTEMPTS - 1:
                    LOGGER.debug(
                        "API call failed (attempt %d/%d): %s",
                        attempt + 1,
                        MAX_RETRY_ATTEMPTS,
                        err,
                    )
                    await asyncio.sleep(RETRY_DELAY_SECONDS)

        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="api_error",
        ) from last_error

    def _raise_auth_failed(self, err: Exception) -> NoReturn:
        """Raise ConfigEntryAuthFailed and create a repair issue."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"auth_expired_{self.config_entry.entry_id}",
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key="auth_expired",
            translation_placeholders={"entry_title": self.config_entry.title},
        )
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN,
            translation_key="auth_failed",
        ) from err

    # -------------------------------------------------------------------------
    # Coordinator Lifecycle
    # -------------------------------------------------------------------------

    async def _async_setup(self) -> None:
        """Prepare coordinator for first data fetch.

        Device info is loaded by _async_update_data() on the first refresh,
        so no separate API call is needed here. This eliminates a redundant
        network round trip during startup.
        """

    async def _async_fetch_history(self) -> list[dict[str, Any]]:
        """Fetch device history with retry logic.

        History is supplemental diagnostic data; failures must not stall the
        coordinator update.  The Kwikset history_v4 endpoint can be slow or
        return 504, so we retry a couple of times with a short delay and fall
        back to previously cached events on persistent failure.

        Returns:
            List of history event dicts, or cached events on failure.

        """
        history_events = self._last_history_events
        history_fetched = False

        for attempt in range(HISTORY_MAX_RETRY_ATTEMPTS):
            try:
                history_response = await asyncio.wait_for(
                    self.api_client.device.get_device_history(  # type: ignore[union-attr]
                        self.device_id,
                        top=10,
                    ),
                    timeout=HISTORY_FETCH_TIMEOUT_SECONDS,
                )
                if history_response and isinstance(history_response.get("data"), list):
                    history_events = history_response["data"]
                    self._last_history_events = history_events
                    history_fetched = True
                    break
                # Response present but unexpected shape — log and retry
                LOGGER.debug(
                    "History response for %s had unexpected format "
                    "(attempt %d/%d): keys=%s",
                    self.device_id,
                    attempt + 1,
                    HISTORY_MAX_RETRY_ATTEMPTS,
                    list(history_response.keys()) if history_response else None,
                )
            except TimeoutError:
                LOGGER.debug(
                    "History fetch timed out for %s (attempt %d/%d)",
                    self.device_id,
                    attempt + 1,
                    HISTORY_MAX_RETRY_ATTEMPTS,
                )
            except (RequestError, KwiksetConnectionError) as err:
                LOGGER.debug(
                    "History fetch failed for %s (attempt %d/%d): %s",
                    self.device_id,
                    attempt + 1,
                    HISTORY_MAX_RETRY_ATTEMPTS,
                    err,
                )
            except Exception:
                LOGGER.debug(
                    "Unexpected error fetching history for %s (attempt %d/%d)",
                    self.device_id,
                    attempt + 1,
                    HISTORY_MAX_RETRY_ATTEMPTS,
                    exc_info=True,
                )

            # Short delay before retry (skip delay on last attempt)
            if attempt < HISTORY_MAX_RETRY_ATTEMPTS - 1:
                await asyncio.sleep(RETRY_DELAY_SECONDS)

        # Graduated logging: warn once on first failure, info on recovery
        if history_fetched:
            if self._history_failure_count > 0:
                LOGGER.info(
                    "History fetch recovered for %s after %d poll(s) without data",
                    self.device_id,
                    self._history_failure_count,
                )
            self._history_failure_count = 0
        else:
            self._history_failure_count += 1
            if self._history_failure_count == 1:
                LOGGER.warning(
                    "History fetch failed for %s — event sensors will show "
                    "unavailable until history data can be retrieved",
                    self.device_id,
                )
            elif self._history_failure_count % 10 == 0:
                LOGGER.warning(
                    "History fetch has failed %d consecutive times for %s",
                    self._history_failure_count,
                    self.device_id,
                )

        return history_events

    async def _async_update_data(self) -> KwiksetDeviceData:
        """Fetch current device state."""
        assert self.api_client.device is not None  # Set after authentication

        # On the very first refresh (during async_setup_entry) skip the
        # history fetch so we don't block HA startup with 30-second
        # timeouts.  History will be fetched on the next poll cycle.
        if not self._first_refresh_done:
            self._first_refresh_done = True
            result = await self._api_call_with_retry(
                self.api_client.device.get_device_info,
                self.device_id,
            )
            history_events: list[dict[str, Any]] = []
        else:
            # Fetch device info and history concurrently to reduce
            # update time.  History is supplemental; its failure is
            # handled inside _async_fetch_history.
            result, history_events = await asyncio.gather(
                self._api_call_with_retry(
                    self.api_client.device.get_device_info,
                    self.device_id,
                ),
                self._async_fetch_history(),
            )
        info = result if result is not None else {}
        self._device_info = info
        self._firmware_offer_available = None
        if self.firmware_update_available is not True:
            self._firmware_target_version = None
            self._firmware_target_installed_version = None
        if self.firmware_update_available is True:
            try:
                # Optional metadata must not hold up the lock's normal state refresh.
                async with asyncio.timeout(5):
                    await self.get_firmware_update_availability()
            except Exception:
                LOGGER.debug(
                    "Firmware target lookup unavailable; retaining device-info state"
                )

        # Parse access code slot data from device info
        self._device_reported_slots = self._discover_device_slots(info)

        # Determine door_status from API response
        door_status = info.get(_KEY_DOOR_STATUS, "Unknown")

        # If a WebSocket event just provided an authoritative door_status,
        # preserve it instead of using potentially stale REST API data.
        if self._preserve_door_status:
            if self.data:
                preserved_status = self.data.get("door_status", door_status)
                LOGGER.debug(
                    "Preserving WebSocket-provided door_status=%s for %s "
                    "(REST API returned %s)",
                    preserved_status,
                    self.device_id,
                    door_status,
                )
                door_status = preserved_status
            # Always clear the flag after one use, even if no data to preserve
            self._preserve_door_status = False

        return KwiksetDeviceData(
            device_info=info,
            door_status=door_status,
            door_position=info.get(_KEY_DOOR_POSITION),
            door_sensor_enabled=self._parse_bool(info.get(_KEY_DOOR_SENSOR_ENABLED)),
            battery_percentage=info.get(_KEY_BATTERY),
            model_number=info.get(_KEY_MODEL, "Unknown"),
            serial_number=info.get(_KEY_SERIAL, "Unknown"),
            firmware_version=info.get(_KEY_FIRMWARE, "Unknown"),
            led_status=self._parse_bool(info.get(_KEY_LED)),
            audio_status=self._parse_bool(info.get(_KEY_AUDIO)),
            secure_screen_status=self._parse_bool(info.get(_KEY_SECURE_SCREEN)),
            autolock_status=self._parse_bool(info.get(_KEY_AUTOLOCK)),
            history_events=history_events,
        )

    @staticmethod
    def _parse_bool(value: Any) -> bool | None:
        """Parse boolean from API response (handles string 'true'/'false')."""
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        return str(value).lower() in ("true", "1", "yes", "on")

    # -------------------------------------------------------------------------
    # Real-Time Event Handling
    # -------------------------------------------------------------------------

    @callback
    def handle_realtime_event(self, event_data: dict[str, Any]) -> None:  # noqa: PLR0912
        """Handle a real-time websocket event and update coordinator data.

        Merges the event data into the current coordinator data and
        triggers entity updates via async_set_updated_data().

        Only updates fields that are present in the event data, preserving
        existing values for fields not included in the event.

        Args:
            event_data: Raw event data from the websocket callback.

        """
        for listener in tuple(self._access_code_reply_listeners):
            listener(event_data)

        if not self.data:
            LOGGER.debug(
                "Ignoring real-time event for %s \u2014 no initial data yet",
                self.device_id,
            )
            return

        # Start with current data
        updated = dict(self.data)
        original_door_status = self.data.get("door_status")

        # Map event fields to coordinator data fields.
        # Only update fields that are present AND non-None in the event,
        # since the websocket sends None for unchanged fields.
        door_status = event_data.get(_KEY_DOOR_STATUS)
        if door_status is not None:
            updated["door_status"] = door_status

        door_position = event_data.get(_KEY_DOOR_POSITION)
        if door_position is not None:
            updated["door_position"] = door_position

        door_sensor_enabled = event_data.get(_KEY_DOOR_SENSOR_ENABLED)
        if door_sensor_enabled is not None:
            updated["door_sensor_enabled"] = self._parse_bool(door_sensor_enabled)

        battery = event_data.get(_KEY_BATTERY)
        if battery is not None:
            updated["battery_percentage"] = battery

        led = event_data.get(_KEY_LED)
        if led is not None:
            updated["led_status"] = self._parse_bool(led)

        audio = event_data.get(_KEY_AUDIO)
        if audio is not None:
            updated["audio_status"] = self._parse_bool(audio)

        secure_screen = event_data.get(_KEY_SECURE_SCREEN)
        if secure_screen is not None:
            updated["secure_screen_status"] = self._parse_bool(secure_screen)

        autolock = event_data.get(_KEY_AUTOLOCK)
        if autolock is not None:
            updated["autolock_status"] = self._parse_bool(autolock)

        # Also check for the websocket-specific device status key
        device_status = event_data.get(WEBSOCKET_FIELD_DEVICE_STATUS)
        if device_status is not None:
            updated["door_status"] = device_status

        # Detect whether door status changed so we can request a history
        # refresh from the REST API.  The websocket does not carry event
        # history, so the only reliable source for the Event entity and
        # the Last Lock Event sensor is the history_v4 REST endpoint.
        new_door_status = updated.get("door_status")
        door_status_changed = (
            new_door_status is not None and new_door_status != original_door_status
        )

        # Process access code operation responses
        mq_response_raw = event_data.get(_KEY_LOCK_MQ_RESPONSE)
        if mq_response_raw and event_data.get("issyncsuccess") is not False:
            self._handle_lock_mq_response(mq_response_raw)

        single_crc_raw = event_data.get(_KEY_SINGLE_ACCESS_CODE_CRC)
        if single_crc_raw and event_data.get("issyncsuccess") is not False:
            self._handle_single_access_code_crc(single_crc_raw)

        # Diagnostic CRC replies are not slot snapshots. Merge only structured data.
        self._device_reported_slots.update(self._discover_device_slots(event_data))

        LOGGER.debug(
            "Applying real-time update for %s: door_status=%s",
            self.device_id,
            updated.get("door_status"),
        )

        self.async_set_updated_data(KwiksetDeviceData(**updated))  # type: ignore[typeddict-item]

        # After pushing the immediate state update to entities (lock, switches,
        # battery), schedule a coordinator refresh to fetch real event history
        # from the REST API.  This gives the Event entity and Last Lock Event
        # sensor authoritative data with proper IDs, users, and timestamps.
        if door_status_changed:
            LOGGER.debug(
                "Door status changed for %s (%s → %s) — requesting history refresh",
                self.device_id,
                original_door_status,
                new_door_status,
            )
            self._preserve_door_status = True  # Protect against stale REST data
            self.hass.async_create_task(self.async_request_refresh(), eager_start=False)

    # -------------------------------------------------------------------------
    # Device Properties (for entity.py device_info)
    # -------------------------------------------------------------------------

    def _get_value(self, data_key: str, raw_key: str, default: str = "Unknown") -> Any:
        """Get value from coordinator data or fallback to raw device info."""
        if self.data:
            return self.data.get(data_key, default)
        return self._device_info.get(raw_key, default)

    @property
    def device_name(self) -> str:
        """Return device name."""
        return self._device_name

    @property
    def manufacturer(self) -> str:
        """Return manufacturer (always Kwikset)."""
        return "Kwikset"

    @property
    def supports_door_sensor(self) -> bool:
        """Identify locks reporting door position or an enabled door sensor."""
        return bool(
            self.data
            and (
                self.data.get("door_position") is not None
                or self.data.get("door_sensor_enabled") is True
            )
        )

    @property
    def door_open(self) -> bool | None:
        """Return physical door position, independent of the deadbolt state."""
        if not self.data or self.data.get("door_sensor_enabled") is False:
            return None
        position = self.data.get("door_position")
        if not isinstance(position, str):
            return None
        return {"opened": True, "closed": False}.get(position.casefold())

    @property
    def model(self) -> str:
        """Return device model."""
        return self._get_value("model_number", _KEY_MODEL)

    @property
    def battery_percentage(self) -> int | None:
        """Return battery percentage."""
        if self.data:
            return self.data.get("battery_percentage")
        return self._device_info.get(_KEY_BATTERY)

    @property
    def firmware_version(self) -> str:
        """Return firmware version."""
        return self._get_value("firmware_version", _KEY_FIRMWARE)

    @property
    def sku(self) -> str | None:
        """Read the product SKU without the separate cloud catalog lookup."""
        value = self._device_info.get("sku")
        return (
            value
            if isinstance(value, str) and value and value.lower() != "null"
            else None
        )

    @property
    def firmware_update_available(self) -> bool | None:
        """Report the vendor's availability flag, preserving unknown values."""
        value = self._device_info.get("firmwareupdateavailable")
        available = {"true": True, "false": False, "1": True, "0": False}.get(
            str(value).lower()
        )
        return (
            False
            if available is True and self._firmware_offer_available is False
            else available
        )

    @property
    def firmware_target_version(self) -> str | None:
        """Return a validated target tied to the current installed firmware."""
        if self._firmware_target_installed_version != self._device_info.get(
            _KEY_FIRMWARE
        ):
            return None
        return self._firmware_target_version

    def _capture_firmware_target(self, value: Any) -> None:
        """Accept a version value, never a URL or an unvalidated status label."""
        if isinstance(value, str) and fullmatch(
            r"[0-9A-Fa-f]+(?:\.[0-9A-Fa-f]+)+", value
        ):
            self._firmware_target_version = value
            self._firmware_target_installed_version = self._device_info.get(
                _KEY_FIRMWARE
            )

    @property
    def serial_number(self) -> str:
        """Return serial number."""
        return self._get_value("serial_number", _KEY_SERIAL)

    @property
    def status(self) -> str:
        """Return lock status (Locked/Unlocked/Jammed/Unknown)."""
        return self._get_value("door_status", _KEY_DOOR_STATUS)

    @property
    def led_status(self) -> bool | None:
        """Return LED status."""
        if self.data:
            return self.data.get("led_status")
        return self._parse_bool(self._device_info.get(_KEY_LED))

    @property
    def audio_status(self) -> bool | None:
        """Return audio status."""
        if self.data:
            return self.data.get("audio_status")
        return self._parse_bool(self._device_info.get(_KEY_AUDIO))

    @property
    def secure_screen_status(self) -> bool | None:
        """Return secure screen status."""
        if self.data:
            return self.data.get("secure_screen_status")
        return self._parse_bool(self._device_info.get(_KEY_SECURE_SCREEN))

    @property
    def autolock_status(self) -> bool | None:
        """Return autolock status."""
        if self.data:
            return self.data.get("autolock_status")
        return self._parse_bool(self._device_info.get(_KEY_AUTOLOCK))

    # -------------------------------------------------------------------------
    # History Properties (for history sensor entity)
    # -------------------------------------------------------------------------

    @property
    def history_events(self) -> list[dict[str, Any]]:
        """Return the list of recent history events."""
        if self.data:
            return self.data.get("history_events", [])
        return []

    @property
    def last_event(self) -> str | None:
        """Return the last event description (e.g., 'Locked', 'Unlocked')."""
        events = self.history_events
        if events:
            return events[0].get("event")
        return None

    @property
    def last_event_user(self) -> str | None:
        """Return the user who triggered the last event."""
        events = self.history_events
        if events:
            return events[0].get("user")
        return None

    @property
    def last_event_type(self) -> str | None:
        """Return the type of the last event."""
        events = self.history_events
        if events:
            return events[0].get("eventtype")
        return None

    @property
    def last_event_timestamp(self) -> int | None:
        """Return the unix timestamp of the last event."""
        events = self.history_events
        if events:
            return events[0].get("timestamp")
        return None

    @property
    def last_event_category(self) -> str | None:
        """Return the category of the last event."""
        events = self.history_events
        if events:
            return events[0].get("eventcategory")
        return None

    @property
    def total_events(self) -> int:
        """Return the total number of fetched history events."""
        return len(self.history_events)

    # -------------------------------------------------------------------------
    # Access Code Properties
    # -------------------------------------------------------------------------

    @property
    def access_codes(self) -> dict[int, AccessCodeEntry]:
        """Return merged access code entries (stored metadata + reported slots).

        HA-managed entries are authoritative for their slots. Device-reported
        slots that don't have HA metadata are returned with source="device".
        """
        merged: dict[int, AccessCodeEntry] = {}

        # Start with device-reported slots (source="device")
        for slot_idx, slot_data in self._device_reported_slots.items():
            if slot_data["occupied"]:
                merged[slot_idx] = AccessCodeEntry(
                    slot=slot_idx,
                    name="",
                    code="",
                    schedule_type="unknown",
                    enabled=True,
                    source="device",
                    created_at=None,
                    last_updated=None,
                )

        # Overlay persisted metadata; discovery never replaces HA-managed entries.
        device_store = self._access_code_store_data.get(self.device_id, {})
        for slot_str, entry_data in device_store.items():
            try:
                slot_idx = int(slot_str)
                merged[slot_idx] = AccessCodeEntry(
                    slot=entry_data.get("slot", slot_idx),
                    name=entry_data.get("name", ""),
                    code=entry_data.get("code", ""),
                    schedule_type=entry_data.get("schedule_type", "unknown"),
                    enabled=entry_data.get("enabled", True),
                    source=entry_data.get("source", "ha"),
                    created_at=entry_data.get("created_at"),
                    last_updated=entry_data.get("last_updated"),
                )
            except (ValueError, TypeError):
                continue

        return merged

    @property
    def occupied_slots(self) -> list[int]:
        """Return sorted list of occupied slot indices."""
        return sorted(self.access_codes.keys())

    @property
    def total_access_codes(self) -> int:
        """Return total number of known occupied access code slots."""
        return len(self.access_codes)

    @property
    def discovered_access_codes(self) -> dict[int, AccessCodeEntry]:
        """Return observed slots separately from saved HA programming metadata."""
        store = self._access_code_store_data.get(self.device_id, {})
        snapshot = store.get("__discovery")
        if snapshot is None:
            # Older versions persisted only confirmed device-sourced entries.
            return {
                int(key): self.access_codes[int(key)]
                for key, value in store.items()
                if key.isdecimal() and value.get("source") == "device"
            }
        observed: dict[int, AccessCodeEntry] = {}
        for key, name in snapshot["slots"].items():
            index = int(key)
            entry = self.access_codes.get(index)
            if entry is not None:
                observed[index] = {**entry, "name": name, "code": ""}
        return observed

    @property
    def discovered_access_code_count(self) -> int | None:
        """Return discovery-backed count, unknown until there is device evidence."""
        store = self._access_code_store_data.get(self.device_id, {})
        if "__discovery" not in store and not self.discovered_access_codes:
            return None
        return len(self.discovered_access_codes)

    # -------------------------------------------------------------------------
    # Home User Properties
    # -------------------------------------------------------------------------

    @property
    def home_user_count(self) -> int:
        """Return the number of shared users in the home."""
        if (
            hasattr(self.config_entry, "runtime_data")
            and self.config_entry.runtime_data is not None
        ):
            return len(self.config_entry.runtime_data.home_users)
        return 0

    @property
    def home_users(self) -> list[dict[str, Any]]:
        """Return the list of shared home users."""
        if (
            hasattr(self.config_entry, "runtime_data")
            and self.config_entry.runtime_data is not None
        ):
            return self.config_entry.runtime_data.home_users
        return []

    # -------------------------------------------------------------------------
    # Access Code Slot Parsing
    # -------------------------------------------------------------------------

    def _parse_access_code_by_index(self, raw: Any) -> dict[int, AccessCodeSlotData]:
        """Parse legacy structured slot data; binary replies use explicit discovery."""
        if not raw:
            return {}
        if isinstance(raw, str):
            raw = raw.strip()
            if not raw.startswith(("{", "[")):
                return {}
            try:
                raw = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                LOGGER.debug(
                    "Unsupported structured accesscodebyindex data for %s",
                    self.device_id,
                )
                return {}
        if isinstance(raw, dict):
            return self._parse_abi_dict(raw)
        if isinstance(raw, list):
            return self._parse_abi_list(raw)
        return {}

    def _parse_abi_dict(self, data: dict) -> dict[int, AccessCodeSlotData]:
        """Parse accesscodebyindex when it's a dict keyed by slot index."""
        slots: dict[int, AccessCodeSlotData] = {}
        for key, value in data.items():
            try:
                slot_idx = int(key)
                occupied = bool(value)
                slots[slot_idx] = AccessCodeSlotData(
                    slot=slot_idx,
                    occupied=occupied,
                    crc_token=None,
                    raw_data=str(value)[:100],
                )
            except (ValueError, TypeError):
                continue
        return slots

    def _parse_abi_list(self, data: list) -> dict[int, AccessCodeSlotData]:
        """Parse accesscodebyindex when it's a list indexed by slot."""
        slots: dict[int, AccessCodeSlotData] = {}
        for idx, value in enumerate(data):
            if value:
                slots[idx] = AccessCodeSlotData(
                    slot=idx,
                    occupied=True,
                    crc_token=None,
                    raw_data=str(value)[:100],
                )
        return slots

    def _discover_device_slots(
        self, info: dict[str, Any]
    ) -> dict[int, AccessCodeSlotData]:
        """Read structured slot data without interpreting opaque checksums."""
        slots = self._parse_access_code_by_index(info.get(_KEY_ACCESS_CODE_BY_INDEX))

        if slots:
            LOGGER.debug(
                "Discovered %d occupied slot(s) for %s from device data: %s",
                len(slots),
                self.device_id,
                sorted(slots.keys()),
            )

        return slots

    # -------------------------------------------------------------------------
    # Access Code Websocket Handlers
    # -------------------------------------------------------------------------

    def _handle_lock_mq_response(self, raw: Any) -> None:
        """Process lockmqresponse field from websocket event."""
        if not raw:
            return
        if (
            isinstance(raw, str)
            and raw.count(",") == 2
            and raw.rsplit(",", 1)[1].strip().upper() in {"1B", "21", "23"}
        ):
            # Diagnostic commands are handled by token-correlated capture listeners.
            return

        try:
            parsed = parse_lock_mq_response(raw)
        except Exception:
            LOGGER.debug(
                "Unrecognized lock response format for %s",
                self.device_id,
            )
            return

        LOGGER.debug(
            "Lock MQ response for %s: command=%s slot=%s enabled=%s",
            self.device_id,
            parsed.command,
            parsed.slot_index,
            parsed.enabled,
        )

        if parsed.command == MqttCommandType.SET_ACCESS_CODE:
            if parsed.slot_index is not None:
                self._device_reported_slots[parsed.slot_index] = AccessCodeSlotData(
                    slot=parsed.slot_index,
                    occupied=True,
                    crc_token=None,
                    raw_data=str(raw),
                )
        elif parsed.command == MqttCommandType.DELETE_ACCESS_CODE:
            if parsed.slot_index is not None:
                self._device_reported_slots.pop(parsed.slot_index, None)
        elif (
            parsed.command == MqttCommandType.EDIT_ACCESS_CODE
            and parsed.slot_index is not None
        ):
            self._device_reported_slots[parsed.slot_index] = AccessCodeSlotData(
                slot=parsed.slot_index,
                occupied=True,
                crc_token=None,
                raw_data=str(raw),
            )

    def _handle_single_access_code_crc(self, raw: Any) -> None:
        """Process singleAccessCodeCrc field — slot assignment confirmation."""
        if not raw:
            return

        try:
            parsed = parse_single_access_code_crc(raw)
        except Exception:
            LOGGER.debug(
                "Could not parse singleAccessCodeCrc for %s",
                self.device_id,
            )
            return

        LOGGER.debug(
            "Single access code CRC for %s: slot=%s",
            self.device_id,
            parsed.slot_index,
        )

        if parsed.slot_index is not None:
            self._device_reported_slots[parsed.slot_index] = AccessCodeSlotData(
                slot=parsed.slot_index,
                occupied=True,
                crc_token=parsed.crc_token,
                raw_data=str(raw),
            )

    # -------------------------------------------------------------------------
    # Access Code Store Mutations
    # -------------------------------------------------------------------------

    def get_tracked_code(self, slot: int) -> AccessCodeEntry | None:
        """Retrieve stored metadata for a tracked access code slot.

        Returns None if the slot is not tracked or has no HA-managed data.
        """
        device_store = self._access_code_store_data.get(self.device_id, {})
        entry = device_store.get(str(slot))
        if entry and entry.get("source") == "ha":
            return AccessCodeEntry(
                slot=entry["slot"],
                name=entry.get("name", ""),
                code=entry.get("code", ""),
                schedule_type=entry.get("schedule_type", "all_day"),
                enabled=entry.get("enabled", True),
                source=entry["source"],
                created_at=entry.get("created_at"),
                last_updated=entry.get("last_updated"),
            )
        return None

    async def async_track_access_code(
        self,
        slot: int,
        name: str,
        code: str,
        schedule_type: str,
        enabled: bool = True,
    ) -> None:
        """Track an HA-managed access code in persistent store."""
        now = datetime.now(tz=UTC).isoformat()
        device_store = self._access_code_store_data.setdefault(self.device_id, {})

        existing = device_store.get(str(slot))
        created_at = existing.get("created_at", now) if existing else now

        device_store[str(slot)] = {
            "slot": slot,
            "name": name,
            "code": code,
            "schedule_type": schedule_type,
            "enabled": enabled,
            "source": "ha",
            "created_at": created_at,
            "last_updated": now,
        }

        await self._async_save_store()

    async def async_update_access_code_enabled(self, slot: int, enabled: bool) -> None:
        """Update enabled status for an existing tracked code."""
        device_store = self._access_code_store_data.get(self.device_id, {})
        entry = device_store.get(str(slot))
        if entry:
            entry["enabled"] = enabled
            entry["last_updated"] = datetime.now(tz=UTC).isoformat()
            await self._async_save_store()
        else:
            LOGGER.debug(
                "Cannot update enabled status for untracked slot %d on %s",
                slot,
                self.device_id,
            )

    async def async_remove_access_code(self, slot: int) -> None:
        """Remove a tracked access code from persistent store."""
        device_store = self._access_code_store_data.get(self.device_id, {})
        snapshot = device_store.get("__discovery")
        changed = False
        if snapshot is not None:
            changed = snapshot["slots"].pop(str(slot), None) is not None
        if device_store.pop(str(slot), None) is not None or changed:
            await self._async_save_store()
        self._device_reported_slots.pop(slot, None)
        self.async_update_listeners()

    async def async_remove_all_access_codes(self) -> None:
        """Remove all tracked access codes for this device."""
        if self._access_code_store_data.pop(self.device_id, None) is not None:
            await self._async_save_store()

    async def _async_save_store(self) -> None:
        """Persist access code metadata to disk."""
        if self._access_code_store is not None:
            await self._access_code_store.async_save(self._access_code_store_data)

    # -------------------------------------------------------------------------
    # Device Actions (called by entity platforms)
    # -------------------------------------------------------------------------

    async def _get_user_info(self) -> dict[str, Any]:
        """Get user info required for lock/unlock commands."""
        assert self.api_client.user is not None  # Set after authentication
        result = await self._api_call_with_retry(self.api_client.user.get_info)
        return result if result is not None else {}

    async def lock(self) -> None:
        """Lock the device."""
        assert self.api_client.device is not None  # Set after authentication
        user_info = await self._get_user_info()
        await self._api_call_with_retry(
            self.api_client.device.lock_device,
            self._device_info,
            user_info,
        )
        LOGGER.debug("Lock command sent for %s", self.device_id)
        await self.async_request_refresh()

    async def unlock(self) -> None:
        """Unlock the device."""
        assert self.api_client.device is not None  # Set after authentication
        user_info = await self._get_user_info()
        await self._api_call_with_retry(
            self.api_client.device.unlock_device,
            self._device_info,
            user_info,
        )
        LOGGER.debug("Unlock command sent for %s", self.device_id)
        await self.async_request_refresh()

    async def set_led(self, enabled: bool) -> None:
        """Set LED status using convenience method."""
        assert self.api_client.device is not None  # Set after authentication
        await self._api_call_with_retry(
            self.api_client.device.set_led_enabled,
            self._device_info,
            enabled,
        )
        LOGGER.debug("LED set to %s for %s", enabled, self.device_id)
        await self.async_request_refresh()

    async def set_audio(self, enabled: bool) -> None:
        """Set audio status using convenience method."""
        assert self.api_client.device is not None  # Set after authentication
        await self._api_call_with_retry(
            self.api_client.device.set_audio_enabled,
            self._device_info,
            enabled,
        )
        LOGGER.debug("Audio set to %s for %s", enabled, self.device_id)
        await self.async_request_refresh()

    async def set_secure_screen(self, enabled: bool) -> None:
        """Set secure screen status using convenience method."""
        assert self.api_client.device is not None  # Set after authentication
        await self._api_call_with_retry(
            self.api_client.device.set_secure_screen_enabled,
            self._device_info,
            enabled,
        )
        LOGGER.debug("Secure screen set to %s for %s", enabled, self.device_id)
        await self.async_request_refresh()

    async def set_autolock(self, enabled: bool, delay: int | None = None) -> None:
        """Set autolock status using convenience method.

        Args:
            enabled: Whether auto-lock should be on.
            delay: Optional delay in seconds; must be one of
                ``AUTOLOCK_DELAY_VALID``. Ignored when ``enabled`` is False
                (the lock receives a 0-second delay). When omitted, the
                upstream library applies its default (30s).

        """
        assert self.api_client.device is not None  # Set after authentication
        await self._api_call_with_retry(
            self.api_client.device.set_autolock_enabled,
            self._device_info,
            enabled,
            delay,
        )
        LOGGER.debug(
            "Autolock set to %s (delay=%s) for %s", enabled, delay, self.device_id
        )
        await self.async_request_refresh()

    # -------------------------------------------------------------------------
    # Access Code Actions
    # -------------------------------------------------------------------------

    async def get_access_codes(self) -> list[dict[str, Any]]:
        """Read access codes directly from the cloud without changing HA metadata."""
        assert self.api_client.device is not None
        return await self._api_call_with_retry(
            self.api_client.device.get_access_codes,
            self.device_id,
            reauth_on_failure=False,
        )

    async def get_access_code_status(self, token: str) -> dict[str, Any]:
        """Read the cloud sync status for a create or edit operation."""
        assert self.api_client.device is not None
        return await self._api_call_with_retry(
            self.api_client.device.get_access_code_status,
            self.device_id,
            token,
            reauth_on_failure=False,
        )

    async def async_confirm_access_code_operation(
        self, query: Callable[[], Awaitable[Any]], *, wait_seconds: float = 20
    ) -> dict[str, Any]:
        """Submit once and await a token-matched device acknowledgement."""
        future: asyncio.Future[dict[str, Any]] = self.hass.loop.create_future()
        early: dict[str, dict[str, Any]] = {}
        token: str | None = None

        @callback
        def receive(event: dict[str, Any]) -> None:
            if future.done() or event.get("deviceid") != self.device_id:
                return
            raw = event.get(_KEY_LOCK_MQ_RESPONSE)
            if not isinstance(raw, str) or len(parts := raw.split(",")) != 3:
                return
            if not isinstance(event.get("issyncsuccess"), bool):
                return
            assigned_slot = None
            try:
                command = int(parts[2], 16)
            except ValueError:
                return
            with suppress(ValueError, TypeError):
                assigned_slot = parse_lock_mq_response(raw).slot_index
            reply = {
                "status": "confirmed" if event["issyncsuccess"] else "failed",
                "assigned_slot": assigned_slot,
                "command": command,
            }
            request_token = parts[0].strip()
            if token is None:
                early[request_token] = reply
            elif request_token == token:
                future.set_result(reply)

        self._access_code_reply_listeners.add(receive)
        try:
            response = await query()
            if isinstance(response, dict):
                data = response.get("data")
                raw_token = (
                    data[0].get("token")
                    if isinstance(data, list) and data and isinstance(data[0], dict)
                    else None
                )
            else:
                raw_token = getattr(response, "token", None)
            if (
                not isinstance(raw_token, (str, int))
                or isinstance(raw_token, bool)
                or not str(raw_token).strip()
            ):
                return {"token": None, "status": "missing_token", "assigned_slot": None}
            token = str(raw_token).strip()
            if token in early:
                future.set_result(early[token])
            early.clear()
            try:
                result = await asyncio.wait_for(future, timeout=wait_seconds)
            except TimeoutError:
                result = {"status": "unconfirmed", "assigned_slot": None}
            return {"token": token, **result}
        finally:
            self._access_code_reply_listeners.discard(receive)
            if not future.done():
                future.cancel()

    async def async_refresh_access_code_inventory(self, slot: int) -> str:
        """Refresh observed occupancy without retrying a successful mutation."""
        try:
            result = await self.async_discover_access_codes(
                slot if slot > 0 else 0, slot if slot > 0 else 15, wait_seconds=5
            )
        except Exception:
            LOGGER.debug("Access-code inventory refresh failed for %s", self.device_id)
            return "failed"
        return (
            "completed"
            if all(s["status"] in {"occupied", "unavailable"} for s in result["slots"])
            else "unconfirmed"
        )

    async def get_access_code_crc(self) -> dict[str, Any]:
        """Read the overall remote CRC response without changing tracked codes."""
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/remoteaccesscode",
            reauth_on_failure=False,
        )

    async def get_device_proof_of_status(self) -> dict[str, Any]:
        """Read device proof-of-status without changing device state."""
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/proofofstatus",
            reauth_on_failure=False,
        )

    async def _async_check_cloud_diagnostic_response(
        self, response: ClientResponse
    ) -> None:
        """Preserve HTTP errors and capture their bodies only on explicit opt-in."""
        if response.status < 400:
            self._capture_firmware_target(response.headers.get("x-fw-ver"))
            return
        if RAW_PAYLOAD_LOGGER.level == DEBUG:
            await self._async_log_cloud_diagnostic_error(response)
        response.raise_for_status()

    async def _async_log_cloud_diagnostic_error(self, response: ClientResponse) -> None:
        """Capture error bodies before the client discards them."""
        body = await response.text(errors="replace")
        for token in (
            self.api_client.id_token,
            self.api_client.access_token,
            self.api_client.refresh_token,
        ):
            if token:
                body = body.replace(token, "<REDACTED>")
        RAW_PAYLOAD_LOGGER.debug(
            "SENSITIVE cloud diagnostic error for %s on %s (HTTP %s), body: %r%s",
            response.url.path.rsplit("/", 1)[-1],
            response.url.host,
            response.status,
            body[:4096],
            " [truncated]" if len(body) > 4096 else "",
        )

    def _cloud_diagnostic_headers(self) -> dict[str, str]:
        """Build app-compatible headers from the latest device-info response."""
        headers = {"x-app-ver": "2.12.0", "x-platform": "android"}
        info = self._device_info
        firmware = info.get(_KEY_FIRMWARE)
        if isinstance(firmware, str) and fullmatch(
            r"[0-9A-Fa-f]+(?:\.[0-9A-Fa-f]+)*", firmware
        ):
            headers["x-fw-ver"] = firmware
        # The APK uses product variant for Halo-3 locks and hardware variant otherwise.
        variant_key = (
            "productvariant"
            if str(info.get("productid")) in {"22", "23", "25", "26", "27"}
            else "hardwarevariant"
        )
        for header, key in (
            ("x-dev-typ", "bleadvertisement"),
            ("x-hw-var", variant_key),
        ):
            value = str(info.get(key, ""))
            if fullmatch(r"[0-9]{1,10}", value):
                headers[header] = str(int(value))
        return headers

    async def _async_get_cloud_diagnostic(
        self, path: str, *, use_app_endpoint: bool = False
    ) -> dict[str, Any]:
        """Keep optional response capture on the existing authenticated client."""
        kwargs: dict[str, Any] = {
            "headers": self._cloud_diagnostic_headers(),
            "raise_for_status": self._async_check_cloud_diagnostic_response,
        }
        base_url = APP_API_BASE_URL if use_app_endpoint else f"{API_BASE_URL}/prod_v1"
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{base_url}/{path}",
            reauth_on_failure=False,
            retry_bad_request=False,
            **kwargs,
        )

    async def get_firmware_update_availability(
        self, *, use_app_endpoint: bool = False
    ) -> dict[str, Any]:
        """Read the dedicated availability/target-version response unchanged."""
        self._firmware_target_version = None
        self._firmware_target_installed_version = None
        self._firmware_offer_available = None
        result = await self._async_get_cloud_diagnostic(
            f"devices/{self.device_id}/otau", use_app_endpoint=use_app_endpoint
        )
        if isinstance(result, dict):
            if isinstance(result.get("otauavailable"), bool):
                self._firmware_offer_available = result["otauavailable"]
            self._capture_firmware_target(result.get("fwversion"))
        return result

    async def get_firmware_info(
        self, *, use_app_endpoint: bool = False
    ) -> dict[str, Any]:
        """Read firmware information without changing device state."""
        return await self._async_get_cloud_diagnostic(
            f"devices_v2/{self.device_id}/firmware",
            use_app_endpoint=use_app_endpoint,
        )

    async def start_firmware_update(self) -> None:
        """Send the APK's bodyless start command once, accepting empty replies."""
        if self.firmware_update_available is not True:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="firmware_update_not_available",
            )
        await self.api_client.async_check_token()
        session = self.api_client.websession
        if session is None or not self.api_client.id_token:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="firmware_update_start_failed",
            )
        headers = self._cloud_diagnostic_headers()
        headers["Authorization"] = f"Bearer {self.api_client.id_token}"
        try:
            # Bypass the JSON-only helper: this command must not be retried.
            async with asyncio.timeout(AUTH_CALL_TIMEOUT_SECONDS):
                async with session.post(
                    f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/start-ota-update",
                    headers=headers,
                    allow_redirects=False,
                ) as response:
                    if 200 <= response.status < 300:
                        return
                    if response.status >= 500:
                        raise FirmwareUpdateStartUncertainError(
                            translation_domain=DOMAIN,
                            translation_key="firmware_update_start_uncertain",
                        )
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="firmware_update_start_failed",
                    )
        except (ClientError, TimeoutError) as err:
            raise FirmwareUpdateStartUncertainError(
                translation_domain=DOMAIN,
                translation_key="firmware_update_start_uncertain",
            ) from err

    async def get_firmware_update_status(self) -> dict[str, Any]:
        """Read firmware-update status without changing device state."""
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/otau/status",
            reauth_on_failure=False,
        )

    async def get_automatic_update_settings(self) -> dict[str, Any]:
        """Read automatic-update settings without changing device state."""
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/otau/settings",
            reauth_on_failure=False,
        )

    async def get_product_info(
        self, *, use_app_endpoint: bool = False
    ) -> dict[str, Any]:
        """Read product/sku information without changing device state."""
        return await self._async_get_cloud_diagnostic(
            f"devices/{self.device_id}/productsku",
            use_app_endpoint=use_app_endpoint,
        )

    async def async_capture_access_code_reply(
        self,
        query: Callable[[int], Awaitable[dict[str, Any]]],
        index: int,
        *,
        field: str,
        command: int,
        wait_seconds: float,
    ) -> dict[str, Any]:
        """Capture a token-correlated reply, including one arriving before the ACK."""
        future: asyncio.Future[dict[str, Any]] = self.hass.loop.create_future()
        early_replies: dict[str, dict[str, Any]] = {}
        request_token: str | None = None

        @callback
        def receive(event: dict[str, Any]) -> None:
            if future.done() or event.get("deviceid") != self.device_id:
                return
            raw = event.get(field)
            mq_response = event.get(_KEY_LOCK_MQ_RESPONSE)
            if not isinstance(raw, str) or not isinstance(mq_response, str):
                return
            parts = mq_response.split(",")
            if len(parts) != 3 or not parts[0]:
                return
            try:
                if int(parts[2], 16) != command:
                    return
            except ValueError:
                return
            if parts[1].strip().upper() != raw.strip().upper():
                return
            reply = {
                key: event[key]
                for key in (
                    field,
                    _KEY_LOCK_MQ_RESPONSE,
                    "issyncsuccess",
                    "failurereason",
                )
                if key in event
            }
            token = parts[0].strip()
            if request_token is None:
                early_replies[token] = reply
            elif token == request_token:
                future.set_result(reply)

        self._access_code_reply_listeners.add(receive)
        try:
            response = await query(index)
            result: dict[str, Any] = {
                "response": response,
                "requested_index": index,
                "returned_index": None,
                "reply": None,
            }
            data = response.get("data")
            token = (
                data[0].get("token")
                if isinstance(data, list) and data and isinstance(data[0], dict)
                else None
            )
            if (
                not isinstance(token, (str, int))
                or isinstance(token, bool)
                or not str(token).strip()
            ):
                return {**result, "status": "missing_token"}
            request_token = str(token).strip()
            if request_token in early_replies:
                future.set_result(early_replies[request_token])
            early_replies.clear()
            try:
                reply = await asyncio.wait_for(future, timeout=wait_seconds)
            except TimeoutError:
                return {**result, "status": "timed_out"}
            result["reply"] = reply
            try:
                frame = bytes.fromhex(reply[field])
            except ValueError:
                return {**result, "status": "malformed_reply"}
            if len(frame) < 3 or frame[0] != command or frame[1] != len(frame) - 2:
                return {**result, "status": "malformed_reply"}
            if command == 0x1B and len(frame) == 4 and frame[3] == 0xFD:
                return {**result, "status": "unavailable"}
            result["returned_index"] = frame[2]
            status = "received" if frame[2] == index else "index_mismatch"
            return {**result, "status": status}
        finally:
            self._access_code_reply_listeners.discard(receive)
            if not future.done():
                future.cancel()

    async def async_discover_access_codes(
        self, start_index: int, end_index: int, *, wait_seconds: float
    ) -> dict[str, Any]:
        """Query a bounded range and merge confirmed slots into the known count."""
        slots: list[dict[str, Any]] = []
        for index in range(start_index, end_index + 1):
            capture = await self.async_capture_access_code_reply(
                self.get_access_code_slot_crc,
                index,
                field="accesscodebyindex",
                command=0x1B,
                wait_seconds=wait_seconds,
            )
            slot = {
                "requested_index": index,
                "returned_index": capture["returned_index"],
                "status": capture["status"],
            }
            reply = capture["reply"]
            if reply is not None:
                if reply.get("issyncsuccess") is False:
                    slot["status"] = "sync_failed"
                elif reply.get("issyncsuccess") is not True:
                    slot["status"] = "sync_unconfirmed"
                else:
                    slot.update(
                        decode_access_code_slot(reply["accesscodebyindex"], index)
                    )
            slots.append(slot)
        await self._async_store_discovered_access_codes(slots)
        return {
            "start_index": start_index,
            "end_index": end_index,
            "confirmed_count": sum(slot["status"] == "occupied" for slot in slots),
            "slots": slots,
        }

    async def _async_store_discovered_access_codes(
        self, slots: list[dict[str, Any]]
    ) -> None:
        """Persist only confirmed device metadata, preserving HA-managed entries."""
        device_store = self._access_code_store_data.setdefault(self.device_id, {})
        previous = device_store.get("__discovery")
        observed = (
            dict(previous["slots"])
            if previous is not None
            else {str(i): e["name"] for i, e in self.discovered_access_codes.items()}
        )
        for slot in slots:
            key = str(slot["requested_index"])
            if slot["status"] == "occupied":
                observed[key] = slot["name"]
            elif slot["status"] == "unavailable":
                # Exclude unobserved slots from the count; keep programming metadata.
                observed.pop(key, None)
        snapshot = {"slots": observed}
        changed = previous != snapshot
        device_store["__discovery"] = snapshot
        for slot in slots:
            if slot["status"] != "occupied":
                continue
            key = str(slot["requested_index"])
            existing = device_store.get(key)
            if existing is not None and existing.get("source", "ha") == "ha":
                continue
            entry = {
                "slot": slot["requested_index"],
                "name": slot["name"],
                "code": "",
                "schedule_type": "unknown",
                "enabled": True,
                "source": "device",
                "created_at": None,
                "last_updated": None,
            }
            if existing != entry:
                device_store[key] = entry
                changed = True
        if changed:
            await self._async_save_store()
            self.async_update_listeners()

    async def get_access_code_slot_crc(self, index: int) -> dict[str, Any]:
        """Read the raw indexed access-code CRC response."""
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/remoteaccesscode/{index:X}",
            reauth_on_failure=False,
        )

    async def get_access_code_block8_crc(self, index: int) -> dict[str, Any]:
        """Read the raw indexed access-code CRC response."""
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/remoteaccesscodeeight/{index:X}",
            reauth_on_failure=False,
        )

    async def get_access_code_block64_crc(self, index: int) -> dict[str, Any]:
        """Read the raw indexed access-code CRC response."""
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await self._api_call_with_retry(
            self.api_client._request,
            "get",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/remoteaccesscodesixtyfour/{index:d}",
            reauth_on_failure=False,
        )

    async def _async_access_code_mutation(
        self, query: Callable[..., Awaitable[_T]], *args: Any, **kwargs: Any
    ) -> _T:
        """Preserve auth handling without integration-level mutation retries."""
        try:
            async with asyncio.timeout(AUTH_CALL_TIMEOUT_SECONDS):
                return await query(*args, **kwargs)
        except (TokenExpiredError, Unauthenticated) as err:
            self._raise_auth_failed(err)
        except (TimeoutError, RequestError, KwiksetConnectionError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="api_error"
            ) from err

    async def create_access_code(
        self,
        code: str,
        name: str,
        schedule: AccessCodeSchedule,
        slot: int = 0,
        enabled: bool = True,
    ) -> AccessCodeResult:
        """Create an access code on the device."""
        assert self.api_client.device is not None
        result = await self._async_access_code_mutation(
            self.api_client.device.create_access_code,  # type: ignore[attr-defined]
            self.device_id,
            code,
            name,
            schedule,
            slot=slot,
            enabled=enabled,
        )
        LOGGER.debug("Access-code create submitted for %s", self.device_id)
        return result

    async def edit_access_code(
        self,
        code: str,
        name: str,
        schedule: AccessCodeSchedule,
        slot: int,
        enabled: bool = True,
    ) -> AccessCodeResult:
        """Edit an existing access code on the device."""
        assert self.api_client.device is not None
        result = await self._async_access_code_mutation(
            self.api_client.device.edit_access_code,  # type: ignore[attr-defined]
            self.device_id,
            code,
            name,
            schedule,
            slot,
            enabled=enabled,
        )
        LOGGER.debug("Access-code edit submitted for %s slot %d", self.device_id, slot)
        return result

    async def disable_access_code(
        self,
        code: str,
        name: str,
        schedule: AccessCodeSchedule,
        slot: int,
    ) -> AccessCodeResult:
        """Disable an access code on the device."""
        assert self.api_client.device is not None
        result = await self._api_call_with_retry(
            self.api_client.device.disable_access_code,  # type: ignore[attr-defined]
            self.device_id,
            code,
            name,
            schedule,
            slot,
        )
        LOGGER.debug("Access code disabled for %s slot %d", self.device_id, slot)
        return result

    async def enable_access_code(
        self,
        code: str,
        name: str,
        schedule: AccessCodeSchedule,
        slot: int,
    ) -> AccessCodeResult:
        """Enable an access code on the device."""
        assert self.api_client.device is not None
        result = await self._api_call_with_retry(
            self.api_client.device.enable_access_code,  # type: ignore[attr-defined]
            self.device_id,
            code,
            name,
            schedule,
            slot,
        )
        LOGGER.debug("Access code enabled for %s slot %d", self.device_id, slot)
        return result

    async def delete_access_code(self, slot: int) -> dict[str, Any]:
        """Delete a single access code from the device."""
        assert self.api_client.device is not None
        # The APK uses TLV8(type=05, length=01, slot); aiokwikset 0.7.3 omits length.
        message = base64.b64encode(bytes([0x05, 0x01, slot])).decode("ascii")
        # The library's pre-check uses the unsupported cloud list GET.
        result = await self._async_access_code_mutation(
            self.api_client._request,
            "delete",
            f"{API_BASE_URL}/prod_v1/devices/{self.device_id}/accesscode",
            data=json.dumps({"message": message}),
        )
        LOGGER.debug(
            "Access-code delete submitted for %s slot %d", self.device_id, slot
        )
        return result

    async def delete_all_access_codes(self) -> dict[str, Any]:
        """Delete all access codes from the device."""
        assert self.api_client.device is not None
        result = await self._api_call_with_retry(
            self.api_client.device.delete_all_access_codes,  # type: ignore[attr-defined]
            self.device_id,
        )
        LOGGER.debug("All access codes deleted from %s", self.device_id)
        return result

    def set_update_interval(self, interval: timedelta) -> None:
        """Set the update interval for polling.

        This method exists to provide a type-safe way to update the interval,
        as the base class property may be typed as read-only in some stubs.
        """
        # Use object.__setattr__ to bypass any read-only typing issues
        object.__setattr__(self, "update_interval", interval)
