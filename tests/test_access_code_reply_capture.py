"""Token-correlated access-code capture handles races without decoding occupancy."""

import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.kwikset.const import DOMAIN
from custom_components.kwikset.device import AccessCodeSlotData

from .conftest import MOCK_DEVICE_ID
from .test_services import _setup_entry_with_device

CAPTURE_ACTIONS = [
    pytest.param("get_access_code_slot_crc", "accesscodebyindex", 0x1B, id="slot"),
    pytest.param("get_access_code_block8_crc", "accesscodeeight", 0x23, id="block8"),
    pytest.param(
        "get_access_code_block64_crc", "accesscodesixtyfour", 0x21, id="block64"
    ),
]
ACK = {"data": [{"token": "request-token", "lastupdatestatus": 123}], "total": 1}


def _reply(
    field: str, command: int, index: int, request_id: str = "request-token"
) -> dict:
    payload = (
        (bytes([index]) + bytes(7) + bytes([2, 0]))
        if command == 0x1B
        else bytes([index]) + bytes(32)
    )
    raw = (bytes([command, len(payload)]) + payload).hex().upper()
    return {
        "deviceid": MOCK_DEVICE_ID,
        "email": "private@example.com",
        "operationtype": "SyncAccessCode",
        "lockmqresponse": f"{request_id},{raw},{command:X}",
        field: raw,
        "issyncsuccess": True,
        "failurereason": None,
    }


@pytest.mark.parametrize(("service", "field", "command"), CAPTURE_ACTIONS)
class TestAccessCodeReplyCapture:
    @pytest.mark.parametrize("before_ack", [True, False])
    async def test_reply_before_or_after_ack(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        field: str,
        command: int,
        before_ack: bool,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        await coordinator.async_track_access_code(
            slot=4, name="Synthetic code", code="0000", schedule_type="all_day"
        )
        original_codes = deepcopy(coordinator.access_codes)
        event = _reply(field, command, 4)
        callback = mock_api.subscriptions.set_callback.call_args.args[0]

        def emit() -> None:
            callback("onManageDevice", {"onManageDevice": event})

        async def request(*args: object) -> dict:
            if before_ack:
                emit()
            else:
                asyncio.get_running_loop().call_soon(emit)
            return deepcopy(ACK)

        mock_api._request = AsyncMock(side_effect=request)
        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id, "index": 4, "wait_for_update": True},
            blocking=True,
            return_response=True,
        )

        assert result is not None
        assert result["status"] == "received"
        assert result["response"] == ACK
        assert result["requested_index"] == result["returned_index"] == 4
        assert result["reply"][field] == event[field]
        assert "email" not in result["reply"]
        assert "deviceid" not in result["reply"]
        assert coordinator.access_codes == original_codes
        assert not coordinator._access_code_reply_listeners

    async def test_unrelated_events_do_not_satisfy_capture(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        field: str,
        command: int,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        expected = _reply(field, command, 4)
        callback = mock_api.subscriptions.set_callback.call_args.args[0]

        async def request(*args: object) -> dict:
            events = [
                _reply(field, command, 5, "other-token"),
                {**expected, "deviceid": "another-device"},
                _reply("other-field", command, 4),
                _reply(field, 0x11, 4),
                {**expected, "lockmqresponse": "malformed"},
                {**expected, field: "different-payload"},
            ]
            for event in [*events, expected]:
                callback("onManageDevice", {"onManageDevice": event})
            return deepcopy(ACK)

        mock_api._request = AsyncMock(side_effect=request)
        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id, "index": 4, "wait_for_update": True},
            blocking=True,
            return_response=True,
        )
        assert result is not None
        assert result["status"] == "received"
        assert result["reply"][field] == expected[field]
        assert not coordinator._access_code_reply_listeners

    @pytest.mark.parametrize("returned_index", [0, 16])
    async def test_token_matched_index_mismatch_is_returned(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        field: str,
        command: int,
        returned_index: int,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        event = _reply(field, command, returned_index)

        async def request(*args: object) -> dict:
            coordinator.handle_realtime_event(event)
            return deepcopy(ACK)

        mock_api._request = AsyncMock(side_effect=request)
        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id, "index": 10, "wait_for_update": True},
            blocking=True,
            return_response=True,
        )
        assert result is not None
        assert result["status"] == "index_mismatch"
        assert result["requested_index"] == 10
        assert result["returned_index"] == returned_index
        assert result["reply"][field] == event[field]

    @pytest.mark.parametrize(
        "response", [{}, {"data": []}, {"data": [{"token": None}]}]
    )
    async def test_missing_ack_token_is_explicit(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        field: str,
        command: int,
        response: dict,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        mock_api._request = AsyncMock(return_value=response)
        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id, "index": 4, "wait_for_update": True},
            blocking=True,
            return_response=True,
        )
        assert result is not None
        assert result["status"] == "missing_token"
        assert result["response"] == response
        assert result["reply"] is None
        assert not coordinator._access_code_reply_listeners

    @pytest.mark.parametrize("raw", ["not-hex", "1BFF00"])
    async def test_malformed_frame_is_preserved_and_flagged(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        field: str,
        command: int,
        raw: str,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        event = _reply(field, command, 4)
        event.update({field: raw, "lockmqresponse": f"request-token,{raw},{command:X}"})

        async def request(*args: object) -> dict:
            coordinator.handle_realtime_event(event)
            return deepcopy(ACK)

        mock_api._request = AsyncMock(side_effect=request)
        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id, "index": 4, "wait_for_update": True},
            blocking=True,
            return_response=True,
        )
        assert result is not None
        assert result["status"] == "malformed_reply"
        assert result["reply"][field] == raw
        assert result["returned_index"] is None

    @pytest.mark.parametrize("wait_seconds", [0, 31, "invalid"])
    async def test_invalid_wait_timeout_rejected(
        self,
        hass: HomeAssistant,
        mock_api: MagicMock,
        *,
        service: str,
        field: str,
        command: int,
        wait_seconds: object,
    ) -> None:
        device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
        mock_api._request = AsyncMock()
        with pytest.raises(vol.Invalid):
            await hass.services.async_call(
                DOMAIN,
                service,
                {
                    "device_id": device_id,
                    "index": 4,
                    "wait_for_update": True,
                    "timeout": wait_seconds,
                },
                blocking=True,
                return_response=True,
            )
        mock_api._request.assert_not_awaited()
        assert not coordinator._access_code_reply_listeners


