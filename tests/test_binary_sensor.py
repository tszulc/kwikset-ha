"""Verify physical door position from polling, push updates, and HA entities."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kwikset import _async_update_devices
from custom_components.kwikset.const import DOMAIN
from custom_components.kwikset.const import WEBSOCKET_FALLBACK_POLL_INTERVAL
from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator

from .conftest import MOCK_DEVICE_ID
from .conftest import MOCK_DEVICE_ID_2
from .conftest import MOCK_DEVICE_INFO
from .conftest import MOCK_DEVICE_INFO_2
from .conftest import MOCK_DEVICE_NAME
from .conftest import MOCK_DEVICES

# Only non-sensitive fields needed from the user's closed/open diagnostics.
DOOR_INFO = {
    **MOCK_DEVICE_INFO,
    "modelnumber": "HALO-03-00",
    "doorstatus": "Unlocked",
    "doorposition": "closed",
    "isdoorstatusenabled": "true",
    "doorsettings": "enabled",
    "dooropenedtime": 0,
}


@pytest.fixture
async def door_coordinator(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry: MockConfigEntry,
) -> KwiksetDeviceDataUpdateCoordinator:
    """Create a coordinator using the confirmed door-position response shape."""
    mock_api.device.get_device_info.return_value = dict(DOOR_INFO)
    coordinator = KwiksetDeviceDataUpdateCoordinator(
        hass,
        mock_api,
        MOCK_DEVICE_ID,
        MOCK_DEVICE_NAME,
        30,
        config_entry=mock_config_entry,
    )
    await coordinator.async_config_entry_first_refresh()
    return coordinator


async def test_polling_distinguishes_door_position_from_deadbolt(
    door_coordinator: KwiksetDeviceDataUpdateCoordinator, mock_api: MagicMock
) -> None:
    """Replay the closed/open diagnostic fields while the bolt stays unlocked."""
    assert door_coordinator.supports_door_sensor
    assert door_coordinator.door_open is False
    assert door_coordinator.status == "Unlocked"
    mock_api.device.get_device_info.return_value = {
        **DOOR_INFO,
        "doorposition": "opened",
        "dooropenedtime": 1,
    }

    await door_coordinator.async_refresh()

    assert door_coordinator.door_open is True
    assert door_coordinator.status == "Unlocked"


@pytest.mark.parametrize("position", [None, "unknown", "", 123])
async def test_unknown_position_never_means_closed(
    door_coordinator: KwiksetDeviceDataUpdateCoordinator,
    mock_api: MagicMock,
    position: object,
) -> None:
    mock_api.device.get_device_info.return_value = {
        **DOOR_INFO,
        "doorposition": position,
    }

    await door_coordinator.async_refresh()

    assert door_coordinator.door_open is None


@pytest.mark.parametrize("enabled", [False, "false"])
async def test_disabled_sensor_does_not_report_a_stale_closed_position(
    door_coordinator: KwiksetDeviceDataUpdateCoordinator,
    mock_api: MagicMock,
    enabled: bool | str,
) -> None:
    mock_api.device.get_device_info.return_value = {
        **DOOR_INFO,
        "isdoorstatusenabled": enabled,
    }

    await door_coordinator.async_refresh()

    assert door_coordinator.door_open is None


async def test_push_updates_and_null_fields(
    door_coordinator: KwiksetDeviceDataUpdateCoordinator,
) -> None:
    door_coordinator.handle_realtime_event({"doorposition": "opened"})
    assert door_coordinator.door_open is True
    door_coordinator.handle_realtime_event(
        {"doorposition": None, "isdoorstatusenabled": None, "batterypercentage": 70}
    )
    assert door_coordinator.door_open is True
    door_coordinator.handle_realtime_event({"doorposition": "closed"})
    assert door_coordinator.door_open is False
    door_coordinator.handle_realtime_event({"isdoorstatusenabled": "false"})
    assert door_coordinator.door_open is None
    door_coordinator.handle_realtime_event({"isdoorstatusenabled": "true"})
    assert door_coordinator.door_open is False


async def test_entity_registration_updates_and_availability(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = dict(DOOR_INFO)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID}_door_position"
    )
    lock_id = registry.async_get_entity_id("lock", DOMAIN, f"{MOCK_DEVICE_ID}_lock")
    assert entity_id is not None
    assert lock_id is not None
    assert (
        registry.async_get(entity_id).device_id == registry.async_get(lock_id).device_id
    )
    assert hass.states.get(entity_id).state == "off"
    assert hass.states.get(entity_id).attributes["device_class"] == "door"
    coordinator = entry.runtime_data.devices[MOCK_DEVICE_ID]

    coordinator.handle_realtime_event({"doorposition": "opened"})
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on"
    assert hass.states.get(lock_id).state == "unlocked"

    coordinator.handle_realtime_event({"doorposition": "unknown"})
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "unknown"

    coordinator.async_set_update_error(RuntimeError("Device offline"))
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "unavailable"


async def test_supported_locks_keep_user_polling_with_websocket(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    entry = mock_config_entry_not_setup
    mock_api.device.get_device_info.side_effect = lambda device_id: (
        dict(DOOR_INFO) if device_id == MOCK_DEVICE_ID else dict(MOCK_DEVICE_INFO_2)
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    door = entry.runtime_data.devices[MOCK_DEVICE_ID]
    other = entry.runtime_data.devices[MOCK_DEVICE_ID_2]
    assert entry.runtime_data.websocket_subscribed
    assert door.update_interval == timedelta(seconds=30)
    assert other.update_interval == timedelta(seconds=WEBSOCKET_FALLBACK_POLL_INTERVAL)
    registry = er.async_get(hass)
    assert (
        registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID_2}_door_position"
        )
        is None
    )

    hass.config_entries.async_update_entry(entry, options={"refresh_interval": 45})
    await hass.async_block_till_done()
    assert door.update_interval == timedelta(seconds=45)
    assert other.update_interval == timedelta(seconds=WEBSOCKET_FALLBACK_POLL_INTERVAL)

    mock_api.subscriptions.set_on_disconnect.call_args[0][0]()
    assert other.update_interval == timedelta(seconds=45)
    mock_api.subscriptions.set_on_reconnect.call_args[0][0]()
    await hass.async_block_till_done()
    assert door.update_interval == timedelta(seconds=45)
    assert other.update_interval == timedelta(seconds=WEBSOCKET_FALLBACK_POLL_INTERVAL)


async def test_dynamic_device_discovery_adds_sensor_once(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.side_effect = lambda device_id: (
        dict(DOOR_INFO) if device_id == MOCK_DEVICE_ID_2 else dict(MOCK_DEVICE_INFO)
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert not hass.states.async_entity_ids("binary_sensor")

    mock_api.device.get_devices.return_value = list(MOCK_DEVICES)
    await _async_update_devices(hass, entry)
    await hass.async_block_till_done()
    assert (
        registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID_2}_door_position"
        )
        is not None
    )

    hass.bus.async_fire(f"{DOMAIN}_new_device", {})
    await hass.async_block_till_done()
    assert len(hass.states.async_entity_ids("binary_sensor")) == 1


async def test_failed_discovery_retries_before_registering_sensor(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    def device_info(device_id: str) -> dict:
        if device_id == MOCK_DEVICE_ID_2:
            raise ValueError("New device is not ready")
        return dict(MOCK_DEVICE_INFO)

    mock_api.device.get_devices.return_value = list(MOCK_DEVICES)
    mock_api.device.get_device_info.side_effect = device_info
    await _async_update_devices(hass, entry)
    await hass.async_block_till_done()
    assert MOCK_DEVICE_ID_2 not in entry.runtime_data.devices
    assert MOCK_DEVICE_ID_2 not in entry.runtime_data.known_devices
    assert not hass.states.async_entity_ids("binary_sensor")

    mock_api.device.get_device_info.side_effect = lambda device_id: (
        dict(DOOR_INFO) if device_id == MOCK_DEVICE_ID_2 else dict(MOCK_DEVICE_INFO)
    )
    await _async_update_devices(hass, entry)
    await hass.async_block_till_done()
    assert MOCK_DEVICE_ID_2 in entry.runtime_data.devices
    assert len(hass.states.async_entity_ids("binary_sensor")) == 1


@pytest.mark.parametrize("status", ["Unlocked", "Unlocking", "Jammed", "Unknown"])
async def test_locked_door_debounce(
    status: str,
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    """Filter short openings without delaying closing or an unlock."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = {**DOOR_INFO, "doorstatus": "Locked"}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID}_door_position"
    )
    assert entity_id
    coordinator = entry.runtime_data.devices[MOCK_DEVICE_ID]
    push = coordinator.handle_realtime_event

    async def configure(seconds: int) -> None:
        flow = hass.config_entries.options
        first = await flow.async_init(entry.entry_id)
        second = await flow.async_configure(
            first["flow_id"], {"door_lock": MOCK_DEVICE_ID}
        )
        assert second["step_id"] == "debounce"
        await flow.async_configure(second["flow_id"], {"seconds": seconds})
        await hass.async_block_till_done()

    push({"doorposition": "opened"})
    assert hass.states.get(entity_id).state == "on"
    push({"doorposition": "closed"})
    await configure(90)
    with patch("custom_components.kwikset.binary_sensor.async_call_later") as timer:
        push({"doorposition": "opened"})
        assert coordinator.door_open is True
        assert hass.states.get(entity_id).state == "off"
        push({"doorposition": "closed"})
        timer.return_value.assert_called_once()
        timer.reset_mock()
        push({"doorposition": "opened"})
        push({"doorposition": "opened"})
        timer.assert_called_once()
        assert timer.call_args.args[1] == 90
        timer.call_args.args[2](None)
        assert hass.states.get(entity_id).state == "on"
        coordinator.async_set_update_error(RuntimeError("Device offline"))
        assert hass.states.get(entity_id).state == "unavailable"
        coordinator.async_set_updated_data(coordinator.data)
        assert hass.states.get(entity_id).state == "on"
        push({"doorposition": "closed"})
        assert hass.states.get(entity_id).state == "off"
        push({"doorposition": "opened"})
        push({"doorstatus": status})
        timer.return_value.assert_called_once()
        assert hass.states.get(entity_id).state == "on"
        await hass.async_block_till_done()
        push({"doorstatus": "Locked", "doorposition": "closed"})
        await hass.async_block_till_done()
        push({"doorposition": "opened"})
        await configure(0)
        assert hass.states.get(entity_id).state == "on"


