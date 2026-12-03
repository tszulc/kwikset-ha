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

from custom_components.kwikset.const import CONF_HOME_ID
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
    ("get_device_logs", "GET", "logs/devices/lock-id"),
    ("get_device_history", "GET", "devices_v4/lock-id/history_v4"),
    ("get_home_history", "GET", "homes/home-id/history"),
    ("get_home_history_v2", "GET", "homes/home-id/history_v2"),
    (
        "clear_in_app_notification",
        "DELETE",
        "users/me/inappnotifications/notification-1",
    ),
    ("clear_in_app_notifications", "DELETE", "users/me/inappnotifications"),
    ("get_device_metadata_v1", "GET", "devices/lock-id"),
    ("get_home_devices_v2", "GET", "homes_v2/home-id/devices"),
    ("set_cloud_attributes", "PATCH", "devices/lock-id/thing-attributes"),
    ("check_device_name", "GET", "devices/checkdevicename"),
    ("clear_device_logs", "DELETE", "logs/devices/lock-id"),
    ("clear_device_history", "DELETE", "devices/lock-id/history"),
    ("clear_device_history_v2", "DELETE", "devices/lock-id/history_v2"),
]

CONFIG_ENTRY_ACTIONS = {
    "get_in_app_notifications",
    "get_home_history",
    "get_home_history_v2",
    "clear_in_app_notification",
    "clear_in_app_notifications",
    "get_home_devices_v2",
    "check_device_name",
}

NAME_QUERY = {"devicename": "Front Door & Garage"}
OPTIONAL_QUERIES = {
    "get_device_logs": {"pageSize": "20", "recordId": "7"},
    "get_in_app_notifications": {
        "top": "10",
        "startkey": "cursor&value",
        "filter": "vendor-filter",
        "orderBy": "desc",
    },
    "get_home_history": {
        "startkey": "cursor&value",
        "top": "10",
        "fromdate": "from-value",
        "toDate": "to-value",
        "filter": "vendor-filter",
        "orderby": "desc",
    },
    "get_home_history_v2": {
        "startkey": "cursor&value",
        "top": "10",
        "fromdate": "from-value",
        "toDate": "to-value",
        "filter": "vendor-filter",
        "orderby": "desc",
    },
}


