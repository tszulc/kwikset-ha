"""Exercise shortlisted APK actions over HTTP without contacting real locks."""

from copy import deepcopy
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
import voluptuous as vol
from aiohttp import ClientSession
from aiohttp import TCPConnector
from aiohttp import web
from aiohttp.resolver import ThreadedResolver
from aiokwikset import API
from homeassistant.exceptions import HomeAssistantError

from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator
from custom_components.kwikset.services import _test_endpoint_schema
from custom_components.kwikset.services import async_setup_services
from custom_components.kwikset.services import async_unload_services

from .conftest import MOCK_DEVICE_INFO

ENDPOINTS = [
    ("set_double_tap_locking", "PATCH", "devices/lock-id/doubletapstatus"),
    ("set_brightness", "PATCH", "devices/lock-id/brightness"),
    ("set_secure_mode", "PATCH", "devices/lock-id/securemode"),
    ("set_automatic_update_settings", "PATCH", "devices/lock-id/otau/settings"),
    ("get_device_notifications", "GET", "devices/lock-id/devicenotification"),
    ("set_device_notifications", "PATCH", "devices/lock-id/devicenotification"),
    ("get_in_app_notifications", "GET", "users/me/inappnotifications"),
]


@pytest.mark.parametrize(("action", "method", "path"), ENDPOINTS)
@pytest.mark.parametrize("use_app_endpoint", [False, True])
@pytest.mark.usefixtures("socket_enabled")
async def test_registered_actions_over_http(
    *,
    hass,
    mock_config_entry,
    aiohttp_server,
    monkeypatch,
    action,
    method,
    path,
    use_app_endpoint,
):
    """Resolve HA targets, send exact bodies, preserve replies, and unload all actions."""
    requests = []
    payload = {"vendor_setting": False, "nested": {"value": 7}, "items": [1, 2]}
    reply = {"data": [{"vendor": "value"}], "extra": False}

    async def respond(request):
        requests.append((request.method, request.path))
        assert request.headers["Authorization"] == "Bearer synthetic-token"
        assert request.headers["x-app-ver"] == "2.12.0"
        if action != "get_in_app_notifications":
            assert request.headers["x-fw-ver"] == "1.2.3"
        if method == "PATCH":
            assert await request.json() == payload
        else:
            assert await request.read() == b""
        return web.json_response(reply)

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", respond)
    server = await aiohttp_server(app)
    base = str(server.make_url("/")).rstrip("/")
    monkeypatch.setattr("custom_components.kwikset.services.API_BASE_URL", base)
    monkeypatch.setattr(
        "custom_components.kwikset.services.APP_API_BASE_URL", base + "/app"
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
        coordinator._device_info = deepcopy(MOCK_DEVICE_INFO)
        coordinator.data = {"door_status": "Locked"}
        entry = MagicMock()
        entry.runtime_data.client = api
        resolve_device = MagicMock(return_value=coordinator)
        resolve_entry = MagicMock(return_value=entry)
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_coordinator", resolve_device
        )
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_config_entry", resolve_entry
        )
        async_setup_services(hass)
        fields = {"use_app_endpoint": use_app_endpoint}
        fields[
            "config_entry_id" if action == "get_in_app_notifications" else "device_id"
        ] = "ha-target"
        if method == "PATCH":
            fields["payload"] = deepcopy(payload)
        result = await hass.services.async_call(
            "kwikset", action, fields, blocking=True, return_response=True
        )
        assert result == {"http_status": 200, "response": reply}
        assert coordinator.data == {"door_status": "Locked"}
        if action == "get_in_app_notifications":
            resolve_entry.assert_called_once_with(hass, "ha-target")
            resolve_device.assert_not_called()
        else:
            resolve_device.assert_called_once_with(hass, "ha-target")
            resolve_entry.assert_not_called()
        assert requests == [
            (method, ("/app/" if use_app_endpoint else "/prod_v1/") + path)
        ]
        async_unload_services(hass)
        for name, _, _ in ENDPOINTS:
            assert not hass.services.has_service("kwikset", name)


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (204, "", None),
        (200, "accepted", "accepted"),
        (200, "[1, false, null]", [1, False, None]),
        (400, "private-error-payload", None),
        (403, "private-error-payload", None),
        (500, "private-error-payload", None),
        (302, "private-error-payload", None),
    ],
)
@pytest.mark.usefixtures("socket_enabled")
async def test_response_formats_and_failures(
    *,
    hass,
    aiohttp_server,
    monkeypatch,
    status,
    body,
    expected,
):
    """Never retry or redirect writes, and sanitize errors while accepting empty replies."""
    requests = []

    async def respond(request):
        requests.append(request.path)
        return web.Response(status=status, text=body, headers={"Location": "/redirect"})

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", respond)
    server = await aiohttp_server(app)
    monkeypatch.setattr(
        "custom_components.kwikset.services.API_BASE_URL",
        str(server.make_url("/")).rstrip("/"),
    )
    async with ClientSession(
        connector=TCPConnector(resolver=ThreadedResolver())
    ) as session:
        token = "synthetic-token"
        client = MagicMock(websession=session, id_token=token)
        client.async_check_token = AsyncMock()
        coordinator = MagicMock(api_client=client, device_id="lock-id")
        coordinator._cloud_diagnostic_headers.return_value = {}
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_coordinator",
            lambda *_: coordinator,
        )
        async_setup_services(hass)
        call = hass.services.async_call(
            "kwikset",
            "set_brightness",
            {"device_id": "ha-target", "payload": {}},
            blocking=True,
            return_response=True,
        )
        if status < 300:
            assert await call == {"http_status": status, "response": expected}
        else:
            with pytest.raises(HomeAssistantError) as caught:
                await call
            assert caught.value.translation_placeholders == {
                "error_detail": f"HTTP {status}"
            }
            assert "private-error-payload" not in str(caught.value)
            coordinator._raise_auth_failed.assert_not_called()
        assert requests == ["/prod_v1/devices/lock-id/brightness"]