async def test_debounce_is_per_lock(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    """A pending timer on one lock cannot delay another lock."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = list(MOCK_DEVICES)
    mock_api.device.get_device_info.return_value = {**DOOR_INFO, "doorstatus": "Locked"}
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "door_debounce": {MOCK_DEVICE_ID: 60}}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    with patch("custom_components.kwikset.binary_sensor.async_call_later") as timer:
        for key, expected in [(MOCK_DEVICE_ID, "off"), (MOCK_DEVICE_ID_2, "on")]:
            device = entry.runtime_data.devices[key]
            device.handle_realtime_event({"doorposition": "opened"})
            entity_id = er.async_get(hass).async_get_entity_id(
                "binary_sensor", DOMAIN, f"{key}_door_position"
            )
            assert entity_id
            assert hass.states.get(entity_id).state == expected
        first = entry.runtime_data.devices[MOCK_DEVICE_ID]
        first.async_set_update_error(RuntimeError("Device offline"))
        timer.return_value.assert_called_once()
        timer.reset_mock()
        first.async_set_updated_data(first.data)
        assert timer.call_args.args[1] == 60
        timer.assert_called_once()
        assert await hass.config_entries.async_unload(entry.entry_id)
        timer.return_value.assert_called_once()


async def test_unlock_command_releases_pending_opening(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    """Release before cloud confirmation and resume filtering after a failed command."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = {**DOOR_INFO, "doorstatus": "Locked"}
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "door_debounce": {MOCK_DEVICE_ID: 60}}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    door = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID}_door_position"
    )
    lock = registry.async_get_entity_id("lock", DOMAIN, f"{MOCK_DEVICE_ID}_lock")
    assert door
    assert lock
    device = entry.runtime_data.devices[MOCK_DEVICE_ID]
    device.handle_realtime_event({"doorposition": "opened"})
    assert hass.states.get(door).state == "off"

    async def reject_unlock() -> None:
        assert hass.states.get(door).state == "on"
        raise RuntimeError("Command rejected")

    with (
        patch.object(device, "unlock", reject_unlock),
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call(
            "lock", "unlock", {"entity_id": lock}, blocking=True
        )
    assert hass.states.get(door).state == "on"
    device.handle_realtime_event({"doorposition": "closed"})
    device.handle_realtime_event({"doorposition": "opened"})
    assert hass.states.get(door).state == "off"
    device.handle_realtime_event({"doorposition": "closed"})

    with patch.object(device, "unlock"):
        await hass.services.async_call(
            "lock", "unlock", {"entity_id": lock}, blocking=True
        )
    device.handle_realtime_event({"doorstatus": "Unlocked"})
    # A stale locked reply during the lock's confirmation hold must not
    # suppress a new opening while HA still reports the deadbolt unlocked.
    device.handle_realtime_event({"doorstatus": "Locked", "doorposition": "opened"})
    assert hass.states.get(lock).state == "unlocked"
    assert hass.states.get(door).state == "on"

    with patch.object(device, "lock"):
        await hass.services.async_call(
            "lock", "lock", {"entity_id": lock}, blocking=True
        )
    device.handle_realtime_event({"doorstatus": "Locked", "doorposition": "closed"})
    device.handle_realtime_event({"doorstatus": "Unlocked"})
    assert hass.states.get(lock).state == "locked"
    with patch.object(device, "unlock"):
        await hass.services.async_call(
            "lock", "unlock", {"entity_id": lock}, blocking=True
        )
    assert hass.states.get(lock).state == "unlocking"


async def test_door_debounce_startup_and_delay_change(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    """Apply the saved delay on startup and replace a pending timer on edits."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = {
        **DOOR_INFO,
        "doorstatus": "Locked",
        "doorposition": "opened",
    }

    def set_delay(seconds: int) -> None:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, "door_debounce": {MOCK_DEVICE_ID: seconds}}
        )

    set_delay(60)
    with patch("custom_components.kwikset.binary_sensor.async_call_later") as timer:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        timer.assert_called_once()
        assert timer.call_args.args[1] == 60
        cancel = timer.return_value
        timer.reset_mock(return_value=True)
        set_delay(90)
        await hass.async_block_till_done()
        cancel.assert_called_once()
        timer.assert_called_once()
        assert timer.call_args.args[1] == 90
        entry.runtime_data.devices[MOCK_DEVICE_ID].handle_realtime_event(
            {"doorposition": "closed"}
        )


async def test_unknown_position_interrupts_only_unconfirmed_openings(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
) -> None:
    """Unknown breaks continuity but cannot establish a confirmed door closed."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = {**DOOR_INFO, "doorstatus": "Locked"}
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "door_debounce": {MOCK_DEVICE_ID: 60}}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    door = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{MOCK_DEVICE_ID}_door_position"
    )
    assert door
    push = entry.runtime_data.devices[MOCK_DEVICE_ID].handle_realtime_event
    with patch("custom_components.kwikset.binary_sensor.async_call_later") as timer:
        push({"doorposition": "opened"})
        push({"doorposition": "unknown"})
        timer.return_value.assert_called_once()
        assert hass.states.get(door).state == "unknown"
        timer.reset_mock()
        push({"doorposition": "opened"})
        timer.assert_called_once()
        assert hass.states.get(door).state == "off"
        timer.call_args.args[2](None)
        push({"doorposition": "unknown"})
        assert hass.states.get(door).state == "unknown"
        push({"doorposition": "opened"})
        assert hass.states.get(door).state == "on"
        timer.assert_called_once()
