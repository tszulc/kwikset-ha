"""Expose physical door position and vendor firmware-update availability."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .const import CONF_DOOR_DEBOUNCE
from .const import PARALLEL_UPDATES as _PARALLEL_UPDATES
from .entity import KwiksetEntity
from .entity import async_watch_devices
from .entity import async_when_firmware_known

if TYPE_CHECKING:
    from datetime import datetime

    from . import KwiksetConfigEntry
    from .device import KwiksetDeviceDataUpdateCoordinator

PARALLEL_UPDATES: int = _PARALLEL_UPDATES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KwiksetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add door sensors for supported locks, including newly discovered devices."""

    @callback
    def add(coordinator: KwiksetDeviceDataUpdateCoordinator) -> None:
        if coordinator.supports_door_sensor:
            async_add_entities([KwiksetDoorSensor(coordinator)])
        async_when_firmware_known(
            coordinator,
            lambda: async_add_entities([KwiksetFirmwareUpdateSensor(coordinator)]),
        )

    async_watch_devices(hass, entry, add)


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
        self._cancel: Callable[[], None] | None = None
        self._delay = 0
        self._reported_open = False

    async def async_added_to_hass(self) -> None:
        """Filter the initial reading too."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_pending)
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                self.coordinator.door_policy_signal,
                self._handle_coordinator_update,
            )
        )
        self._update_position()

    @callback
    def _cancel_pending(self) -> None:
        if self._cancel:
            self._cancel()
            self._cancel = None

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_position()
        super()._handle_coordinator_update()

    @callback
    def _update_position(self) -> None:
        coordinator = self.coordinator
        delay = coordinator.config_entry.options.get(CONF_DOOR_DEBOUNCE, {}).get(
            coordinator.device_id, 0
        )
        if delay != self._delay:
            self._cancel_pending()
            self._delay = delay

        if not self.available or coordinator.door_open is not True:
            self._cancel_pending()
            # Losing contact does not establish that a confirmed opening ended.
            if self.available and coordinator.door_open is False:
                self._reported_open = False
        elif (
            not delay
            or coordinator.unlock_active
            or (coordinator.status or "").lower() != "locked"
        ):
            self._cancel_pending()
            self._reported_open = True
        elif not self._reported_open and not self._cancel:
            self._cancel = async_call_later(self.hass, delay, self._confirm_open)

    @callback
    def _confirm_open(self, _now: datetime) -> None:
        self._cancel = None
        self._reported_open = True
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool | None:
        """Preserve unknown readings and never delay closing."""
        return self.coordinator.door_open and self._reported_open
