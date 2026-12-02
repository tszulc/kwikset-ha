"""Work-in-progress firmware installation using the vendor availability flag."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from homeassistant.components.update import UpdateDeviceClass
from homeassistant.components.update import UpdateEntity
from homeassistant.components.update import UpdateEntityFeature
from homeassistant.core import Event
from homeassistant.core import HomeAssistant
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .const import PARALLEL_UPDATES as _PARALLEL_UPDATES
from .device import FirmwareUpdateStartUncertainError
from .entity import KwiksetEntity

if TYPE_CHECKING:
    from . import KwiksetConfigEntry
    from .device import KwiksetDeviceDataUpdateCoordinator

PARALLEL_UPDATES: int = _PARALLEL_UPDATES
UNKNOWN_TARGET = "Unknown (update available)"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KwiksetConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add experimental update entities for locks reporting availability."""
    known_ids: set[str] = set()

    @callback
    def add_devices(_event: Event | None = None) -> None:
        for device_id, coordinator in entry.runtime_data.devices.items():
            if (
                device_id not in known_ids
                and coordinator.firmware_update_available is not None
            ):
                known_ids.add(device_id)
                async_add_entities([KwiksetFirmwareUpdate(coordinator)])

    add_devices()
    entry.async_on_unload(hass.bus.async_listen(f"{DOMAIN}_new_device", add_devices))


class KwiksetFirmwareUpdate(KwiksetEntity, UpdateEntity):
    """Offer a single guarded start command without guessing target versions."""

    _attr_translation_key = "firmware"
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    )
    _attr_title = "Kwikset firmware (work in progress)"
    _attr_release_summary = (
        "Work in progress: target version may be unknown; "
        "progress percentage is unavailable. "
        "A successful start request does not confirm installation. "
        "Check the Weiser/Kwikset app if progress stalls."
    )

    def __init__(self, coordinator: KwiksetDeviceDataUpdateCoordinator) -> None:
        """Keep a pending-request guard for this device."""
        super().__init__("firmware", coordinator)
        self._pending_from_version: str | None = None
        self._outcome_uncertain = False
        self._installing = False

    @property
    def installed_version(self) -> str | None:
        """Read the installed firmware from normal device polling."""
        version = self.coordinator.firmware_version
        return (
            version
            if isinstance(version, str)
            and version
            and version.lower() not in {"unknown", "null"}
            else None
        )

    @property
    def latest_version(self) -> str | None:
        """Label an unknown offered version explicitly for HA's install dialog."""
        flag = self.coordinator.firmware_update_available
        if flag is None:
            return None
        if not flag:
            return self.installed_version
        target = self.coordinator.firmware_target_version
        return target if target and target != self.installed_version else UNKNOWN_TARGET

    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """Use the explicit vendor flag rather than comparing the unknown label."""
        return self.coordinator.firmware_update_available is True

    @property
    def in_progress(self) -> bool:
        """Track our start request until device polling reports a new version."""
        return self._installing or self._pending_from_version is not None

    @property
    def extra_state_attributes(self) -> dict[str, bool | str | None]:
        """Expose the experimental state and ambiguity without signed URLs."""
        return {
            "work_in_progress": True,
            "start_outcome_uncertain": self._outcome_uncertain,
            "requested_from_version": self._pending_from_version,
            "reported_target_version": self.coordinator.firmware_target_version,
        }

    async def async_added_to_hass(self) -> None:
        """Restore a pending command to avoid repeating it after reload."""
        await super().async_added_to_hass()
        previous = await self.async_get_last_state()
        if previous and previous.attributes.get("in_progress") is True:
            baseline = previous.attributes.get(
                "requested_from_version"
            ) or previous.attributes.get("installed_version")
            if isinstance(baseline, str) and self.installed_version in (None, baseline):
                self._pending_from_version = baseline
                self._outcome_uncertain = bool(
                    previous.attributes.get("start_outcome_uncertain")
                )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Clear pending status only when a changed installed version is observed."""
        if (
            self._pending_from_version
            and self.installed_version is not None
            and self.installed_version != self._pending_from_version
        ):
            self._pending_from_version = None
            self._outcome_uncertain = False
        super()._handle_coordinator_update()

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: object
    ) -> None:
        """Recheck availability and send one start command only on user action."""
        if version is not None or backup or self.in_progress:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="firmware_update_start_blocked",
            )
        self._installing = True
        self.async_write_ha_state()
        try:
            await self.coordinator.async_refresh()
            if (
                not self.coordinator.last_update_success
                or self.coordinator.firmware_update_available is not True
                or self.installed_version is None
            ):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="firmware_update_not_available",
                )
            self._pending_from_version = self.installed_version
            self.async_write_ha_state()
            try:
                await self.coordinator.start_firmware_update()
            except (FirmwareUpdateStartUncertainError, asyncio.CancelledError):
                self._outcome_uncertain = True
                raise
            except HomeAssistantError:
                self._pending_from_version = None
                raise
            except Exception as err:
                self._pending_from_version = None
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="firmware_update_start_failed",
                ) from err
        finally:
            self._installing = False
            self.async_write_ha_state()
