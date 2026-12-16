"""Device lifecycles during a running config entry."""

import asyncio
from datetime import timedelta

from homeassistant.helpers import entity_registry as er

from custom_components.kwikset import _async_update_devices
from custom_components.kwikset.const import WEBSOCKET_FALLBACK_POLL_INTERVAL

from .conftest import MOCK_DEVICE_ID
from .conftest import MOCK_DEVICE_ID_2
from .conftest import MOCK_DEVICE_INFO
from .conftest import MOCK_DEVICES
from .conftest import MOCK_HOME_ID


async def test_rediscovered_lock_rebinds_all_entities(
    hass, mock_api, mock_config_entry_not_setup
):
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = list(MOCK_DEVICES)
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwareupdateavailable": False,
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)

    def active_entities():
        return {
            item.entity_id
            for item in er.async_entries_for_config_entry(registry, entry.entry_id)
            if item.unique_id.startswith(MOCK_DEVICE_ID_2 + "_")
            and hass.states.get(item.entity_id)
        }

    before = active_entities()
    assert {name.split(".")[0] for name in before} == {
        "lock",
        "sensor",
        "switch",
        "binary_sensor",
        "update",
        "event",
    }
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    await _async_update_devices(hass, entry)
    await hass.async_block_till_done()
    assert not active_entities()
    mock_api.device.get_devices.return_value = list(MOCK_DEVICES)
    await _async_update_devices(hass, entry)
    await hass.async_block_till_done()
    assert active_entities() == before
    assert entry.runtime_data.devices[MOCK_DEVICE_ID_2].update_interval == timedelta(
        seconds=WEBSOCKET_FALLBACK_POLL_INTERVAL
    )


async def test_late_firmware_capability(hass, mock_api, mock_config_entry_not_setup):
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = dict(MOCK_DEVICE_INFO)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.states.async_entity_ids("update")
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwareupdateavailable": False,
    }
    for _ in range(2):
        await entry.runtime_data.devices[MOCK_DEVICE_ID].async_refresh()
        await hass.async_block_till_done()
    assert len(hass.states.async_entity_ids("update")) == 1
    assert len(hass.states.async_entity_ids("binary_sensor")) == 1


async def test_pending_refresh_cannot_restore_removed_firmware_entities(
    hass, mock_api, mock_config_entry_not_setup
):
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = list(MOCK_DEVICES)
    mock_api.device.get_device_info.return_value = dict(MOCK_DEVICE_INFO)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    co = entry.runtime_data.devices[MOCK_DEVICE_ID_2]
    started = asyncio.Event()
    finish = asyncio.Event()

    async def slow(_device_id):
        started.set()
        await finish.wait()
        return {**MOCK_DEVICE_INFO, "firmwareupdateavailable": False}

    mock_api.device.get_device_info.side_effect = slow
    task = asyncio.create_task(co.async_refresh())
    await started.wait()
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    await _async_update_devices(hass, entry)
    await hass.async_block_till_done()
    finish.set()
    await task
    await hass.async_block_till_done()
    assert not hass.states.async_entity_ids("update")
    assert not hass.states.async_entity_ids("binary_sensor")


async def test_home_count_survives_first_lock_removal(
    hass, mock_api, mock_config_entry_not_setup
):
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = list(MOCK_DEVICES)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", "kwikset", f"{MOCK_HOME_ID}_home_user_count"
    )
    assert entity_id
    for users, devices in enumerate((MOCK_DEVICES[1:], [], MOCK_DEVICES)):
        mock_api.device.get_devices.return_value = list(devices)
        mock_api.home_user.get_users.return_value = [{}] * users
        await _async_update_devices(hass, entry)
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == str(users)
        assert registry.async_get(entity_id).device_id is None


async def test_home_count_requires_successful_lookup(
    hass, mock_api, mock_config_entry_not_setup
):
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = []
    mock_api.home_user.get_users.side_effect = [
        TimeoutError(),
        [],
        [{}],
        TimeoutError(),
    ]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", "kwikset", f"{MOCK_HOME_ID}_home_user_count"
    )
    assert hass.states.get(entity_id).state == "unknown"
    for expected in ("0", "1", "1"):
        await _async_update_devices(hass, entry)
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == expected
