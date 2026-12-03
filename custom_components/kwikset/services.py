"""Access code, home user, and cloud diagnostic services for Kwikset Smart Locks.

Registers integration-level services for creating, editing, disabling,
enabling, and deleting access codes on Kwikset smart locks, as well as
home user management (invite, update, delete, list), and cloud endpoint tests.

Access code services accept a device_id (HA device registry ID) to target
a specific lock. Home user services accept a config_entry_id to target
a specific Kwikset home.

Quality Scale:
    Silver: action_exceptions — handlers raise HomeAssistantError
    Gold: exception_translations — all errors have i18n strings
    Platinum: strict_typing — full type annotations, TYPE_CHECKING
"""

from __future__ import annotations

import asyncio
import calendar
import datetime as dt
import functools
import json
from functools import reduce
from operator import or_
from typing import TYPE_CHECKING
from typing import Any
from urllib.parse import quote

import voluptuous as vol
from aiohttp import ClientResponseError
from aiokwikset.access_code import AccessCodeSchedule
from aiokwikset.access_code import DayOfWeek
from aiokwikset.access_code import ScheduleType
from aiokwikset.const import API_BASE_URL
from homeassistant.core import HomeAssistant
from homeassistant.core import ServiceCall
from homeassistant.core import ServiceResponse
from homeassistant.core import SupportsResponse
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .const import APP_API_BASE_URL
from .const import AUTH_CALL_TIMEOUT_SECONDS
from .const import AUTOLOCK_DELAY_DEFAULT
from .const import AUTOLOCK_DELAY_VALID
from .const import CONF_HOME_ID
from .const import DOMAIN
from .const import LOGGER
from .const import SCHEDULE_TYPE_ALL_DAY
from .const import SCHEDULE_TYPE_DATE_RANGE
from .const import SCHEDULE_TYPE_ONE_TIME_24_HOUR
from .const import SCHEDULE_TYPE_ONE_TIME_UNLIMITED
from .const import SCHEDULE_TYPE_WEEKLY
from .const import SERVICE_CHECK_DEVICE_NAME
from .const import SERVICE_CLEAR_DEVICE_HISTORY
from .const import SERVICE_CLEAR_DEVICE_HISTORY_V2
from .const import SERVICE_CLEAR_DEVICE_LOGS
from .const import SERVICE_CLEAR_IN_APP_NOTIFICATION
from .const import SERVICE_CLEAR_IN_APP_NOTIFICATIONS
from .const import SERVICE_CREATE_ACCESS_CODE
from .const import SERVICE_DELETE_ACCESS_CODE
from .const import SERVICE_DELETE_ALL_ACCESS_CODES
from .const import SERVICE_DELETE_USER
from .const import SERVICE_DISABLE_ACCESS_CODE
from .const import SERVICE_DISCOVER_ACCESS_CODES
from .const import SERVICE_EDIT_ACCESS_CODE
from .const import SERVICE_ENABLE_ACCESS_CODE
from .const import SERVICE_GET_ACCESS_CODE_BLOCK8_CRC
from .const import SERVICE_GET_ACCESS_CODE_BLOCK64_CRC
from .const import SERVICE_GET_ACCESS_CODE_CRC
from .const import SERVICE_GET_ACCESS_CODE_SLOT_CRC
from .const import SERVICE_GET_ACCESS_CODE_STATUS
from .const import SERVICE_GET_ACCESS_CODES
from .const import SERVICE_GET_AUTOMATIC_UPDATE_SETTINGS
from .const import SERVICE_GET_DEVICE_HISTORY
from .const import SERVICE_GET_DEVICE_LOGS
from .const import SERVICE_GET_DEVICE_METADATA_V1
from .const import SERVICE_GET_DEVICE_NOTIFICATIONS
from .const import SERVICE_GET_DEVICE_PROOF_OF_STATUS
from .const import SERVICE_GET_FIRMWARE_INFO
from .const import SERVICE_GET_FIRMWARE_UPDATE_AVAILABILITY
from .const import SERVICE_GET_FIRMWARE_UPDATE_STATUS
from .const import SERVICE_GET_HOME_DEVICES_V2
from .const import SERVICE_GET_HOME_FEATURE_SUPPORT
from .const import SERVICE_GET_HOME_HISTORY
from .const import SERVICE_GET_HOME_HISTORY_V2
from .const import SERVICE_GET_IN_APP_NOTIFICATIONS
from .const import SERVICE_GET_PRODUCT_INFO
from .const import SERVICE_INVITE_USER
from .const import SERVICE_LIST_ACCESS_CODES
from .const import SERVICE_LIST_USERS
from .const import SERVICE_SET_AUTOLOCK
from .const import SERVICE_SET_AUTOMATIC_UPDATE_SETTINGS
from .const import SERVICE_SET_BRIGHTNESS
from .const import SERVICE_SET_CLOUD_ATTRIBUTES
from .const import SERVICE_SET_DEVICE_NOTIFICATIONS
from .const import SERVICE_SET_DOUBLE_TAP_LOCKING
from .const import SERVICE_SET_SECURE_MODE
from .const import SERVICE_UPDATE_USER

if TYPE_CHECKING:
    from . import KwiksetConfigEntry
    from .device import KwiksetDeviceDataUpdateCoordinator

# =============================================================================
# Constants
# =============================================================================

SCHEDULE_TYPE_MAP: dict[str, ScheduleType] = {
    SCHEDULE_TYPE_ALL_DAY: ScheduleType.ALL_DAY,
    SCHEDULE_TYPE_DATE_RANGE: ScheduleType.DATE_RANGE,
    SCHEDULE_TYPE_WEEKLY: ScheduleType.WEEKLY,
    SCHEDULE_TYPE_ONE_TIME_UNLIMITED: ScheduleType.ONE_TIME_UNLIMITED,
    SCHEDULE_TYPE_ONE_TIME_24_HOUR: ScheduleType.ONE_TIME_24_HOUR,
}

