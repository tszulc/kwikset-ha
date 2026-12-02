"""Expose physical door position and vendor firmware-update availability."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import Event
from homeassistant.core import HomeAssistant
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .const import PARALLEL_UPDATES as _PARALLEL_UPDATES
from .entity import KwiksetEntity

if TYPE_CHECKING:
    from . import KwiksetConfigEntry
    from .device import KwiksetDeviceDataUpdateCoordinator

PARALLEL_UPDATES: int = _PARALLEL_UPDATES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KwiksetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add door sensors for supported locks, including newly discovered devices."""
    devices = entry.runtime_data.devices
    known_ids: set[str] = set()

    @callback
    def _async_add_new_devices(_event: Event | None = None) -> None:
        new_ids = set(devices) - known_ids
        async_add_entities(
            KwiksetDoorSensor(devices[device_id])
            for device_id in new_ids
            if devices[device_id].supports_door_sensor
        )
        async_add_entities(
            KwiksetFirmwareUpdateSensor(devices[device_id])
            for device_id in new_ids
            if devices[device_id].firmware_update_available is not None
        )
        known_ids.update(new_ids)

    _async_add_new_devices()
    entry.async_on_unload(
        hass.bus.async_listen(f"{DOMAIN}_new_device", _async_add_new_devices)
    )


class KwiksetFirmwareUpdateSensor(KwiksetEntity, BinarySensorEntity):
    """Report update availability without offering firmware installation."""

    _attr_device_class = BinarySensorDeviceClass.UPDATE
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "firmware_update_available"

    def __init__(self, coordinator: KwiksetDeviceDataUpdateCoordinator) -> None:
        """Attach the read-only update indicator to its lock."""
        super().__init__("firmware_update_available", coordinator)

    @property
    def is_on(self) -> bool | None:
        """Return the cloud's explicit availability flag."""
        return self.coordinator.firmware_update_available


class KwiksetDoorSensor(KwiksetEntity, BinarySensorEntity):
    """Report Open/Closed independently of the deadbolt's Locked/Unlocked state."""

    _attr_device_class = BinarySensorDeviceClass.DOOR
    _attr_translation_key = "door_position"

    def __init__(self, coordinator: KwiksetDeviceDataUpdateCoordinator) -> None:
        """Attach the sensor to its existing Kwikset device."""
        super().__init__("door_position", coordinator)

    @property
    def is_on(self) -> bool | None:
        """Return True for open, False for closed, or None for unknown."""
        return self.coordinator.door_open
