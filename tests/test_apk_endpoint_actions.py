"""Exercise read-only APK diagnostics without contacting real locks."""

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

from custom_components.kwikset.const import CONF_HOME_ID
from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator
from custom_components.kwikset.services import _test_endpoint_schema
from custom_components.kwikset.services import async_setup_services
from custom_components.kwikset.services import async_unload_services

from .conftest import MOCK_DEVICE_INFO

ENDPOINTS = [
    ("get_device_notifications", "devices/lock-id/devicenotification"),
    ("get_in_app_notifications", "users/me/inappnotifications"),
    ("get_device_metadata_v1", "devices/lock-id"),
    ("get_home_devices_v2", "homes_v2/home-id/devices"),
    ("check_device_name", "devices/checkdevicename"),
]
CONFIG_ENTRY_ACTIONS = {
    "get_in_app_notifications",
    "get_home_devices_v2",
    "check_device_name",
}
NAME_QUERY = {"devicename": "Front Door & Garage"}
NOTIFICATION_QUERY = {
    "top": "10",
    "startkey": "cursor&value",
    "filter": "vendor-filter",
    "orderBy": "desc",
}


@pytest.mark.parametrize(("action", "path"), ENDPOINTS)
@pytest.mark.parametrize("use_app_endpoint", [False, True])
@pytest.mark.usefixtures("socket_enabled")
async def test_registered_actions_over_http(
    *,
    hass,
    mock_config_entry,
    aiohttp_server,
    monkeypatch,
    action,
    path,
    use_app_endpoint,
):
    """Resolve HA targets, preserve raw replies, and send only bodyless GETs."""
    requests = []
    reply = {"data": [{"vendor": "value"}], "extra": False}
    query = (
        NAME_QUERY
        if action == "check_device_name"
        else NOTIFICATION_QUERY
        if action == "get_in_app_notifications"
        else {}
    )

    async def respond(request):
        requests.append((request.method, request.path))
        assert request.headers["Authorization"] == "Bearer synthetic-token"
        assert request.headers["x-app-ver"] == "2.12.0"
        if action not in CONFIG_ENTRY_ACTIONS:
            assert request.headers["x-fw-ver"] == "1.2.3"
        assert dict(request.query) == query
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
        entry.data = {CONF_HOME_ID: "home-id"}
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
        fields["config_entry_id" if action in CONFIG_ENTRY_ACTIONS else "device_id"] = (
            "ha-target"
        )
        if query:
            fields["query"] = deepcopy(query)
        result = await hass.services.async_call(
            "kwikset", action, fields, blocking=True, return_response=True
        )
        assert result == {"http_status": 200, "response": reply}
        assert coordinator.data == {"door_status": "Locked"}
        if action in CONFIG_ENTRY_ACTIONS:
            resolve_entry.assert_called_once_with(hass, "ha-target")
            resolve_device.assert_not_called()
        else:
            resolve_device.assert_called_once_with(hass, "ha-target")
            resolve_entry.assert_not_called()
        assert requests == [
            ("GET", ("/app/" if use_app_endpoint else "/prod_v1/") + path)
        ]
        async_unload_services(hass)
        assert all(
            not hass.services.has_service("kwikset", name) for name, _ in ENDPOINTS
        )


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
@pytest.mark.parametrize(
    ("action", "path"),
    [
        ("get_device_metadata_v1", "/prod_v1/devices/lock-id"),
        ("get_in_app_notifications", "/prod_v1/users/me/inappnotifications"),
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
    action,
    path,
):
    """Preserve response formats without retries, redirects, or write warnings."""
    requests = []

    async def respond(request):
        requests.append(request.path)
        assert request.method == "GET"
        assert not request.query
        assert await request.read() == b""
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
        entry = MagicMock()
        entry.runtime_data.client = client
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_coordinator",
            lambda *_: coordinator,
        )
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_config_entry", lambda *_: entry
        )
        async_setup_services(hass)
        call = hass.services.async_call(
            "kwikset",
            action,
            {
                "config_entry_id"
                if action in CONFIG_ENTRY_ACTIONS
                else "device_id": "ha-target"
            },
            blocking=True,
            return_response=True,
        )
        if status < 300:
            assert await call == {"http_status": status, "response": expected}
        else:
            with pytest.raises(HomeAssistantError) as caught:
                await call
            assert caught.value.translation_key == "test_endpoint_read_failed"
            assert caught.value.translation_placeholders == {
                "error_detail": f"HTTP {status}"
            }
            assert "private-error-payload" not in str(caught.value)
            coordinator._raise_auth_failed.assert_not_called()
        assert requests == [path]