@pytest.mark.parametrize("failure", [TimeoutError, OSError])
async def test_uncertain_write_is_not_retried(hass, monkeypatch, failure):
    token = "synthetic-token"
    client = MagicMock(id_token=token)
    client.async_check_token = AsyncMock()
    client.websession.request.side_effect = failure("private-error-payload")
    coordinator = MagicMock(api_client=client, device_id="lock-id")
    coordinator._cloud_diagnostic_headers.return_value = {}
    monkeypatch.setattr(
        "custom_components.kwikset.services._resolve_coordinator",
        lambda *_: coordinator,
    )
    async_setup_services(hass)
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            "kwikset",
            "set_secure_mode",
            {"device_id": "ha-target", "payload": {}},
            blocking=True,
            return_response=True,
        )
    assert caught.value.translation_placeholders == {"error_detail": failure.__name__}
    assert "private-error-payload" not in str(caught.value)
    client.websession.request.assert_called_once()


@pytest.mark.parametrize(("action", "method", "_path"), ENDPOINTS)
def test_request_validation(action, method, _path):
    schema = _test_endpoint_schema(action, method.lower())
    target = "config_entry_id" if action == "get_in_app_notifications" else "device_id"
    valid = {target: "ha-target"}
    if method == "PATCH":
        with pytest.raises(vol.Invalid):
            schema(valid)
        for payload in (None, [], "{}", 1, True):
            with pytest.raises(vol.Invalid):
                schema({**valid, "payload": payload})
        valid["payload"] = {}
    assert schema(valid)["use_app_endpoint"] is False
    for extra in (
        {"url": "https://example.invalid"},
        {"method": "delete"},
        {"path": "users/me"},
    ):
        with pytest.raises(vol.Invalid):
            schema({**valid, **extra})
    with pytest.raises(vol.Invalid):
        schema(
            {
                "device_id"
                if target == "config_entry_id"
                else "config_entry_id": "wrong-target"
            }
        )
    if method == "GET":
        with pytest.raises(vol.Invalid):
            schema({**valid, "payload": {}})