async def test_timeout_preserves_ack_and_cleans_up(
    hass: HomeAssistant,
    mock_api: MagicMock,
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    result = await coordinator.async_capture_access_code_reply(
        AsyncMock(return_value=deepcopy(ACK)),
        4,
        field="accesscodebyindex",
        command=0x1B,
        wait_seconds=0,
    )
    assert result["status"] == "timed_out"
    assert result["response"] == ACK
    assert result["reply"] is None
    assert not coordinator._access_code_reply_listeners


async def test_request_failure_cleans_up(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
    mock_api._request = AsyncMock(side_effect=ValueError("private response"))
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "get_access_code_slot_crc",
            {"device_id": device_id, "index": 4, "wait_for_update": True},
            blocking=True,
            return_response=True,
        )
    assert not coordinator._access_code_reply_listeners


async def test_cancelled_wait_cleans_up(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    started = asyncio.Event()

    async def request(index: int) -> dict:
        started.set()
        return deepcopy(ACK)

    task = asyncio.create_task(
        coordinator.async_capture_access_code_reply(
            request,
            4,
            field="accesscodebyindex",
            command=0x1B,
            wait_seconds=20,
        )
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not coordinator._access_code_reply_listeners


async def test_concurrent_requests_do_not_exchange_replies(
    hass: HomeAssistant,
    mock_api: MagicMock,
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    started: asyncio.Queue[int] = asyncio.Queue()

    async def request(index: int) -> dict:
        started.put_nowait(index)
        return {"data": [{"token": f"request-{index}"}]}

    tasks = [
        asyncio.create_task(
            coordinator.async_capture_access_code_reply(
                request,
                index,
                field="accesscodebyindex",
                command=0x1B,
                wait_seconds=1,
            )
        )
        for index in [4, 5]
    ]
    await started.get()
    await started.get()
    coordinator.handle_realtime_event(_reply("accesscodebyindex", 0x1B, 5, "request-5"))
    assert not tasks[0].done()
    coordinator.handle_realtime_event(_reply("accesscodebyindex", 0x1B, 4, "request-4"))
    results = await asyncio.gather(*tasks)
    assert [r["returned_index"] for r in results] == [4, 5]
    assert all(r["status"] == "received" for r in results)
    assert not coordinator._access_code_reply_listeners


@pytest.mark.parametrize(
    ("index", "raw"), [(0, "1B0200FD"), (10, "1B0200FD"), (7, "1B0207FD")]
)
async def test_short_reply_has_no_returned_slot(
    hass: HomeAssistant, mock_api: MagicMock, index: int, raw: str
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)

    async def request(*args: object) -> dict:
        coordinator.handle_realtime_event(
            {
                "deviceid": MOCK_DEVICE_ID,
                "accesscodebyindex": raw,
                "lockmqresponse": f"request-id,{raw},1B",
                "issyncsuccess": True,
            }
        )
        return {"data": [{"token": "request-id"}]}

    mock_api._request = AsyncMock(side_effect=request)
    result = await hass.services.async_call(
        DOMAIN,
        "get_access_code_slot_crc",
        {"device_id": device_id, "index": index, "wait_for_update": True},
        blocking=True,
        return_response=True,
    )
    assert result is not None
    assert result["status"] == "unavailable"
    assert result["returned_index"] is None


@pytest.mark.parametrize("raw", ["1B0200FD", "not-hex"])
async def test_diagnostic_frame_preserves_reported_slots(
    hass: HomeAssistant, mock_api: MagicMock, raw: str
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    existing = AccessCodeSlotData(slot=4, occupied=True, crc_token=None, raw_data="")
    coordinator._device_reported_slots = {4: existing}
    coordinator.handle_realtime_event(
        {
            "deviceid": MOCK_DEVICE_ID,
            "accesscodebyindex": raw,
            "lockmqresponse": f"request-id,{raw},1B",
            "issyncsuccess": True,
        }
    )
    assert coordinator._device_reported_slots == {4: existing}