DAY_OF_WEEK_MAP: dict[str, DayOfWeek] = {
    "sunday": DayOfWeek.SUNDAY,
    "monday": DayOfWeek.MONDAY,
    "tuesday": DayOfWeek.TUESDAY,
    "wednesday": DayOfWeek.WEDNESDAY,
    "thursday": DayOfWeek.THURSDAY,
    "friday": DayOfWeek.FRIDAY,
    "saturday": DayOfWeek.SATURDAY,
}

_VALID_SCHEDULE_TYPES: list[str] = list(SCHEDULE_TYPE_MAP.keys())
_VALID_DAYS: list[str] = list(DAY_OF_WEEK_MAP.keys())

# APK declarations establish routes, but not the PATCH body formats or semantics.
_TEST_ENDPOINTS: dict[str, tuple[str, str, str]] = {
    SERVICE_SET_DOUBLE_TAP_LOCKING: (
        "patch",
        "devices/{id}/doubletapstatus",
        "device_id",
    ),
    SERVICE_SET_BRIGHTNESS: ("patch", "devices/{id}/brightness", "device_id"),
    SERVICE_SET_SECURE_MODE: ("patch", "devices/{id}/securemode", "device_id"),
    SERVICE_SET_AUTOMATIC_UPDATE_SETTINGS: (
        "patch",
        "devices/{id}/otau/settings",
        "device_id",
    ),
    SERVICE_GET_DEVICE_NOTIFICATIONS: (
        "get",
        "devices/{id}/devicenotification",
        "device_id",
    ),
    SERVICE_SET_DEVICE_NOTIFICATIONS: (
        "patch",
        "devices/{id}/devicenotification",
        "device_id",
    ),
    SERVICE_GET_IN_APP_NOTIFICATIONS: (
        "get",
        "users/me/inappnotifications",
        "config_entry_id",
    ),
    SERVICE_GET_DEVICE_LOGS: ("get", "logs/devices/{id}", "device_id"),
    SERVICE_GET_DEVICE_HISTORY: ("get", "devices_v4/{id}/history_v4", "device_id"),
    SERVICE_GET_HOME_HISTORY: ("get", "homes/{id}/history", "config_entry_id"),
    SERVICE_GET_HOME_HISTORY_V2: ("get", "homes/{id}/history_v2", "config_entry_id"),
    SERVICE_CLEAR_IN_APP_NOTIFICATION: (
        "delete",
        "users/me/inappnotifications/{notification_id}",
        "config_entry_id",
    ),
    SERVICE_CLEAR_IN_APP_NOTIFICATIONS: (
        "delete",
        "users/me/inappnotifications",
        "config_entry_id",
    ),
    SERVICE_GET_DEVICE_METADATA_V1: ("get", "devices/{id}", "device_id"),
    SERVICE_GET_HOME_DEVICES_V2: ("get", "homes_v2/{id}/devices", "config_entry_id"),
    SERVICE_SET_CLOUD_ATTRIBUTES: (
        "patch",
        "devices/{id}/thing-attributes",
        "device_id",
    ),
    SERVICE_CHECK_DEVICE_NAME: ("get", "devices/checkdevicename", "config_entry_id"),
    SERVICE_CLEAR_DEVICE_LOGS: ("delete", "logs/devices/{id}", "device_id"),
    SERVICE_CLEAR_DEVICE_HISTORY: ("delete", "devices/{id}/history", "device_id"),
    SERVICE_CLEAR_DEVICE_HISTORY_V2: ("delete", "devices/{id}/history_v2", "device_id"),
}

_HOME_HISTORY_QUERY_FIELDS = dict.fromkeys(
    ("startkey", "top", "fromdate", "toDate", "filter", "orderby"), cv.string
)
_TEST_QUERY_FIELDS: dict[str, dict[str, Any]] = {
    SERVICE_GET_IN_APP_NOTIFICATIONS: dict.fromkeys(
        ("top", "startkey", "filter", "orderBy"), cv.string
    ),
    SERVICE_GET_DEVICE_LOGS: {"pageSize": vol.Coerce(int), "recordId": vol.Coerce(int)},
    SERVICE_GET_HOME_HISTORY: _HOME_HISTORY_QUERY_FIELDS,
    SERVICE_GET_HOME_HISTORY_V2: _HOME_HISTORY_QUERY_FIELDS,
}


def _test_endpoint_schema(action: str) -> vol.Schema:
    """Require an explicit body for writes and the appropriate HA target."""
    method, _path, target = _TEST_ENDPOINTS[action]
    fields: dict[vol.Marker, Any] = {
        vol.Required(target): cv.string,
        vol.Optional("use_app_endpoint", default=False): cv.boolean,
    }
    if method == "patch":
        fields[vol.Required("payload")] = dict
    if action in _TEST_QUERY_FIELDS:
        fields[vol.Optional("query", default=dict)] = vol.Schema(
            {
                vol.Optional(key): validator
                for key, validator in _TEST_QUERY_FIELDS[action].items()
            }
        )
    if action == SERVICE_GET_DEVICE_HISTORY:
        fields[vol.Optional("top", default=200)] = vol.All(
            cv.positive_int, vol.Range(min=1)
        )
    if action == SERVICE_CLEAR_IN_APP_NOTIFICATION:
        fields[vol.Required("notification_id")] = vol.All(
            cv.string, vol.Match(r"^(?!\.{1,2}\Z)\S+\Z")
        )
    if action == SERVICE_CHECK_DEVICE_NAME:
        fields[vol.Required("query")] = vol.All(
            {vol.All(cv.string, vol.Length(min=1)): cv.string},
            vol.Length(min=1),
        )
    return vol.Schema(fields)


# =============================================================================
# Voluptuous Schemas
# =============================================================================

_SCHEDULE_FIELDS: dict[vol.Optional, Any] = {
    vol.Optional("start_time"): cv.time,
    vol.Optional("end_time"): cv.time,
    vol.Optional("start_date"): cv.date,
    vol.Optional("end_date"): cv.date,
    vol.Optional("days_of_week"): vol.All(
        cv.ensure_list,
        [vol.In(_VALID_DAYS)],
    ),
}

