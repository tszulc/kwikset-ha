"""Expose vendor metadata without querying the separate SKU/firmware APIs."""

from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kwikset.const import DOMAIN

from .conftest import MOCK_DEVICE_ID
from .conftest import MOCK_DEVICE_INFO
from .conftest import MOCK_DEVICES


async def test_metadata_entities_update_from_device_info(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    """Report SKU and update availability, preserving unknown and offline states."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    info = {**MOCK_DEVICE_INFO, "sku": "TEST-SKU", "firmwareupdateavailable": False}
    mock_api.device.get_device_info.return_value = info
    mock_api._request = AsyncMock()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    sku_id = registry.async_get_entity_id("sensor", DOMAIN, f"{MOCK_DEVICE_ID}_sku")
    update_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID}_firmware_update_available"
    )
    assert sku_id is not None
    assert update_id is not None
    assert (
        registry.async_get(sku_id).device_id == registry.async_get(update_id).device_id
    )
    assert hass.states.get(sku_id).state == "TEST-SKU"
    assert hass.states.get(update_id).state == "off"
    assert hass.states.get(update_id).attributes["device_class"] == "update"
    coordinator = entry.runtime_data.devices[MOCK_DEVICE_ID]
    mock_api.device.get_device_info.return_value = {
        **info,
        "sku": "NEW-SKU",
        "firmwareupdateavailable": True,
    }
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(sku_id).state == "NEW-SKU"
    assert hass.states.get(update_id).state == "on"
    mock_api.device.get_device_info.return_value = dict(MOCK_DEVICE_INFO)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(sku_id).state == "unknown"
    assert hass.states.get(update_id).state == "unknown"
    assert len(mock_api._request.call_args_list) == 1
    assert mock_api._request.call_args.args[1].endswith("/otau")
    coordinator.async_set_update_error(RuntimeError("offline"))
    await hass.async_block_till_done()
    assert hass.states.get(sku_id).state == "unavailable"
    assert hass.states.get(update_id).state == "unavailable"


@pytest.mark.parametrize("value", [None, "unknown", "", 3])
async def test_unknown_update_flag_has_no_update_entity(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
    value: object,
) -> None:
    """Do not infer update support from a missing or unrecognized flag."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwareupdateavailable": value,
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.devices[MOCK_DEVICE_ID].firmware_update_available is None
    assert (
        er.async_get(hass).async_get_entity_id(
            "update", DOMAIN, f"{MOCK_DEVICE_ID}_firmware"
        )
        is None
    )
    assert (
        er.async_get(hass).async_get_entity_id(
            "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID}_firmware_update_available"
        )
        is None
    )
