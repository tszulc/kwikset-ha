"""Delete payloads match the installed Weiser APK's TLV8 encoder."""

import base64
import json
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator

from .conftest import MOCK_DEVICE_ID


@pytest.mark.parametrize("slot", [0, 1, 7, 255])
async def test_delete_uses_app_tlv8_envelope(
    hass: HomeAssistant, mock_api: MagicMock, mock_config_entry: MagicMock, slot: int
) -> None:
    co = KwiksetDeviceDataUpdateCoordinator(
        hass, mock_api, MOCK_DEVICE_ID, "Test lock", 30, config_entry=mock_config_entry
    )
    ack = {"data": [{"token": "request-token"}]}
    mock_api._request = AsyncMock(return_value=ack)
    assert await co.delete_access_code(slot) == ack
    mock_api._request.assert_awaited_once()
    call = mock_api._request.call_args
    assert call.args[0] == "delete"
    assert call.args[1].endswith(f"/devices/{MOCK_DEVICE_ID}/accesscode")
    payload = json.loads(call.kwargs["data"])
    # cs/b0 creates Tlv8Record(DeleteDeviceAccess=05, byteArrayOf(slot)).
    assert base64.b64decode(payload["message"], validate=True) == bytes([0x05, 1, slot])
    mock_api.device.get_access_codes.assert_not_called()


@pytest.mark.parametrize("slot", [-1, 256])
async def test_invalid_delete_slot_never_reaches_cloud(
    hass: HomeAssistant, mock_api: MagicMock, mock_config_entry: MagicMock, slot: int
) -> None:
    co = KwiksetDeviceDataUpdateCoordinator(
        hass, mock_api, MOCK_DEVICE_ID, "Test lock", 30, config_entry=mock_config_entry
    )
    mock_api._request = AsyncMock()
    with pytest.raises(ValueError, match="bytes must be in range"):
        await co.delete_access_code(slot)
    mock_api._request.assert_not_awaited()