SERVICE_CREATE_ACCESS_CODE_SCHEMA = vol.Schema(
    {  # type: ignore[misc]
        vol.Required("device_id"): cv.string,
        vol.Required("code"): vol.All(cv.string, vol.Match(r"^\d{4,8}$")),
        vol.Required("name"): cv.string,
        vol.Required("schedule_type"): vol.In(_VALID_SCHEDULE_TYPES),
        vol.Optional("slot", default=0): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=255)
        ),
        **_SCHEDULE_FIELDS,
    }
)

SERVICE_EDIT_ACCESS_CODE_SCHEMA = vol.Schema(
    {  # type: ignore[misc]
        vol.Required("device_id"): cv.string,
        vol.Required("code"): vol.All(cv.string, vol.Match(r"^\d{4,8}$")),
        vol.Required("name"): cv.string,
        vol.Required("schedule_type"): vol.In(_VALID_SCHEDULE_TYPES),
        vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        **_SCHEDULE_FIELDS,
    }
)

SERVICE_DISABLE_ACCESS_CODE_SCHEMA = vol.Schema(
    {  # type: ignore[misc]
        vol.Required("device_id"): cv.string,
        vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Optional("code"): vol.All(cv.string, vol.Match(r"^\d{4,8}$")),
        vol.Optional("name"): cv.string,
        vol.Optional("schedule_type"): vol.In(_VALID_SCHEDULE_TYPES),
        **_SCHEDULE_FIELDS,
    }
)

SERVICE_ENABLE_ACCESS_CODE_SCHEMA = vol.Schema(
    {  # type: ignore[misc]
        vol.Required("device_id"): cv.string,
        vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Optional("code"): vol.All(cv.string, vol.Match(r"^\d{4,8}$")),
        vol.Optional("name"): cv.string,
        vol.Optional("schedule_type"): vol.In(_VALID_SCHEDULE_TYPES),
        **_SCHEDULE_FIELDS,
    }
)

SERVICE_DELETE_ACCESS_CODE_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
    }
)

SERVICE_DELETE_ALL_ACCESS_CODES_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
    }
)

# Valid abbreviated day names for home user weekly schedule
_VALID_SHORT_DAYS: list[str] = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

# Home user management schemas (config-entry-scoped)
SERVICE_INVITE_USER_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required("email"): cv.string,
        vol.Required("access_level"): vol.In(["Member", "Admin"]),
        vol.Required("nickname"): cv.string,
        vol.Required("allowed_devices"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("access_time_type"): vol.In(["date_range", "weekly"]),
        vol.Optional("start_date"): cv.date,
        vol.Optional("end_date"): cv.date,
        vol.Optional("start_time"): cv.time,
        vol.Optional("end_time"): cv.time,
        vol.Optional("days"): vol.All(cv.ensure_list, [vol.In(_VALID_SHORT_DAYS)]),
    }
)

SERVICE_UPDATE_USER_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required("email"): cv.string,
        vol.Required("access_level"): vol.In(["Member", "Admin"]),
        vol.Required("allowed_devices"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("access_time_type"): vol.In(["date_range", "weekly"]),
        vol.Optional("start_date"): cv.date,
        vol.Optional("end_date"): cv.date,
        vol.Optional("start_time"): cv.time,
        vol.Optional("end_time"): cv.time,
        vol.Optional("days"): vol.All(cv.ensure_list, [vol.In(_VALID_SHORT_DAYS)]),
    }
)

SERVICE_DELETE_USER_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required("email"): cv.string,
    }
)

SERVICE_LIST_USERS_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
    }
)

SERVICE_SET_AUTOLOCK_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("enabled"): cv.boolean,
        vol.Optional("delay"): vol.All(vol.Coerce(int), vol.In(AUTOLOCK_DELAY_VALID)),
    }
)


# =============================================================================
# Helper Functions
# =============================================================================


def _resolve_coordinator(
    hass: HomeAssistant,
    device_id: str,
) -> KwiksetDeviceDataUpdateCoordinator:
    """Resolve HA device registry ID to Kwikset coordinator.

    Args:
        hass: Home Assistant instance.
        device_id: HA device registry ID.

    Returns:
        The coordinator for the specified device.

    Raises:
        HomeAssistantError: If the device is not found or not a Kwikset device.

    """
    device_registry = dr.async_get(hass)
    device_entry = device_registry.async_get(device_id)

    if device_entry is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="device_not_found",
        )

    # Extract Kwikset device ID from device identifiers
    kwikset_device_id: str | None = None
    for identifier in device_entry.identifiers:
        if identifier[0] == DOMAIN:
            kwikset_device_id = identifier[1]
            break

    if kwikset_device_id is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="device_not_found",
        )

    # Find the coordinator across all config entries
    for entry_id in device_entry.config_entries:
        entry = hass.config_entries.async_get_entry(entry_id)
        if (
            entry is not None
            and entry.domain == DOMAIN
            and hasattr(entry, "runtime_data")
            and entry.runtime_data is not None
        ):
            coordinator = entry.runtime_data.devices.get(kwikset_device_id)
            if coordinator is not None:
                return coordinator

    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="device_not_found",
    )


def _resolve_config_entry(
    hass: HomeAssistant,
    config_entry_id: str,
) -> KwiksetConfigEntry:
    """Resolve config entry ID to a loaded Kwikset config entry.

    Args:
        hass: Home Assistant instance.
        config_entry_id: HA config entry ID.

    Returns:
        The loaded Kwikset config entry.

    Raises:
        HomeAssistantError: If the entry is not found or not loaded.

    """
    entry = hass.config_entries.async_get_entry(config_entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="config_entry_not_found",
        )
    if not hasattr(entry, "runtime_data") or entry.runtime_data is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="config_entry_not_loaded",
        )
    return entry


def _resolve_kwikset_device_ids(
    hass: HomeAssistant,
    ha_device_ids: list[str],
) -> list[str]:
    """Resolve HA device registry IDs to Kwikset device IDs.

    Args:
        hass: Home Assistant instance.
        ha_device_ids: List of HA device registry IDs.

    Returns:
        List of Kwikset device IDs (e.g. ["1041d5b8b6eb2ea917"]).

    Raises:
        HomeAssistantError: If any device cannot be resolved.

    """
    device_registry = dr.async_get(hass)
    kwikset_ids: list[str] = []
    for ha_id in ha_device_ids:
        device_entry = device_registry.async_get(ha_id)
        if device_entry is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )
        kwikset_id: str | None = None
        for identifier in device_entry.identifiers:
            if identifier[0] == DOMAIN:
                kwikset_id = identifier[1]
                break
        if kwikset_id is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="device_not_kwikset",
            )
        kwikset_ids.append(kwikset_id)
    return kwikset_ids


