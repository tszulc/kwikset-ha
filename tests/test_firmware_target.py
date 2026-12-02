"""Resolve target versions from the APK's availability body and response header."""

import asyncio
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from aiohttp import ClientSession
from aiohttp import TCPConnector
from aiohttp import web
from aiohttp.resolver import ThreadedResolver
from aiokwikset import API

from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator
from custom_components.kwikset.update import UNKNOWN_TARGET
from custom_components.kwikset.update import KwiksetFirmwareUpdate

from .conftest import MOCK_DEVICE_INFO


@pytest.mark.parametrize(
    ("body_version", "header_version", "expected"),
    [
        ("1.3.0", None, "1.3.0"),
        (None, "1.4.0", "1.4.0"),
        ("1.3.0", "1.4.0", "1.3.0"),
        ("invalid", "1.4.0", "1.4.0"),
        (None, None, None),
        ("https://example.invalid/firmware.zip?token=private", "unknown", None),
        ("1.2.3", None, "1.2.3"),
    ],
)
@pytest.mark.usefixtures("socket_enabled")
async def test_availability_version_sources(
    *,
    hass,
    mock_config_entry,
    aiohttp_server,
    monkeypatch,
    body_version,
    header_version,
    expected,
):
    """Use the body first, fall back to the header, and keep installed version separate."""
    requests = []

    async def respond(request):
        requests.append(request.path)
        assert request.headers["x-fw-ver"] == "1.2.3"
        return web.json_response(
            {"otauavailable": True, "fwversion": body_version},
            headers={"x-fw-ver": header_version} if header_version else {},
        )

    app = web.Application()
    app.router.add_get("/prod_v1/devices/lock-id/otau", respond)
    server = await aiohttp_server(app)
    monkeypatch.setattr(
        "custom_components.kwikset.device.API_BASE_URL",
        str(server.make_url("/")).rstrip("/"),
    )
    async with ClientSession(
        connector=TCPConnector(resolver=ThreadedResolver())
    ) as session:
        api = API(websession=session, id_token="synthetic")  # noqa: S106
        monkeypatch.setattr(api, "async_check_token", AsyncMock())
        coordinator = KwiksetDeviceDataUpdateCoordinator(
            hass, api, "lock-id", "Test lock", 30, config_entry=mock_config_entry
        )
        coordinator._device_info = {**MOCK_DEVICE_INFO, "firmwareupdateavailable": True}
        result = await coordinator.get_firmware_update_availability()
        assert result == {"otauavailable": True, "fwversion": body_version}
        assert coordinator.firmware_target_version == expected
        entity = KwiksetFirmwareUpdate(coordinator)
        assert entity.installed_version == "1.2.3"
        assert entity.latest_version == (
            expected if expected and expected != "1.2.3" else UNKNOWN_TARGET
        )
        assert requests == ["/prod_v1/devices/lock-id/otau"]


async def test_polling_refreshes_target_and_discards_stale_metadata(
    hass, mock_config_entry
):
    """Offer metadata is optional, scoped to the installed version, and invalidated."""
    api = MagicMock()
    info = {**MOCK_DEVICE_INFO, "firmwareupdateavailable": True}
    api.device.get_device_info = AsyncMock(return_value=info)
    api.device.get_device_history = AsyncMock(return_value={"data": []})
    api._request = AsyncMock(return_value={"otauavailable": True, "fwversion": "1.3.0"})
    coordinator = KwiksetDeviceDataUpdateCoordinator(
        hass, api, "lock-id", "Test lock", 30, config_entry=mock_config_entry
    )
    await coordinator.async_config_entry_first_refresh()
    assert coordinator.firmware_target_version == "1.3.0"
    assert coordinator.last_update_success
    api.device.get_device_info.return_value = {**info, "firmwarebundleversion": "1.2.4"}
    await coordinator.async_refresh()
    assert coordinator.firmware_target_version == "1.3.0"
    api._request.side_effect = ValueError("unsupported response")
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.firmware_update_available is True
    assert coordinator.firmware_target_version is None
    api._request.side_effect = None
    api._request.return_value = {"otauavailable": False, "fwversion": "1.3.0"}
    await coordinator.async_refresh()
    assert coordinator.firmware_update_available is False
    assert KwiksetFirmwareUpdate(coordinator).latest_version == "1.2.4"
    api._request.reset_mock()
    api.device.get_device_info.return_value = {
        **info,
        "firmwarebundleversion": "1.3.0",
        "firmwareupdateavailable": False,
    }
    await coordinator.async_refresh()
    assert coordinator.firmware_target_version is None
    api._request.assert_not_called()


async def test_optional_lookup_timeout_preserves_lock_state(
    hass, mock_config_entry, monkeypatch
):
    """A slow target lookup cannot consume the normal polling timeout budget."""
    api = MagicMock()
    api.device.get_device_info = AsyncMock(
        return_value={**MOCK_DEVICE_INFO, "firmwareupdateavailable": True}
    )

    async def stall(*args, **kwargs):
        await asyncio.Event().wait()

    api._request = stall
    original_timeout = asyncio.timeout
    monkeypatch.setattr(
        asyncio,
        "timeout",
        lambda seconds: original_timeout(0.001 if seconds == 5 else seconds),
    )
    coordinator = KwiksetDeviceDataUpdateCoordinator(
        hass, api, "lock-id", "Test lock", 30, config_entry=mock_config_entry
    )
    await coordinator.async_config_entry_first_refresh()
    assert coordinator.last_update_success
    assert coordinator.status == "Locked"
    assert coordinator.firmware_target_version is None
    assert KwiksetFirmwareUpdate(coordinator).latest_version == UNKNOWN_TARGET


async def test_availability_action_updates_entity_target(
    hass, mock_api, mock_config_entry_not_setup
):
    """The manual read action exposes the raw response and refreshes the cached target."""
    from homeassistant.helpers import entity_registry as er

    from .conftest import MOCK_DEVICE_ID
    from .conftest import MOCK_DEVICES

    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwareupdateavailable": True,
    }
    mock_api._request = AsyncMock(return_value={})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "update", "kwikset", f"{MOCK_DEVICE_ID}_firmware"
    )
    assert hass.states.get(entity_id).attributes["latest_version"] == UNKNOWN_TARGET
    result = {"otauavailable": True, "fwversion": "1.3.0"}
    mock_api._request.return_value = result
    response = await hass.services.async_call(
        "kwikset",
        "get_firmware_update_availability",
        {"device_id": er.async_get(hass).async_get(entity_id).device_id},
        blocking=True,
        return_response=True,
    )
    assert response == result
    assert hass.states.get(entity_id).attributes["latest_version"] == "1.3.0"
    assert hass.states.get(entity_id).attributes["installed_version"] == "1.2.3"
