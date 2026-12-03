"""Exercise the experimental update entity without contacting a real lock."""

import asyncio
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from aiohttp import ClientSession
from aiohttp import TCPConnector
from aiohttp import web
from aiohttp.resolver import ThreadedResolver
from aiokwikset import API
from homeassistant.components.update import DATA_COMPONENT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.common import mock_restore_cache

from custom_components.kwikset.const import DOMAIN
from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator

from .conftest import MOCK_DEVICE_ID
from .conftest import MOCK_DEVICE_INFO
from .conftest import MOCK_DEVICES


@pytest.mark.parametrize("status", [200, 204, 400, 500, 302])
@pytest.mark.usefixtures("socket_enabled")
async def test_real_firmware_post(
    hass, mock_config_entry, aiohttp_server, monkeypatch, status
):
    """Send one bodyless POST and never follow redirects or require JSON."""
    requests = []

    async def respond(request):
        requests.append(request.path)
        assert request.method == "POST"
        assert await request.read() == b""
        assert request.headers["Authorization"] == "Bearer synthetic-token"
        assert request.headers["x-fw-ver"] == "1.2.3"
        return web.Response(
            status=status, headers={"Location": "/redirect"} if status == 302 else {}
        )

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", respond)
    server = await aiohttp_server(app)
    monkeypatch.setattr(
        "custom_components.kwikset.device.API_BASE_URL",
        str(server.make_url("/")).rstrip("/"),
    )
    async with ClientSession(
        connector=TCPConnector(resolver=ThreadedResolver())
    ) as session:
        token = "synthetic-token"
        api = API(websession=session, id_token=token)
        monkeypatch.setattr(api, "async_check_token", AsyncMock())
        coordinator = KwiksetDeviceDataUpdateCoordinator(
            hass, api, "lock-id", "Test lock", 30, config_entry=mock_config_entry
        )
        coordinator._device_info = {**MOCK_DEVICE_INFO, "firmwareupdateavailable": True}
        if status < 300:
            await coordinator.start_firmware_update()
        else:
            with pytest.raises(HomeAssistantError):
                await coordinator.start_firmware_update()
    assert requests == ["/prod_v1/devices/lock-id/start-ota-update"]


async def test_concurrent_install_is_blocked(hass, mock_api, firmware_entity):
    """Guard the interval before the first POST acknowledgement arrives."""
    _, entity_id, response = firmware_entity
    entity = hass.data[DATA_COMPONENT].get_entity(entity_id)
    started = asyncio.Event()
    release = asyncio.Event()

    async def enter():
        started.set()
        await release.wait()
        return response

    mock_api.websession.post.return_value.__aenter__.side_effect = enter
    first = asyncio.create_task(entity.async_install(None, False))
    try:
        await asyncio.wait_for(started.wait(), 1)
        with pytest.raises(HomeAssistantError):
            await entity.async_install(None, False)
    finally:
        release.set()
        await first
    mock_api.websession.post.assert_called_once()


async def test_cancelled_start_remains_uncertain(hass, mock_api, firmware_entity):
    """Cancelling the wait cannot establish that the server rejected the command."""
    _, entity_id, _ = firmware_entity
    entity = hass.data[DATA_COMPONENT].get_entity(entity_id)
    started = asyncio.Event()

    async def enter():
        started.set()
        await asyncio.Event().wait()

    mock_api.websession.post.return_value.__aenter__.side_effect = enter
    task = asyncio.create_task(entity.async_install(None, False))
    await asyncio.wait_for(started.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert entity.in_progress is True
    assert entity.extra_state_attributes["start_outcome_uncertain"] is True
    mock_api.websession.post.assert_called_once()


@pytest.fixture
async def firmware_entity(
    hass: HomeAssistant,
    mock_api: MagicMock,
    mock_config_entry_not_setup: MockConfigEntry,
):
    """Set up a lock with an explicit availability flag and a fake POST session."""
    entry = mock_config_entry_not_setup
    mock_api.device.get_devices.return_value = MOCK_DEVICES[:1]
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwareupdateavailable": True,
    }
    mock_api._request = AsyncMock(return_value={})
    mock_api.async_check_token = AsyncMock()
    response = MagicMock(status=204)
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=response)
    context.__aexit__ = AsyncMock(return_value=False)
    mock_api.websession.post = MagicMock(return_value=context)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "update", DOMAIN, f"{MOCK_DEVICE_ID}_firmware"
    )
    assert entity_id is not None
    return entry, entity_id, response