def _build_home_user_access_time(data: dict[str, Any]) -> dict[str, Any] | None:
    """Build an access_time dict for home user invite/update calls.

    Supports DATE_RANGE (schedule) and WEEKLY (repeat) access time types.

    Args:
        data: Service call data dictionary.

    Returns:
        An access_time dict for the API, or None if no schedule requested.

    """
    access_time_type = data.get("access_time_type")
    if access_time_type is None:
        return None

    if access_time_type == "date_range":
        start_date = data.get("start_date")
        end_date = data.get("end_date")
        if not start_date or not end_date:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="missing_date_range_fields",
            )
        start_epoch = str(int(calendar.timegm(start_date.timetuple())))
        end_epoch = str(int(calendar.timegm(end_date.timetuple())))
        return {
            "accesstimetype": "DATE_RANGE",
            "startdate": start_epoch,
            "enddate": end_epoch,
        }

    if access_time_type == "weekly":
        start_time = data.get("start_time")
        end_time = data.get("end_time")
        days = data.get("days")
        if not start_time or not end_time or not days:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="missing_weekly_fields",
            )
        # Convert time objects to epoch using a reference date
        ref_date = dt.date(2026, 1, 1)
        start_dt = dt.datetime.combine(ref_date, start_time)
        end_dt = dt.datetime.combine(ref_date, end_time)
        start_epoch = str(int(calendar.timegm(start_dt.timetuple())))
        end_epoch = str(int(calendar.timegm(end_dt.timetuple())))
        return {
            "accesstimetype": "WEEKLY",
            "starttime": start_epoch,
            "endtime": end_epoch,
            "days": days,
        }

    return None


def _build_schedule(data: dict[str, Any]) -> AccessCodeSchedule:
    """Build an AccessCodeSchedule from service call data.

    Args:
        data: Service call data dictionary.

    Returns:
        Configured AccessCodeSchedule instance.

    Raises:
        HomeAssistantError: If required schedule parameters are missing.

    """
    schedule_type = SCHEDULE_TYPE_MAP[data["schedule_type"]]

    kwargs: dict[str, Any] = {"schedule_type": schedule_type}

    # Parse time fields (cv.time returns dt.time objects)
    start_time: dt.time | None = data.get("start_time")
    end_time: dt.time | None = data.get("end_time")

    if start_time is not None:
        kwargs["start_hour"] = start_time.hour
        kwargs["start_minute"] = start_time.minute

    if end_time is not None:
        kwargs["end_hour"] = end_time.hour
        kwargs["end_minute"] = end_time.minute

    # Parse date fields (cv.date returns dt.date objects)
    start_date: dt.date | None = data.get("start_date")
    end_date: dt.date | None = data.get("end_date")

    if start_date is not None:
        kwargs["start_month"] = start_date.month
        kwargs["start_day"] = start_date.day
        kwargs["start_year"] = start_date.year

    if end_date is not None:
        kwargs["end_month"] = end_date.month
        kwargs["end_day"] = end_date.day
        kwargs["end_year"] = end_date.year

    # Parse days of week
    days_list: list[str] | None = data.get("days_of_week")
    if days_list:
        day_flags = [DAY_OF_WEEK_MAP[day] for day in days_list]
        kwargs["days_of_week"] = reduce(or_, day_flags)

    # Validate schedule-specific requirements
    if schedule_type == ScheduleType.DATE_RANGE and (
        start_date is None or end_date is None
    ):
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invalid_schedule_params",
        )

    if schedule_type == ScheduleType.WEEKLY and not days_list:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invalid_schedule_params",
        )

    return AccessCodeSchedule(**kwargs)


def _resolve_stored_code_params(
    coordinator: KwiksetDeviceDataUpdateCoordinator,
    data: dict[str, Any],
) -> tuple[str, str, AccessCodeSchedule]:
    """Resolve code, name, and schedule from stored data with optional overrides.

    For disable/enable calls that only provide device_id + slot, this looks up
    the stored access code metadata. Any fields explicitly provided in the
    service call data override the stored values.

    Args:
        coordinator: Device coordinator with access code store.
        data: Service call data (slot required; code/name/schedule_type optional).

    Returns:
        Tuple of (code, name, schedule).

    Raises:
        HomeAssistantError: If the code cannot be resolved
            (not tracked and not provided).

    """
    slot = data["slot"]
    tracked = coordinator.get_tracked_code(slot)

    # Resolve code: override > stored > error
    code: str | None = data.get("code")
    if code is None and tracked is not None:
        code = tracked.get("code", "")
    if not code:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="access_code_not_tracked",
            translation_placeholders={"slot": str(slot)},
        )

    # Resolve name: override > stored > fallback
    name: str = data.get("name") or (tracked.get("name", "") if tracked else "")
    if not name:
        name = f"Code {slot}"

    # Resolve schedule_type: override > stored > fallback to all_day
    schedule_type_str: str = data.get("schedule_type") or (
        tracked.get("schedule_type", "all_day") if tracked else "all_day"
    )

    # Build schedule data dict for _build_schedule
    schedule_data: dict[str, Any] = {**data, "schedule_type": schedule_type_str}
    schedule = _build_schedule(schedule_data)

    return code, name, schedule


# =============================================================================
# Service Handlers
# =============================================================================