@pytest.mark.parametrize(("action", "method", "path"), ENDPOINTS)
@pytest.mark.parametrize("use_app_endpoint", [False, True])
@pytest.mark.usefixtures("socket_enabled")
async def test_registered_actions_over_http(  # noqa: PLR0915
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
        if action not in CONFIG_ENTRY_ACTIONS:
            assert request.headers["x-fw-ver"] == "1.2.3"
        assert dict(request.query) == (
            {"top": "17"}
            if action == "get_device_history"
            else NAME_QUERY
            if action == "check_device_name"
            else OPTIONAL_QUERIES.get(action, {})
        )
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
        if method == "PATCH":
            fields["payload"] = deepcopy(payload)
        if action == "clear_in_app_notification":
            fields["notification_id"] = "notification-1"
        if action == "get_device_history":
            fields["top"] = 17
        if action == "check_device_name":
            fields["query"] = deepcopy(NAME_QUERY)
        if action in OPTIONAL_QUERIES:
            fields["query"] = deepcopy(OPTIONAL_QUERIES[action])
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
@pytest.mark.parametrize(
    ("action", "path"),
    [
        ("set_brightness", "/prod_v1/devices/lock-id/brightness"),
        ("clear_in_app_notifications", "/prod_v1/users/me/inappnotifications"),
        ("clear_device_logs", "/prod_v1/logs/devices/lock-id"),
        ("clear_device_history", "/prod_v1/devices/lock-id/history"),
        ("clear_device_history_v2", "/prod_v1/devices/lock-id/history_v2"),
        ("get_device_logs", "/prod_v1/logs/devices/lock-id"),
        ("get_in_app_notifications", "/prod_v1/users/me/inappnotifications"),
    ],
)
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
    """Never retry or redirect writes, and sanitize errors while accepting empty replies."""
    requests = []

    async def respond(request):
        requests.append(request.path)
        if action.startswith("clear_"):
            assert request.method == "DELETE"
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
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_coordinator",
            lambda *_: coordinator,
        )
        entry = MagicMock()
        entry.runtime_data.client = client
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_config_entry", lambda *_: entry
        )
        async_setup_services(hass)
        call = hass.services.async_call(
            "kwikset",
            action,
            {"device_id": "ha-target", "payload": {}}
            if action == "set_brightness"
            else {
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
            assert caught.value.translation_placeholders == {
                "error_detail": f"HTTP {status}"
            }
            assert caught.value.translation_key == (
                "test_endpoint_read_failed"
                if action.startswith("get_")
                else "test_endpoint_failed"
            )
            assert "private-error-payload" not in str(caught.value)
            coordinator._raise_auth_failed.assert_not_called()
        assert requests == [path]


@pytest.mark.parametrize("failure", [TimeoutError, OSError])
@pytest.mark.parametrize(
    "action",
    [
        "set_secure_mode",
        "clear_in_app_notifications",
        "clear_device_logs",
        "clear_device_history",
        "clear_device_history_v2",
    ],
)
async def test_uncertain_write_is_not_retried(hass, monkeypatch, failure, action):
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
    entry = MagicMock()
    entry.runtime_data.client = client
    monkeypatch.setattr(
        "custom_components.kwikset.services._resolve_config_entry", lambda *_: entry
    )
    async_setup_services(hass)
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            "kwikset",
            action,
            {"device_id": "ha-target", "payload": {}}
            if action == "set_secure_mode"
            else {
                "config_entry_id"
                if action in CONFIG_ENTRY_ACTIONS
                else "device_id": "ha-target"
            },
            blocking=True,
            return_response=True,
        )
    assert caught.value.translation_placeholders == {"error_detail": failure.__name__}
    assert "private-error-payload" not in str(caught.value)
    client.websession.request.assert_called_once()


@pytest.mark.parametrize(("action", "method", "_path"), ENDPOINTS)
def test_request_validation(action, method, _path):
    schema = _test_endpoint_schema(action)
    target = "config_entry_id" if action in CONFIG_ENTRY_ACTIONS else "device_id"
    valid = {target: "ha-target"}
    if method == "PATCH":
        with pytest.raises(vol.Invalid):
            schema(valid)
        for payload in (None, [], "{}", 1, True):
            with pytest.raises(vol.Invalid):
                schema({**valid, "payload": payload})
        valid["payload"] = {}
    if action == "clear_in_app_notification":
        with pytest.raises(vol.Invalid):
            schema(valid)
        valid["notification_id"] = "notification-1"
    if action == "check_device_name":
        with pytest.raises(vol.Invalid):
            schema(valid)
        valid["query"] = deepcopy(NAME_QUERY)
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
    if method != "PATCH":
        with pytest.raises(vol.Invalid):
            schema({**valid, "payload": {}})


@pytest.mark.parametrize(
    "notification_id", ["", ".", "..", " ", "id\n", "id with space"]
)
def test_invalid_notification_id(notification_id):
    schema = _test_endpoint_schema("clear_in_app_notification")
    with pytest.raises(vol.Invalid):
        schema({"config_entry_id": "ha-target", "notification_id": notification_id})


@pytest.mark.parametrize("top", [0, -1, "invalid", None])
def test_invalid_history_limit(top):
    schema = _test_endpoint_schema("get_device_history")
    assert schema({"device_id": "ha-target"})["top"] == 200
    with pytest.raises(vol.Invalid):
        schema({"device_id": "ha-target", "top": top})


@pytest.mark.usefixtures("socket_enabled")
async def test_notification_id_is_a_single_path_segment(
    hass,
    aiohttp_server,
    monkeypatch,
):
    requests = []

    async def respond(request):
        requests.append(request.raw_path)
        assert request.method == "DELETE"
        assert not request.query
        assert await request.read() == b""
        return web.Response(status=204)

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
        entry = MagicMock()
        entry.runtime_data.client = client
        monkeypatch.setattr(
            "custom_components.kwikset.services._resolve_config_entry", lambda *_: entry
        )
        async_setup_services(hass)
        result = await hass.services.async_call(
            "kwikset",
            "clear_in_app_notification",
            {"config_entry_id": "ha-target", "notification_id": "notice/a?b#c%2"},
            blocking=True,
            return_response=True,
        )
        assert result == {"http_status": 204, "response": None}
        assert requests == [
            "/prod_v1/users/me/inappnotifications/notice%2Fa%3Fb%23c%252"
        ]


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
    schema = _test_endpoint_schema("check_device_name")
    with pytest.raises(vol.Invalid):
        schema({"config_entry_id": "ha-target", "query": query})


@pytest.mark.parametrize("action", list(OPTIONAL_QUERIES))
def test_optional_query_defaults_preserve_existing_reads(action):
    target = "device_id" if action == "get_device_logs" else "config_entry_id"
    schema = _test_endpoint_schema(action)
    assert schema({target: "ha-target"})["query"] == {}
    assert schema({target: "ha-target", "query": {}})["query"] == {}


@pytest.mark.parametrize(
    ("action", "query"),
    [
        ("get_device_logs", {"pagesize": 20}),
        ("get_device_logs", {"pageSize": "invalid"}),
        ("get_device_logs", {"recordId": []}),
        ("get_in_app_notifications", {"orderby": "desc"}),
        ("get_in_app_notifications", {"filter": {}}),
        ("get_home_history", {"orderBy": "desc"}),
        ("get_home_history_v2", {"todate": "value"}),
        ("get_home_history_v2", {"top": []}),
    ],
)
def test_optional_queries_reject_unknown_keys_and_wrong_types(action, query):
    target = "device_id" if action == "get_device_logs" else "config_entry_id"
    with pytest.raises(vol.Invalid):
        _test_endpoint_schema(action)({target: "ha-target", "query": query})
