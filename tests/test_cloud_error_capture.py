"""Exercise diagnostic error capture through the real HTTP client."""

from __future__ import annotations

import logging
from collections.abc import Awaitable
from collections.abc import Callable
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from aiohttp import ClientSession
from aiohttp import TCPConnector
from aiohttp import web
from aiohttp.resolver import ThreadedResolver
from aiohttp.test_utils import TestServer
from aiokwikset import API
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.kwikset.device import KwiksetDeviceDataUpdateCoordinator
from custom_components.kwikset.services import _access_code_query_error_detail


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
    ("status", "response_kind"), [(200, "json"), (400, "json"), (400, "text")]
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

    async def respond(request: web.Request) -> web.Response:
        assert request.method == "GET"
        assert not await request.read()
        assert request.headers["Authorization"] == f"Bearer {tokens[0]}"
        if response_kind == "text":
            return web.Response(
                text=f"Missing x-fw-ver {' '.join(tokens)} "
                + "x" * 5000
                + "private-tail",
                status=status,
            )
        return web.json_response(response, status=status)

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
        if status == 400:
            with pytest.raises(HomeAssistantError) as exc_info:
                await getattr(coordinator, method)(use_app_endpoint=use_app_endpoint)
            if response_kind == "json":
                assert _access_code_query_error_detail(exc_info.value) == "HTTP 400"
        else:
            assert (
                await getattr(coordinator, method)(use_app_endpoint=use_app_endpoint)
                == response
            )

    should_capture = status == 400 and raw_level == logging.DEBUG
    assert ("Missing x-fw-ver" in caplog.text) == should_capture
    assert ("SENSITIVE cloud diagnostic error" in caplog.text) == should_capture
    if should_capture:
        assert "<REDACTED>" in caplog.text
        assert "HTTP 400" in caplog.text
        assert "on 127.0.0.1" in caplog.text
        if response_kind == "text":
            assert "[truncated]" in caplog.text
            assert "private-tail" not in caplog.text
    assert all(token not in caplog.text for token in tokens)
    assert "Authorization" not in caplog.text