async def async_handle_create_access_code(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle create_access_code service call."""
    data = call.data
    device_id = data["device_id"]
    coordinator = _resolve_coordinator(hass, device_id)

    code = data["code"]
    name = data["name"]
    slot = data.get("slot", 0)
    schedule = _build_schedule(data)

    try:
        result = await coordinator.async_confirm_access_code_operation(
            lambda: coordinator.create_access_code(
                code=code,
                name=name,
                schedule=schedule,
                slot=slot,
            )
        )
    except HomeAssistantError:
        raise
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="create_access_code_failed",
        ) from err

    LOGGER.info(
        "Access-code create outcome for %s: %s",
        coordinator.device_name,
        result["status"],
    )
    response = {
        "token": result["token"],
        "slot": slot,
        "name": name,
        "status": result["status"],
        "confirmation_command": result.get("command"),
    }
    if result["status"] != "confirmed":
        return response
    actual_slot = slot if slot > 0 else (result["assigned_slot"] or 0)
    if actual_slot > 0:
        await coordinator.async_track_access_code(
            slot=actual_slot,
            name=name,
            code=code,
            schedule_type=data["schedule_type"],
            enabled=True,
        )
    response["slot"] = actual_slot
    response[
        "discovery_status"
    ] = await coordinator.async_refresh_access_code_inventory(actual_slot)
    return response


async def async_handle_edit_access_code(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle edit_access_code service call."""
    data = call.data
    device_id = data["device_id"]
    coordinator = _resolve_coordinator(hass, device_id)

    code = data["code"]
    name = data["name"]
    slot = data["slot"]
    schedule = _build_schedule(data)

    try:
        result = await coordinator.async_confirm_access_code_operation(
            lambda: coordinator.edit_access_code(
                code=code,
                name=name,
                schedule=schedule,
                slot=slot,
            )
        )
    except HomeAssistantError:
        raise
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="edit_access_code_failed",
        ) from err

    LOGGER.info(
        "Access-code edit outcome for %s: %s", coordinator.device_name, result["status"]
    )
    response = {
        "token": result["token"],
        "slot": slot,
        "name": name,
        "status": result["status"],
        "confirmation_command": result.get("command"),
    }
    if result["status"] != "confirmed":
        return response
    actual_slot = slot if slot > 0 else (result["assigned_slot"] or 0)
    if actual_slot > 0:
        await coordinator.async_track_access_code(
            slot=actual_slot,
            name=name,
            code=code,
            schedule_type=data["schedule_type"],
            enabled=True,
        )
    response["slot"] = actual_slot
    response[
        "discovery_status"
    ] = await coordinator.async_refresh_access_code_inventory(actual_slot)
    return response


async def async_handle_disable_access_code(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle disable_access_code service call.

    Only device_id and slot are required. If the code was created through HA,
    the stored code/name/schedule are used automatically. Any field can be
    overridden by providing it explicitly in the service call.
    """
    data = call.data
    device_id = data["device_id"]
    coordinator = _resolve_coordinator(hass, device_id)

    slot = data["slot"]
    code, name, schedule = _resolve_stored_code_params(coordinator, data)

    try:
        result = await coordinator.disable_access_code(
            code=code,
            name=name,
            schedule=schedule,
            slot=slot,
        )
    except HomeAssistantError:
        raise
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="disable_access_code_failed",
        ) from err

    LOGGER.info(
        "Access code slot %d disabled on %s",
        slot,
        coordinator.device_name,
    )

    # Update tracking store
    await coordinator.async_update_access_code_enabled(slot=slot, enabled=False)

    return {
        "token": result.token,
        "slot": slot,
        "name": name,
    }


async def async_handle_enable_access_code(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle enable_access_code service call.

    Only device_id and slot are required. If the code was created through HA,
    the stored code/name/schedule are used automatically. Any field can be
    overridden by providing it explicitly in the service call.
    """
    data = call.data
    device_id = data["device_id"]
    coordinator = _resolve_coordinator(hass, device_id)

    slot = data["slot"]
    code, name, schedule = _resolve_stored_code_params(coordinator, data)

    try:
        result = await coordinator.enable_access_code(
            code=code,
            name=name,
            schedule=schedule,
            slot=slot,
        )
    except HomeAssistantError:
        raise
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="enable_access_code_failed",
        ) from err

    LOGGER.info(
        "Access code slot %d enabled on %s",
        slot,
        coordinator.device_name,
    )

    # Update tracking store
    await coordinator.async_update_access_code_enabled(slot=slot, enabled=True)

    return {
        "token": result.token,
        "slot": slot,
        "name": name,
    }


async def async_handle_delete_access_code(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle delete_access_code service call."""
    data = call.data
    device_id = data["device_id"]
    coordinator = _resolve_coordinator(hass, device_id)

    slot = data["slot"]

    # The local count can omit app-created codes; let the cloud validate deletion.
    try:
        result = await coordinator.async_confirm_access_code_operation(
            lambda: coordinator.delete_access_code(slot=slot)
        )
    except HomeAssistantError:
        raise
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="delete_access_code_failed",
        ) from err

    LOGGER.info(
        "Access-code delete outcome for %s: %s",
        coordinator.device_name,
        result["status"],
    )
    response = {
        "slot": slot,
        "token": result["token"],
        "status": result["status"],
        "confirmation_command": result.get("command"),
    }
    if result["status"] != "confirmed":
        return response
    await coordinator.async_remove_access_code(slot=slot)
    response[
        "discovery_status"
    ] = await coordinator.async_refresh_access_code_inventory(slot)
    return response


async def async_handle_delete_all_access_codes(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle delete_all_access_codes service call."""
    data = call.data
    device_id = data["device_id"]
    _resolve_coordinator(hass, device_id)

    # Always blocked — deleting all codes would violate the minimum-1 rule
    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="cannot_delete_all_access_codes",
    )