@pytest.mark.parametrize("failure", [TimeoutError, OSError])
@pytest.mark.parametrize(
    "action", ["get_device_metadata_v1", "get_in_app_notifications"]
)
async def test_failed_read_is_not_retried(hass, monkeypatch, failure, action):
    token = "synthetic-token"
    client = MagicMock(id_token=token)
    client.async_check_token = AsyncMock()
    client.websession.request.side_effect = failure("private-error-payload")
    coordinator = MagicMock(api_client=client, device_id="lock-id")
    coordinator._cloud_diagnostic_headers.return_value = {}
    entry = MagicMock()
    entry.runtime_data.client = client
    monkeypatch.setattr(
        "custom_components.kwikset.services._resolve_coordinator",
        lambda *_: coordinator,
    )
    monkeypatch.setattr(
        "custom_components.kwikset.services._resolve_config_entry", lambda *_: entry
    )
    async_setup_services(hass)
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            "kwikset",
            action,
            {
                "config_entry_id"
                if action in CONFIG_ENTRY_ACTIONS
                else "device_id": "ha-target"
            },
            blocking=True,
            return_response=True,
        )
    assert caught.value.translation_key == "test_endpoint_read_failed"
    assert caught.value.translation_placeholders == {"error_detail": failure.__name__}
    assert "private-error-payload" not in str(caught.value)
    client.websession.request.assert_called_once()


@pytest.mark.parametrize(("action", "_path"), ENDPOINTS)
def test_read_schema_rejects_write_fields(action, _path):
    schema = _test_endpoint_schema(action)
    target = "config_entry_id" if action in CONFIG_ENTRY_ACTIONS else "device_id"
    valid = {target: "ha-target"}
    if action == "check_device_name":
        with pytest.raises(vol.Invalid):
            schema(valid)
        valid["query"] = deepcopy(NAME_QUERY)
    assert schema(valid)["use_app_endpoint"] is False
    for extra in (
        {"payload": {}},
        {"method": "patch"},
        {"url": "https://example.invalid"},
        {"path": "users/me"},
        {"notification_id": "notice-1"},
        {"top": 10},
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


@pytest.mark.parametrize(
    "query",
    [
        {},
        [],
        None,
        "name=door",
        {"": "door"},
        {"name": None},
        {"name": ["door"]},
        {"name": {"nested": "door"}},
    ],
)
def test_invalid_name_check_query(query):
    with pytest.raises(vol.Invalid):
        _test_endpoint_schema("check_device_name")(
            {"config_entry_id": "ha-target", "query": query}
        )


def test_notification_query_defaults_preserve_existing_read():
    schema = _test_endpoint_schema("get_in_app_notifications")
    assert schema({"config_entry_id": "ha-target"})["query"] == {}
    assert schema({"config_entry_id": "ha-target", "query": {}})["query"] == {}
    for query in ({"orderby": "desc"}, {"filter": {}}):
        with pytest.raises(vol.Invalid):
            schema({"config_entry_id": "ha-target", "query": query})


async def test_retired_diagnostics_are_not_registered(hass):
    async_setup_services(hass)
    retired = (
        "set_double_tap_locking",
        "set_brightness",
        "set_secure_mode",
        "set_automatic_update_settings",
        "set_device_notifications",
        "set_cloud_attributes",
        "clear_in_app_notification",
        "clear_in_app_notifications",
        "clear_device_history",
        "clear_device_history_v2",
        "get_device_history",
        "get_home_history",
        "get_home_history_v2",
    )
    assert all(not hass.services.has_service("kwikset", action) for action in retired)
    assert hass.services.has_service("kwikset", "set_autolock")
    assert hass.services.has_service("kwikset", "create_access_code")
    assert hass.services.has_service("kwikset", "delete_access_code")
