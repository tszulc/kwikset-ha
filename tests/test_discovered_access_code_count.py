"""Confirmed remote slots contribute to the existing access-code inventory."""

from copy import deepcopy
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from custom_components.kwikset.const import DOMAIN
from custom_components.kwikset.const import STORAGE_KEY
from custom_components.kwikset.const import STORAGE_VERSION

from .conftest import MOCK_DEVICE_ID
from .test_access_code_discovery import _frame
from .test_services import _setup_entry_with_device


async def test_coordinator_uses_shared_empty_metadata_store(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    assert coordinator._access_code_store_data is hass.data[DOMAIN]["access_code_data"]


def _capture(index: int, name: str = "Test user") -> dict:
    return {
        "returned_index": index,
        "status": "received",
        "reply": {"accesscodebyindex": _frame(index, name), "issyncsuccess": True},
    }


async def test_discovery_updates_sensor_and_persists_without_pins(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.async_capture_access_code_reply = AsyncMock(
        side_effect=[_capture(index) for index in range(1, 7)]
    )
    result = await hass.services.async_call(
        DOMAIN,
        "discover_access_codes",
        {"device_id": device_id, "start_index": 1, "end_index": 6},
        blocking=True,
        return_response=True,
    )
    await hass.async_block_till_done()
    assert result["confirmed_count"] == coordinator.total_access_codes == 6
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{MOCK_DEVICE_ID}_access_code_count"
    )
    state = hass.states.get(entity_id)
    assert state.state == "6"
    assert state.attributes["occupied_slots"] == list(range(1, 7))
    assert all(
        entry["source"] == "device" for entry in state.attributes["access_codes"]
    )
    store_data = await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_load()
    assert len([k for k in store_data[MOCK_DEVICE_ID] if k.isdecimal()]) == 6
    assert all(
        entry["code"] == ""
        for k, entry in store_data[MOCK_DEVICE_ID].items()
        if k.isdecimal()
    )
    assert coordinator.get_tracked_code(1) is None

    await coordinator.async_refresh()
    assert coordinator.total_access_codes == 6
    entry_id = coordinator.config_entry.entry_id
    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    restored = hass.config_entries.async_get_entry(entry_id).runtime_data.devices[
        MOCK_DEVICE_ID
    ]
    assert restored.total_access_codes == 6
    assert restored.discovered_access_code_count == 6
    assert restored.access_codes[1]["source"] == "device"


@pytest.mark.parametrize(
    "status",
    [
        "unavailable",
        "timed_out",
        "missing_token",
        "unrecognized_reply",
        "index_mismatch",
        "sync_failed",
    ],
)
async def test_incomplete_rescan_preserves_known_slot(
    hass: HomeAssistant, mock_api: MagicMock, status: str
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.async_capture_access_code_reply = AsyncMock(return_value=_capture(4))
    await coordinator.async_discover_access_codes(4, 4, wait_seconds=1)
    original = deepcopy(coordinator.access_codes)
    # No successful decoded reply is available for this rescan.
    coordinator.async_capture_access_code_reply = AsyncMock(
        return_value={
            "returned_index": None,
            "status": status,
            "reply": None,
        }
    )
    result = await coordinator.async_discover_access_codes(4, 4, wait_seconds=1)
    assert result["confirmed_count"] == 0
    assert coordinator.access_codes == original
    assert coordinator.discovered_access_code_count == (
        0 if status == "unavailable" else 1
    )


async def test_discovery_preserves_ha_metadata_and_updates_device_name(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    await coordinator.async_track_access_code(
        slot=1, name="HA name", code="0000", schedule_type="all_day"
    )
    original = deepcopy(coordinator.access_codes[1])
    coordinator.async_capture_access_code_reply = AsyncMock(
        side_effect=[_capture(1, "Cloud name"), _capture(2), _capture(2, "Renamed")]
    )
    await coordinator.async_discover_access_codes(1, 2, wait_seconds=1)
    await coordinator.async_discover_access_codes(2, 2, wait_seconds=1)
    assert coordinator.total_access_codes == 2
    assert coordinator.access_codes[1] == original
    assert coordinator.access_codes[2]["name"] == "Renamed"


async def test_successful_ha_delete_removes_discovered_slot(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.async_capture_access_code_reply = AsyncMock(return_value=_capture(4))
    await coordinator.async_discover_access_codes(4, 4, wait_seconds=1)
    assert coordinator.total_access_codes == 1
    await hass.services.async_call(
        DOMAIN,
        "delete_access_code",
        {"device_id": device_id, "slot": 4},
        blocking=True,
        return_response=True,
    )
    assert coordinator.total_access_codes == 0


async def test_failed_delete_preserves_discovered_slot(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.async_capture_access_code_reply = AsyncMock(return_value=_capture(4))
    await coordinator.async_discover_access_codes(4, 4, wait_seconds=1)
    mock_api._request.side_effect = ValueError("Cloud failure")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "delete_access_code",
            {"device_id": device_id, "slot": 4},
            blocking=True,
            return_response=True,
        )
    assert coordinator.total_access_codes == 1


async def test_aborted_scan_does_not_merge_partial_results(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.async_capture_access_code_reply = AsyncMock(
        side_effect=[_capture(1), ValueError("Cloud failure")]
    )
    with pytest.raises(ValueError, match="Cloud failure"):
        await coordinator.async_discover_access_codes(1, 2, wait_seconds=1)
    assert coordinator.total_access_codes == 0


async def test_discovery_count_ignores_stale_ha_slot_but_retains_pin_metadata(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, co = await _setup_entry_with_device(hass, mock_api)
    await co.async_track_access_code(
        slot=7, name="Stale", code="0000", schedule_type="all_day"
    )
    assert co.discovered_access_code_count is None
    co.async_capture_access_code_reply = AsyncMock(
        side_effect=[
            {
                "status": "received",
                "returned_index": i,
                "reply": {"accesscodebyindex": _frame(i), "issyncsuccess": True},
            }
            for i in range(1, 7)
        ]
        + [{"status": "unavailable", "returned_index": None, "reply": None}]
    )
    await co.async_discover_access_codes(1, 7, wait_seconds=1)
    assert co.total_access_codes == 7
    assert co.discovered_access_code_count == 6

    assert sorted(co.discovered_access_codes) == list(range(1, 7))
    assert co.get_tracked_code(7)["code"] == "0000"
    await co.async_refresh()
    assert co.discovered_access_code_count == 6


async def test_initial_timeouts_leave_inventory_unknown(hass, mock_api):
    _, co = await _setup_entry_with_device(hass, mock_api)
    co.async_capture_access_code_reply = AsyncMock(
        return_value={"returned_index": None, "status": "timed_out", "reply": None}
    )
    await co.async_discover_access_codes(1, 2, wait_seconds=1)
    assert co.discovered_access_code_count is None
    assert "__discovery" not in co._access_code_store_data.get(co.device_id, {})