async def async_handle_list_access_codes(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle list_access_codes service call."""
    data = call.data
    device_id = data["device_id"]
    coordinator = _resolve_coordinator(hass, device_id)

    codes = coordinator.access_codes
    return {
        "access_codes": [
            {
                "slot": entry["slot"],
                "name": entry["name"],
                "schedule_type": entry["schedule_type"],
                "enabled": entry["enabled"],
                "source": entry["source"],
                "created_at": entry.get("created_at"),
                "last_updated": entry.get("last_updated"),
            }
            for entry in sorted(codes.values(), key=lambda e: e["slot"])
        ],
        "total": len(codes),
    }


SERVICE_LIST_ACCESS_CODES_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
    }
)

SERVICE_CLOUD_DIAGNOSTIC_SCHEMA = SERVICE_LIST_ACCESS_CODES_SCHEMA.extend(
    {vol.Optional("use_app_endpoint", default=False): cv.boolean}
)

SERVICE_GET_ACCESS_CODE_STATUS_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("token"): vol.All(cv.string, vol.Length(min=1)),
    }
)


SERVICE_INDEXED_ACCESS_CODE_CRC_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("index"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
        vol.Optional("wait_for_update", default=False): cv.boolean,
        vol.Optional("timeout", default=20): vol.All(
            vol.Coerce(float), vol.Range(min=1, max=30)
        ),
    }
)


def _validate_discovery_range(data: dict[str, Any]) -> dict[str, Any]:
    """Keep explicit scans ordered and limited to sixteen requests."""
    if not 0 <= data["end_index"] - data["start_index"] < 16:
        raise vol.Invalid("Select an ascending range of at most 16 slots")
    return data


SERVICE_DISCOVER_ACCESS_CODES_SCHEMA = vol.Schema(
    vol.All(
        {
            vol.Required("device_id"): cv.string,
            vol.Optional("start_index", default=0): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
            vol.Optional("end_index", default=7): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=255)
            ),
            vol.Optional("timeout", default=5): vol.All(
                vol.Coerce(float), vol.Range(min=1, max=30)
            ),
        },
        _validate_discovery_range,
    )
)


def _access_code_query_error_detail(error: Exception) -> str:
    """Expose HTTP status without including request URLs, tokens, or payloads."""
    cause: BaseException | None = error
    detail = type(error).__name__
    while cause is not None:
        if isinstance(cause, ClientResponseError):
            return f"HTTP {cause.status}"
        detail = type(cause).__name__
        cause = cause.__cause__
    return detail


async def async_handle_get_access_codes(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Read the cloud access-code list rather than HA's cached metadata."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        codes = await coordinator.get_access_codes()
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_access_codes_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err
    return {"access_codes": list(codes), "total": len(codes)}


async def async_handle_get_access_code_status(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the cloud's unmodified operation-status response."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.get_access_code_status(call.data["token"])
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_access_code_status_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_access_code_crc(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the unmodified overall remote access-code CRC response."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.get_access_code_crc()
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_access_code_crc_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_discover_access_codes(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return confirmed slots from an explicitly requested range."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.async_discover_access_codes(
            call.data["start_index"],
            call.data["end_index"],
            wait_seconds=call.data["timeout"],
        )
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="discover_access_codes_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_access_code_slot_crc(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the unmodified indexed access-code CRC response."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        if call.data["wait_for_update"]:
            return await coordinator.async_capture_access_code_reply(
                coordinator.get_access_code_slot_crc,
                call.data["index"],
                field="accesscodebyindex",
                command=0x1B,
                wait_seconds=call.data["timeout"],
            )
        return await coordinator.get_access_code_slot_crc(call.data["index"])
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_access_code_slot_crc_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_access_code_block8_crc(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the unmodified indexed access-code CRC response."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        if call.data["wait_for_update"]:
            return await coordinator.async_capture_access_code_reply(
                coordinator.get_access_code_block8_crc,
                call.data["index"],
                field="accesscodeeight",
                command=0x23,
                wait_seconds=call.data["timeout"],
            )
        return await coordinator.get_access_code_block8_crc(call.data["index"])
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_access_code_block8_crc_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_access_code_block64_crc(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the unmodified indexed access-code CRC response."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        if call.data["wait_for_update"]:
            return await coordinator.async_capture_access_code_reply(
                coordinator.get_access_code_block64_crc,
                call.data["index"],
                field="accesscodesixtyfour",
                command=0x21,
                wait_seconds=call.data["timeout"],
            )
        return await coordinator.get_access_code_block64_crc(call.data["index"])
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_access_code_block64_crc_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_device_proof_of_status(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the raw cloud response for device proof-of-status."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.get_device_proof_of_status()
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_device_proof_of_status_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_firmware_info(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the raw cloud response for firmware information."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.get_firmware_info(
            use_app_endpoint=call.data["use_app_endpoint"]
        )
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_firmware_info_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_firmware_update_availability(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return availability/target metadata and cache its validated version."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        result = await coordinator.get_firmware_update_availability(
            use_app_endpoint=call.data["use_app_endpoint"]
        )
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_firmware_update_availability_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err
    coordinator.async_update_listeners()
    return result


async def async_handle_get_firmware_update_status(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the raw cloud response for firmware-update status."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.get_firmware_update_status()
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_firmware_update_status_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_automatic_update_settings(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the raw cloud response for automatic-update settings."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.get_automatic_update_settings()
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_automatic_update_settings_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_product_info(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the raw cloud response for product/sku information."""
    coordinator = _resolve_coordinator(hass, call.data["device_id"])
    try:
        return await coordinator.get_product_info(
            use_app_endpoint=call.data["use_app_endpoint"]
        )
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_product_info_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


async def async_handle_get_home_feature_support(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the raw cloud response for home/device feature support."""
    entry = _resolve_config_entry(hass, call.data["config_entry_id"])
    try:
        client = entry.runtime_data.client
        assert client.user is not None
        user_info = await client.user.get_info() or {}
        brand = (
            "Weiser"
            if str(user_info.get("brandname", "")).casefold() == "weiser"
            else "Kwikset"
        )
        # shortcut: use the private helper until aiokwikset exposes this endpoint.
        return await client._request(
            "get",
            f"{API_BASE_URL}/prod_v1/homes/{entry.data[CONF_HOME_ID]}"
            "/feature-flags/support-check",
            # Required app metadata, verified in Weiser 2.12.0's interceptor.
            headers={
                "x-app-ver": "2.12.0",
                "x-platform": "android",
                "x-app-name": brand,
            },
        )
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="get_home_feature_support_failed",
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


# =============================================================================
# Home User Management Handlers
# =============================================================================


async def _async_refresh_home_users(entry: KwiksetConfigEntry) -> None:
    """Refresh the cached home user list after a mutation."""
    try:
        entry.runtime_data.home_users = (
            await entry.runtime_data.client.home_user.get_users(  # type: ignore[attr-defined, union-attr]
                entry.data[CONF_HOME_ID]
            )
        )
    except Exception:
        LOGGER.debug("Failed to refresh home users after mutation", exc_info=True)

    # Trigger coordinator updates so sensor entities refresh
    for coordinator in entry.runtime_data.devices.values():
        coordinator.async_set_updated_data(coordinator.data)


async def async_handle_invite_user(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle invite_user service call."""
    data = call.data
    entry = _resolve_config_entry(hass, data["config_entry_id"])
    home_id = entry.data[CONF_HOME_ID]
    client = entry.runtime_data.client

    # Resolve HA device registry IDs to Kwikset device IDs
    kwikset_device_ids = _resolve_kwikset_device_ids(hass, data["allowed_devices"])

    # Build access_time if schedule/repeat provided
    access_time = _build_home_user_access_time(data)

    try:
        await client.home_user.invite_user(  # type: ignore[attr-defined, union-attr]
            home_id,
            data["email"],
            data["access_level"],
            data["nickname"],
            kwikset_device_ids,
            access_time=access_time,
        )
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invite_user_failed",
        ) from err

    # Refresh home users cache
    await _async_refresh_home_users(entry)

    LOGGER.info("Invited user %s to home %s", data["email"], home_id)
    return {"email": data["email"], "access_level": data["access_level"]}


async def async_handle_update_user(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle update_user service call."""
    data = call.data
    entry = _resolve_config_entry(hass, data["config_entry_id"])
    home_id = entry.data[CONF_HOME_ID]
    client = entry.runtime_data.client

    # Resolve HA device registry IDs to Kwikset device IDs
    kwikset_device_ids = _resolve_kwikset_device_ids(hass, data["allowed_devices"])

    # Build access_time if schedule/repeat provided
    access_time = _build_home_user_access_time(data)

    try:
        await client.home_user.update_user(  # type: ignore[attr-defined, union-attr]
            home_id,
            data["email"],
            data["access_level"],
            kwikset_device_ids,
            access_time=access_time,
        )
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="update_user_failed",
        ) from err

    # Refresh home users cache
    await _async_refresh_home_users(entry)

    LOGGER.info("Updated user %s in home %s", data["email"], home_id)
    return {"email": data["email"], "access_level": data["access_level"]}


async def async_handle_delete_user(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle delete_user service call."""
    data = call.data
    entry = _resolve_config_entry(hass, data["config_entry_id"])
    home_id = entry.data[CONF_HOME_ID]
    client = entry.runtime_data.client

    try:
        await client.home_user.delete_user(home_id, data["email"])  # type: ignore[attr-defined, union-attr]
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="delete_user_failed",
        ) from err

    # Refresh home users cache
    await _async_refresh_home_users(entry)

    LOGGER.info("Deleted user %s from home %s", data["email"], home_id)
    return {"email": data["email"]}


async def async_handle_list_users(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle list_users service call."""
    data = call.data
    entry = _resolve_config_entry(hass, data["config_entry_id"])
    home_id = entry.data[CONF_HOME_ID]
    client = entry.runtime_data.client

    try:
        users = await client.home_user.get_users(home_id)  # type: ignore[attr-defined, union-attr]
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="list_users_failed",
        ) from err

    return {
        "users": [
            {
                "name": u.get("sharedwithname", ""),
                "email": u.get("email", ""),
                "access_level": u.get("useraccesslevel", ""),
            }
            for u in users
        ],
        "total": len(users),
    }


# =============================================================================
# Lock Settings Handlers
# =============================================================================


async def async_handle_set_autolock(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Handle set_autolock service call.

    Enables or disables auto-lock on a Kwikset smart lock and, when
    enabling, optionally sets the delay in seconds. Valid delay values
    are defined by ``AUTOLOCK_DELAY_VALID``.
    """
    data = call.data
    device_id = data["device_id"]
    enabled = data["enabled"]
    delay = data.get("delay", AUTOLOCK_DELAY_DEFAULT if enabled else None)

    coordinator = _resolve_coordinator(hass, device_id)

    try:
        await coordinator.set_autolock(enabled, delay)
    except HomeAssistantError:
        raise
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="set_autolock_failed",
        ) from err

    LOGGER.info(
        "Auto-lock set to %s (delay=%s) on %s",
        enabled,
        delay if enabled else 0,
        coordinator.device_name,
    )

    return {
        "enabled": enabled,
        "delay": delay if enabled else 0,
    }


async def async_handle_test_endpoint(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Send a single experimental request and return its status and raw body."""
    method, path, target = _TEST_ENDPOINTS[call.service]
    if target == "config_entry_id":
        entry = _resolve_config_entry(hass, call.data["config_entry_id"])
        client = entry.runtime_data.client
        headers = {"x-app-ver": "2.12.0", "x-platform": "android"}
        if "{id}" in path:
            path = path.format(id=entry.data[CONF_HOME_ID])
    else:
        coordinator = _resolve_coordinator(hass, call.data["device_id"])
        client = coordinator.api_client
        path = path.format(id=coordinator.device_id)
        headers = coordinator._cloud_diagnostic_headers()
    if call.service == SERVICE_CLEAR_IN_APP_NOTIFICATION:
        path = path.format(notification_id=quote(call.data["notification_id"], safe=""))
    base = (
        APP_API_BASE_URL if call.data["use_app_endpoint"] else f"{API_BASE_URL}/prod_v1"
    )
    try:
        async with asyncio.timeout(AUTH_CALL_TIMEOUT_SECONDS):
            await client.async_check_token()
            if client.websession is None or not client.id_token:
                raise HomeAssistantError(  # noqa: TRY301
                    "Authenticated cloud session unavailable"
                )
            headers["Authorization"] = f"Bearer {client.id_token}"
            kwargs = {"json": call.data["payload"]} if method == "patch" else {}
            if call.service == SERVICE_GET_DEVICE_HISTORY:
                kwargs["params"] = {"top": call.data["top"]}
            elif call.data.get("query"):
                kwargs["params"] = call.data["query"]
            # Bypass the library helper's automatic retries and JSON-only replies.
            async with client.websession.request(
                method,
                f"{base}/{path}",
                headers=headers,
                allow_redirects=False,
                **kwargs,
            ) as response:
                response.raise_for_status()
                if not 200 <= response.status < 300:
                    raise ClientResponseError(  # noqa: TRY301
                        response.request_info,
                        response.history,
                        status=response.status,
                    )
                body = await response.text()
                try:
                    result = json.loads(body) if body else None
                except ValueError:
                    result = body
                return {"http_status": response.status, "response": result}
    except Exception as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=(
                "test_endpoint_read_failed"
                if method == "get"
                else "test_endpoint_failed"
            ),
            translation_placeholders={
                "error_detail": _access_code_query_error_detail(err)
            },
        ) from err


# =============================================================================
# Service Registration
# =============================================================================

_SERVICE_HANDLERS: list[tuple[str, vol.Schema, Any, SupportsResponse]] = [
    *[
        (
            action,
            _test_endpoint_schema(action),
            async_handle_test_endpoint,
            SupportsResponse.ONLY,
        )
        for action in _TEST_ENDPOINTS
    ],
    (
        SERVICE_GET_FIRMWARE_UPDATE_AVAILABILITY,
        SERVICE_CLOUD_DIAGNOSTIC_SCHEMA,
        async_handle_get_firmware_update_availability,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_DISCOVER_ACCESS_CODES,
        SERVICE_DISCOVER_ACCESS_CODES_SCHEMA,
        async_handle_discover_access_codes,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_ACCESS_CODE_BLOCK64_CRC,
        SERVICE_INDEXED_ACCESS_CODE_CRC_SCHEMA,
        async_handle_get_access_code_block64_crc,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_ACCESS_CODE_BLOCK8_CRC,
        SERVICE_INDEXED_ACCESS_CODE_CRC_SCHEMA,
        async_handle_get_access_code_block8_crc,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_ACCESS_CODE_SLOT_CRC,
        SERVICE_INDEXED_ACCESS_CODE_CRC_SCHEMA,
        async_handle_get_access_code_slot_crc,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_HOME_FEATURE_SUPPORT,
        SERVICE_LIST_USERS_SCHEMA,
        async_handle_get_home_feature_support,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_PRODUCT_INFO,
        SERVICE_CLOUD_DIAGNOSTIC_SCHEMA,
        async_handle_get_product_info,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_AUTOMATIC_UPDATE_SETTINGS,
        SERVICE_LIST_ACCESS_CODES_SCHEMA,
        async_handle_get_automatic_update_settings,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_FIRMWARE_UPDATE_STATUS,
        SERVICE_LIST_ACCESS_CODES_SCHEMA,
        async_handle_get_firmware_update_status,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_FIRMWARE_INFO,
        SERVICE_CLOUD_DIAGNOSTIC_SCHEMA,
        async_handle_get_firmware_info,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_DEVICE_PROOF_OF_STATUS,
        SERVICE_LIST_ACCESS_CODES_SCHEMA,
        async_handle_get_device_proof_of_status,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_ACCESS_CODES,
        SERVICE_LIST_ACCESS_CODES_SCHEMA,
        async_handle_get_access_codes,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_ACCESS_CODE_CRC,
        SERVICE_LIST_ACCESS_CODES_SCHEMA,
        async_handle_get_access_code_crc,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_ACCESS_CODE_STATUS,
        SERVICE_GET_ACCESS_CODE_STATUS_SCHEMA,
        async_handle_get_access_code_status,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_CREATE_ACCESS_CODE,
        SERVICE_CREATE_ACCESS_CODE_SCHEMA,
        async_handle_create_access_code,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_EDIT_ACCESS_CODE,
        SERVICE_EDIT_ACCESS_CODE_SCHEMA,
        async_handle_edit_access_code,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DISABLE_ACCESS_CODE,
        SERVICE_DISABLE_ACCESS_CODE_SCHEMA,
        async_handle_disable_access_code,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_ENABLE_ACCESS_CODE,
        SERVICE_ENABLE_ACCESS_CODE_SCHEMA,
        async_handle_enable_access_code,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_ACCESS_CODE,
        SERVICE_DELETE_ACCESS_CODE_SCHEMA,
        async_handle_delete_access_code,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_ALL_ACCESS_CODES,
        SERVICE_DELETE_ALL_ACCESS_CODES_SCHEMA,
        async_handle_delete_all_access_codes,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_LIST_ACCESS_CODES,
        SERVICE_LIST_ACCESS_CODES_SCHEMA,
        async_handle_list_access_codes,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_INVITE_USER,
        SERVICE_INVITE_USER_SCHEMA,
        async_handle_invite_user,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_UPDATE_USER,
        SERVICE_UPDATE_USER_SCHEMA,
        async_handle_update_user,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_USER,
        SERVICE_DELETE_USER_SCHEMA,
        async_handle_delete_user,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_LIST_USERS,
        SERVICE_LIST_USERS_SCHEMA,
        async_handle_list_users,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_SET_AUTOLOCK,
        SERVICE_SET_AUTOLOCK_SCHEMA,
        async_handle_set_autolock,
        SupportsResponse.OPTIONAL,
    ),
]


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register access code and home user management services.

    Only registers services once, even if multiple config entries exist.
    """
    if hass.services.has_service(DOMAIN, SERVICE_CREATE_ACCESS_CODE):
        return

    for service_name, schema, handler, response_type in _SERVICE_HANDLERS:
        hass.services.async_register(
            DOMAIN,
            service_name,
            functools.partial(handler, hass),
            schema=schema,
            supports_response=response_type,
        )

    LOGGER.debug("Access code and home user services registered")


@callback
def async_unload_services(hass: HomeAssistant) -> None:
    """Unregister access code and home user management services.

    Should only be called when the last config entry is unloaded.
    """
    for service_name, _, _, _ in _SERVICE_HANDLERS:
        hass.services.async_remove(DOMAIN, service_name)

    LOGGER.debug("Access code and home user services unregistered")
