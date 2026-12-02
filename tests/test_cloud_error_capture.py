"""Exercise diagnostic error capture through the real HTTP client."""

from __future__ import annotations

import logging
from collections.abc import Awaitable
from collections.abc import Callable
from unittest.mock import ANY
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from aiohttp import ClientSession
from aiohttp import TCPConnector
from aiohttp import web
from aiohttp.resolver import ThreadedResolver
from aiohttp.test_utils import TestServer
from aiokwikset import API
from aiokwikset.errors import RequestError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator
from custom_components.kwikset.services import _access_code_query_error_detail


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        (
            {
                "productid": "22",
                "productvariant": "01",
                "hardwarevariant": "9",
                "bleadvertisement": "08",
                "firmwarebundleversion": "04.01.94.12",
            },
            {"x-fw-ver": "04.01.94.12", "x-dev-typ": "8", "x-hw-var": "1"},
        ),
        (
            {
                "productid": 17,
                "productvariant": 9,
                "hardwarevariant": "02",
                "bleadvertisement": 7,
                "firmwarebundleversion": "1.2.3",
            },
            {"x-fw-ver": "1.2.3", "x-dev-typ": "7", "x-hw-var": "2"},
        ),
        ({"productid": 22, "hardwarevariant": "9"}, {}),
        ({}, {}),
        (
            {
                "firmwarebundleversion": "1.2\r\ninjected: true",
                "bleadvertisement": "8\n",
                "hardwarevariant": None,
            },
            {},
        ),
        (
            {
                "firmwarebundleversion": "null",
                "bleadvertisement": True,
                "productid": 22,
                "productvariant": 1.5,
            },
            {},
        ),
    ],
)
async def test_cloud_diagnostic_header_values(
    hass: HomeAssistant,
    mock_config_entry: MagicMock,
    info: dict,
    expected: dict,
) -> None:
    """Use observed device fields, the correct variant branch, and valid values."""
    api = MagicMock()
    api._request = AsyncMock(return_value={"data": []})
    coordinator = KwiksetDeviceDataUpdateCoordinator(
        hass=hass,
        api_client=api,
        device_id="test-lock",
        device_name="Test lock",
        update_interval=30,
        config_entry=mock_config_entry,
    )
    coordinator._device_info = info
    await coordinator.get_firmware_info()
    api._request.assert_awaited_once_with(
        "get",
        "https://ynk95r1v52.execute-api.us-east-1.amazonaws.com/prod_v1/devices_v2/test-lock/firmware",
        headers={"x-app-ver": "2.12.0", "x-platform": "android", **expected},
        raise_for_status=ANY,
    )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get_firmware_info", "devices_v2/lock-id/firmware"),
        ("get_product_info", "devices/lock-id/productsku"),
    ],
)
@pytest.mark.parametrize("raw_level", [logging.NOTSET, logging.DEBUG, logging.WARNING])
@pytest.mark.parametrize("use_app_endpoint", [False, True])
@pytest.mark.parametrize(
    ("status", "response_kind"),
    [(200, "json"), (400, "json"), (400, "text"), (500, "json")],
)
@pytest.mark.usefixtures("socket_enabled")
async def test_cloud_error_capture(
    *,
    hass: HomeAssistant,
    mock_config_entry: MagicMock,
    aiohttp_server: Callable[[web.Application], Awaitable[TestServer]],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    method: str,
    path: str,
    raw_level: int,
    use_app_endpoint: bool,
    status: int,
    response_kind: str,
) -> None:
    """Capture error bodies only on explicit opt-in without losing HTTP status."""
    tokens = ("synthetic-id-token", "synthetic-access-token", "synthetic-refresh-token")
    response = {"message": "Missing x-fw-ver", "echo": " ".join(tokens)}

    request_count = 0

    async def respond(request: web.Request) -> web.Response:
        nonlocal request_count
        request_count += 1
        assert request.method == "GET"
        assert not await request.read()
        assert request.headers["Authorization"] == f"Bearer {tokens[0]}"
        assert request.headers["x-app-ver"] == "2.12.0"
        assert request.headers["x-platform"] == "android"
        assert request.headers["x-fw-ver"] == "04.01.94.12"
        assert request.headers["x-dev-typ"] == "8"
        assert request.headers["x-hw-var"] == "1"
        assert "x-app-name" not in request.headers
        if response_kind == "text":
            return web.Response(
                text=f"Missing x-fw-ver {' '.join(tokens)} "
                + "x" * 5000
                + "private-tail",
                status=status,
            )
        return web.json_response(response, status=status, headers={"x-fw-ver": "9.9.9"})

    app = web.Application()
    prefix = "/app" if use_app_endpoint else "/prod_v1"
    app.router.add_get(f"{prefix}/{path}", respond)
    server = await aiohttp_server(app)
    monkeypatch.setattr(
        "custom_components.kwikset.device.API_BASE_URL",
        str(server.make_url("/")).rstrip("/"),
    )
    monkeypatch.setattr(
        "custom_components.kwikset.device.APP_API_BASE_URL",
        str(server.make_url("/app")),
    )
    monkeypatch.setattr("custom_components.kwikset.device.RETRY_DELAY_SECONDS", 0)
    caplog.set_level(logging.DEBUG, logger="custom_components.kwikset")
    caplog.set_level(raw_level, logger="custom_components.kwikset.raw_payloads")

    async with ClientSession(
        connector=TCPConnector(resolver=ThreadedResolver())
    ) as session:
        api = API(
            websession=session,
            id_token=tokens[0],
            access_token=tokens[1],
            refresh_token=tokens[2],
        )
        monkeypatch.setattr(api, "async_check_token", AsyncMock())
        coordinator = KwiksetDeviceDataUpdateCoordinator(
            hass=hass,
            api_client=api,
            device_id="lock-id",
            device_name="Test lock",
            update_interval=30,
            config_entry=mock_config_entry,
        )
        coordinator._device_info = {
            "productid": 22,
            "productvariant": 1,
            "hardwarevariant": "9",
            "firmwarebundleversion": "04.01.94.12",
            "bleadvertisement": "8",
        }
        if status >= 400:
            with pytest.raises((HomeAssistantError, RequestError)) as exc_info:
                await getattr(coordinator, method)(use_app_endpoint=use_app_endpoint)
            assert _access_code_query_error_detail(exc_info.value) == f"HTTP {status}"
        else:
            assert (
                await getattr(coordinator, method)(use_app_endpoint=use_app_endpoint)
                == response
            )

    assert request_count == (3 if status == 500 else 1)
    assert coordinator.firmware_target_version == ("9.9.9" if status == 200 else None)
    should_capture = status >= 400 and raw_level == logging.DEBUG
    assert ("Missing x-fw-ver" in caplog.text) == should_capture
    if should_capture:
        assert "<REDACTED>" in caplog.text
        assert f"HTTP {status}" in caplog.text
        assert "on 127.0.0.1" in caplog.text
        if response_kind == "text":
            assert "[truncated]" in caplog.text
            assert "private-tail" not in caplog.text
    assert all(token not in caplog.text for token in tokens)
    assert "Authorization" not in caplog.text
