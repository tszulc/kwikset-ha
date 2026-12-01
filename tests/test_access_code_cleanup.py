"""Opaque CRC diagnostics never create occupied slots or replace known slots."""

from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.kwikset.device import AccessCodeSlotData

from .conftest import MOCK_DEVICE_ID
from .test_services import _setup_entry_with_device


@pytest.mark.parametrize(
    "field", ["accesscodecrc", "accesscodeeight", "accesscodesixtyfour"]
)
@pytest.mark.parametrize(
    "raw", ["FFFFFFFFFFFFFFFF", "03", "232101" + "FF" * 32, "212101" + "FF" * 32]
)
async def test_checksum_never_becomes_occupancy(
    hass: HomeAssistant, mock_api: MagicMock, field: str, raw: str
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    assert coordinator._discover_device_slots({field: raw}) == {}
    coordinator.handle_realtime_event({"deviceid": MOCK_DEVICE_ID, field: raw})
    assert coordinator.total_access_codes == 0
    existing = AccessCodeSlotData(slot=4, occupied=True, crc_token=None, raw_data=None)
    coordinator._device_reported_slots = {4: existing}
    coordinator.handle_realtime_event({"deviceid": MOCK_DEVICE_ID, field: raw})
    assert coordinator._device_reported_slots == {4: existing}


async def test_structured_slot_data_still_merges(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.handle_realtime_event(
        {"deviceid": MOCK_DEVICE_ID, "accesscodebyindex": {"4": True}}
    )
    assert coordinator.occupied_slots == [4]
    coordinator.handle_realtime_event(
        {"deviceid": MOCK_DEVICE_ID, "accesscodebyindex": '{"5": true}'}
    )
    assert coordinator.occupied_slots == [4, 5]