async def test_install_and_observed_completion(
    hass: HomeAssistant, mock_api: MagicMock, firmware_entity
) -> None:
    """Use HA's install service, accept an empty ACK, and guard duplicate requests."""
    entry, entity_id, _ = firmware_entity
    state = hass.states.get(entity_id)
    assert state.state == "on"
    assert state.attributes["installed_version"] == "1.2.3"
    assert state.attributes["latest_version"] == "Unknown (update available)"
    assert state.attributes["work_in_progress"] is True
    assert "work in progress" in state.name.lower()
    await hass.services.async_call(
        "update", "install", {"entity_id": entity_id}, blocking=True
    )
    mock_api.websession.post.assert_called_once_with(
        "https://ynk95r1v52.execute-api.us-east-1.amazonaws.com/prod_v1/devices/device_123/start-ota-update",
        headers={
            "x-app-ver": "2.12.0",
            "x-platform": "android",
            "x-fw-ver": "1.2.3",
            "Authorization": f"Bearer {mock_api.id_token}",
        },
        allow_redirects=False,
    )
    assert hass.states.get(entity_id).attributes["in_progress"] is True
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "update", "install", {"entity_id": entity_id}, blocking=True
        )
    mock_api.websession.post.assert_called_once()
    coordinator = entry.runtime_data.devices[MOCK_DEVICE_ID]
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwareupdateavailable": False,
    }
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).attributes["in_progress"] is True
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwarebundleversion": "1.2.4",
        "firmwareupdateavailable": False,
    }
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).attributes["in_progress"] is False
    assert hass.states.get(entity_id).state == "off"


@pytest.mark.parametrize("available", [False, None])
async def test_fresh_availability_check(
    hass: HomeAssistant, mock_api: MagicMock, firmware_entity, available
) -> None:
    """A stale positive flag cannot start an update once the fresh flag changes."""
    _, entity_id, _ = firmware_entity
    mock_api.device.get_device_info.return_value = {
        **MOCK_DEVICE_INFO,
        "firmwareupdateavailable": available,
    }
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "update", "install", {"entity_id": entity_id}, blocking=True
        )
    mock_api.websession.post.assert_not_called()
    assert hass.states.get(entity_id).attributes["in_progress"] is False


@pytest.mark.parametrize("status", [400, 403, 500, 302])
async def test_start_failure_is_not_retried(
    hass: HomeAssistant, mock_api: MagicMock, firmware_entity, status: int
) -> None:
    """Only ambiguous server failures retain the pending guard."""
    _, entity_id, response = firmware_entity
    response.status = status
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "update", "install", {"entity_id": entity_id}, blocking=True
        )
    mock_api.websession.post.assert_called_once()
    assert hass.states.get(entity_id).attributes["in_progress"] == (status >= 500)
    assert hass.states.get(entity_id).attributes["start_outcome_uncertain"] == (
        status >= 500
    )


async def test_timeout_blocks_repeat_and_restores_pending(
    hass: HomeAssistant, mock_api: MagicMock, firmware_entity
) -> None:
    """A timeout may hide an accepted start; preserve that guard across reloads."""
    entry, entity_id, _ = firmware_entity
    mock_api.websession.post.side_effect = TimeoutError()
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "update", "install", {"entity_id": entity_id}, blocking=True
        )
    state = hass.states.get(entity_id)
    assert state.attributes["in_progress"] is True
    assert state.attributes["start_outcome_uncertain"] is True
    assert await hass.config_entries.async_unload(entry.entry_id)
    mock_restore_cache(hass, [state])
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).attributes["in_progress"] is True
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "update", "install", {"entity_id": entity_id}, blocking=True
        )
    mock_api.websession.post.assert_called_once()


async def test_no_target_version_or_backup(
    hass: HomeAssistant, mock_api: MagicMock, firmware_entity
) -> None:
    """Do not pretend to support version selection or backup."""
    _, entity_id, _ = firmware_entity
    for fields in ({"version": "9.9"}, {"backup": True}):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "update", "install", {"entity_id": entity_id, **fields}, blocking=True
            )
    mock_api.websession.post.assert_not_called()
    entity = hass.data[DATA_COMPONENT].get_entity(entity_id)
    assert entity.update_percentage is None
