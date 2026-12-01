"""Indexed access-code CRC diagnostics follow the app's URL encoding."""

from copy import deepcopy
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
import voluptuous as vol
from aiohttp import ClientResponseError
from aiokwikset.errors import Unauthenticated
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.kwikset.const import DOMAIN

from .conftest import MOCK_DEVICE_ID
from .test_services import _setup_entry_with_device

INDEXED_CRC_ACTIONS = [
    pytest.param("get_access_code_slot_crc", "remoteaccesscode", True, id="slot"),
    pytest.param(
        "get_access_code_block8_crc", "remoteaccesscodeeight", True, id="block8"
    ),
    pytest.param(
        "get_access_code_block64_crc", "remoteaccesscodesixtyfour", False, id="block64"
    ),
]


@pytest.mark.parametrize(("service", "endpoint", "hex_index"), INDEXED_CRC_ACTIONS)
class TestIndexedAccessCodeCrc:
    """Requests are on demand, preserve raw responses, and leave HA state alone."""

    @pytest.mark.parametrize(
        ("index", "hex_suffix", "decimal_suffix"),
        [
            (0, "0", "0"),
            (10, "A", "10"),
            (15, "F", "15"),
            (16, "10", "16"),
            (255, "FF", "255"),
            ("16", "10", "16"),
        ],
    )
    async def test_request_encoding_and_raw_response(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        endpoint: str,
        hex_index: bool,
        index: int | str,
        hex_suffix: str,
        decimal_suffix: str,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        await coordinator.async_track_access_code(
            slot=1, name="Existing code", code="1234", schedule_type="all_day"
        )
        original_data = deepcopy(coordinator.data)
        original_codes = deepcopy(coordinator.access_codes)
        response = {
            "data": [{"token": "opaque-operation-token", "lastupdatestatus": 123}],
            "total": 1,
            "vendor_field": "unchanged",
        }
        mock_api._request = AsyncMock(return_value=response)
        suffix = hex_suffix if hex_index else decimal_suffix

        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id, "index": index},
            blocking=True,
            return_response=True,
        )

        assert result == response
        mock_api._request.assert_awaited_once_with(
            "get",
            f"https://ynk95r1v52.execute-api.us-east-1.amazonaws.com/prod_v1/devices/{MOCK_DEVICE_ID}/{endpoint}/{suffix}",
        )
        assert coordinator.data == original_data
        assert coordinator.access_codes == original_codes
        mock_api.device.create_access_code.assert_not_called()
        mock_api.device.edit_access_code.assert_not_called()
        mock_api.device.delete_access_code.assert_not_called()

    @pytest.mark.parametrize("response", [{}, {"data": []}])
    async def test_empty_response_and_service_unload(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        endpoint: str,
        hex_index: bool,
        response: dict,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        mock_api._request = AsyncMock(return_value=response)
        assert hass.services.has_service(DOMAIN, service)
        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id, "index": 0},
            blocking=True,
            return_response=True,
        )
        assert result == response
        await hass.config_entries.async_unload(coordinator.config_entry.entry_id)
        await hass.async_block_till_done()
        assert not hass.services.has_service(DOMAIN, service)

    @pytest.mark.parametrize("index", [None, -1, 256, "not-an-index", "../other"])
    async def test_invalid_index_does_not_reach_cloud(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        endpoint: str,
        hex_index: bool,
        index: object,
    ) -> None:
        device_id, _ = await _setup_entry_with_device(hass, mock_api)
        mock_api._request = AsyncMock()
        data = {"device_id": device_id}
        if index is not None:
            data["index"] = index
        with pytest.raises(vol.Invalid):
            await hass.services.async_call(
                DOMAIN,
                service,
                data,
                blocking=True,
                return_response=True,
            )
        mock_api._request.assert_not_awaited()

    @pytest.mark.parametrize("status", [401, 403])
    async def test_http_status_without_secrets_or_reauthentication(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        endpoint: str,
        hex_index: bool,
        status: int,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        error = Unauthenticated("private credentials")
        error.__cause__ = ClientResponseError(
            MagicMock(real_url="https://example.invalid/private-device"),
            (),
            status=status,
            message="private payload",
        )
        mock_api._request = AsyncMock(side_effect=error)
        with (
            patch.object(coordinator, "_raise_auth_failed") as auth_failure,
            pytest.raises(HomeAssistantError) as exc_info,
        ):
            await hass.services.async_call(
                DOMAIN,
                service,
                {"device_id": device_id, "index": 0},
                blocking=True,
                return_response=True,
            )
        assert exc_info.value.translation_key == service + "_failed"
        assert exc_info.value.translation_placeholders == {
            "error_detail": f"HTTP {status}"
        }
        auth_failure.assert_not_called()

    async def test_unexpected_error_is_redacted(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        endpoint: str,
        hex_index: bool,
    ) -> None:
        device_id, _ = await _setup_entry_with_device(hass, mock_api)
        mock_api._request = AsyncMock(side_effect=ValueError("private response"))
        with pytest.raises(HomeAssistantError) as exc_info:
            await hass.services.async_call(
                DOMAIN,
                service,
                {"device_id": device_id, "index": 0},
                blocking=True,
                return_response=True,
            )
        assert exc_info.value.translation_key == service + "_failed"
        assert exc_info.value.translation_placeholders == {"error_detail": "ValueError"}
