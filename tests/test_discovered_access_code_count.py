"""Confirmed remote slots contribute to the existing access-code inventory."""

from unittest.mock import MagicMock

from homeassistant.core import HomeAssistant

from custom_components.kwikset.const import DOMAIN

from .test_services import _setup_entry_with_device


async def test_coordinator_uses_shared_empty_metadata_store(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    assert coordinator._access_code_store_data is hass.data[DOMAIN]["access_code_data"]
