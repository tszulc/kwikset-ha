"""Base entity class for Kwikset entities.

Provides the base entity class that all Kwikset entities inherit from,
implementing Home Assistant Platinum Quality Scale patterns.

Quality Scale:
    Bronze: has_entity_name, entity_unique_id
    Silver: entity_unavailable (via coordinator.last_update_success)
    Platinum: strict_typing, __slots__
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Event
from homeassistant.core import HomeAssistant
from homeassistant.core import callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

if TYPE_CHECKING:
    from . import KwiksetConfigEntry
    from .device import KwiksetDeviceDataUpdateCoordinator


@callback
def async_watch_devices(
    hass: HomeAssistant,
    entry: KwiksetConfigEntry,
    add: Callable[[KwiksetDeviceDataUpdateCoordinator], None],
) -> None:
    """Add entities once per coordinator, including replacements with the same ID."""
    devices = entry.runtime_data.devices
    known: dict[str, KwiksetDeviceDataUpdateCoordinator] = {}

    @callback
    def sync(event: Event | None = None) -> None:
        if event and event.data.get("entry_id") != entry.entry_id:
            return
        for device_id in known.keys() - devices.keys():
            del known[device_id]
        for device_id, coordinator in devices.items():
            if known.get(device_id) is not coordinator:
                add(coordinator)
                known[device_id] = coordinator

    sync()
    for change in ("new_device", "removed_device"):
        entry.async_on_unload(hass.bus.async_listen(f"{DOMAIN}_{change}", sync))


@callback
def async_when_firmware_known(
    coordinator: KwiksetDeviceDataUpdateCoordinator,
    add: Callable[[], None],
) -> None:
    """Wait for the first explicit availability flag, including false."""
    if coordinator.firmware_update_available is not None:
        add()
        return

    @callback
    def check() -> None:
        if coordinator.firmware_update_available is not None:
            remove()
            entry = coordinator.config_entry
            if (
                entry.state
                in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS)
                and entry.runtime_data.devices.get(coordinator.device_id) is coordinator
            ):
                add()

    remove = coordinator.async_add_listener(check)


class KwiksetEntity(CoordinatorEntity["KwiksetDeviceDataUpdateCoordinator"]):
    """Base class for all Kwikset entities.

    Provides:
        - Automatic state updates via DataUpdateCoordinator
        - Consistent device_info for device registry grouping
        - Unique ID format: {device_id}_{entity_type}
        - Availability based on coordinator.last_update_success

    Subclasses must set _attr_translation_key and call super().__init__().
    """

    # Platinum tier: __slots__ for memory efficiency
    __slots__ = ()

    # Bronze tier: has_entity_name - HA auto-prefixes device name
    _attr_has_entity_name = True

    def __init__(
        self,
        entity_type: str,
        coordinator: KwiksetDeviceDataUpdateCoordinator,
    ) -> None:
        """Initialize the Kwikset entity.

        Args:
            entity_type: Entity type key (e.g., "lock", "battery") for unique_id.
            coordinator: Device coordinator for state and actions.

        """
        super().__init__(coordinator)

        # Bronze tier: entity_unique_id
        self._attr_unique_id = f"{coordinator.device_id}_{entity_type}"

        # Device registry info
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_id)},
            manufacturer=coordinator.manufacturer,
            model=coordinator.model,
            name=coordinator.device_name,
            sw_version=coordinator.firmware_version,
        )
