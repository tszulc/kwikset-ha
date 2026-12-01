"""Slot discovery counts only supported, correlated, successful replies."""

from copy import deepcopy
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.kwikset.access_code_discovery import decode_access_code_slot
from custom_components.kwikset.const import DOMAIN
from custom_components.kwikset.device import AccessCodeSlotData

from .conftest import MOCK_DEVICE_ID
from .test_services import _setup_entry_with_device


def _frame(
    index: int, name: str = "Test user", *, code_length: int = 4, metadata: bytes = b""
) -> str:
    encoded = name.encode("utf-8")
    payload = (
        bytes([index, 0, 0, code_length, index, 0x43 if metadata else 0x13])
        + bytes((code_length + 1) // 2)
        + metadata
        + bytes([2, len(encoded)])
        + encoded
    )
    return (bytes([0x1B, len(payload)]) + payload).hex().upper()


@pytest.mark.parametrize("index", [0, 4, 5, 255])
@pytest.mark.parametrize("name", ["Test user", "Tést", ""])
@pytest.mark.parametrize("code_length", [4, 5])
@pytest.mark.parametrize("metadata", [b"", b"\x01\x04" + bytes(4)])
def test_decode_supported_metadata(
    index: int, name: str, code_length: int, metadata: bytes
) -> None:
    assert decode_access_code_slot(
        _frame(index, name, code_length=code_length, metadata=metadata), index
    ) == {
        "status": "occupied",
        "returned_index": index,
        "name": name,
    }


@pytest.mark.parametrize(
    ("raw", "index", "status", "returned_index"),
    [
        ("1B0200FD", 10, "unavailable", None),
        ("1B0200FD", 0, "unavailable", None),
        ("1B0207FD", 7, "unavailable", None),
        (_frame(3, metadata=b"\x01\x03" + bytes(3)), 3, "unrecognized_reply", 3),
        (_frame(3, metadata=b"\x01\xff"), 3, "unrecognized_reply", 3),
        (_frame(3, metadata=b"\x03\x04" + bytes(4)), 3, "unrecognized_reply", 3),
        ("1B0B0300000403430000010400", 3, "unrecognized_reply", 3),
        (_frame(5), 4, "index_mismatch", 5),
        (_frame(4, code_length=0), 4, "unrecognized_reply", 4),
        (_frame(4, code_length=6), 4, "unrecognized_reply", 4),
        ("1B0A04000005041300000002", 4, "unrecognized_reply", 4),
        ("bad hex", 4, "malformed_reply", None),
        ("1BFF04", 4, "malformed_reply", None),
        ("230104", 4, "malformed_reply", None),
        ("1B0104", 4, "unrecognized_reply", 4),
        (_frame(4).replace("0209", "0309"), 4, "unrecognized_reply", 4),
        (_frame(4).replace("0209", "0208"), 4, "unrecognized_reply", 4),
        ("1B0B04000004041300000201FF", 4, "unrecognized_reply", 4),
    ],
)
def test_unsupported_reply_is_never_counted(
    raw: str, index: int, status: str, returned_index: int | None
) -> None:
    assert decode_access_code_slot(raw, index) == {
        "status": status,
        "returned_index": returned_index,
    }


async def test_discovery_correlates_each_slot_and_preserves_state(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
    await coordinator.async_track_access_code(
        slot=20, name="Existing", code="0000", schedule_type="all_day"
    )
    coordinator._device_reported_slots = {
        21: AccessCodeSlotData(slot=21, occupied=True, crc_token=None, raw_data="")
    }
    original_codes = deepcopy(coordinator.access_codes)
    reported_slots = deepcopy(coordinator._device_reported_slots)
    requested: list[int] = []
    callback = mock_api.subscriptions.set_callback.call_args.args[0]

    async def request(method: str, url: str) -> dict:
        index = int(url.rsplit("/", 1)[1], 16)
        requested.append(index)
        raw = {0: "1B0200FD", 3: "not-hex"}.get(
            index,
            _frame(
                index,
                code_length=5 if index == 1 else 4,
                metadata=b"\x01\x04" + bytes(4) if index == 2 else b"",
            ),
        )
        event = {
            "deviceid": MOCK_DEVICE_ID,
            "operationtype": "SyncAccessCode",
            "accesscodebyindex": raw,
            "lockmqresponse": f"request-{index},{raw},1B",
            "issyncsuccess": True,
        }
        callback("onManageDevice", {"onManageDevice": event})
        return {"data": [{"token": f"request-{index}"}]}

    mock_api._request = AsyncMock(side_effect=request)
    result = await hass.services.async_call(
        DOMAIN,
        "discover_access_codes",
        {"device_id": device_id},
        blocking=True,
        return_response=True,
    )
    assert result is not None
    assert requested == list(range(8))
    assert result["confirmed_count"] == 6
    assert result["slots"][1]["status"] == "occupied"
    assert result["slots"][0] == {
        "requested_index": 0,
        "returned_index": None,
        "status": "unavailable",
    }
    assert result["slots"][4] == {
        "requested_index": 4,
        "returned_index": 4,
        "status": "occupied",
        "name": "Test user",
    }
    assert "accesscodebyindex" not in str(result)
    assert "lockmqresponse" not in str(result)
    assert coordinator.total_access_codes == 8
    for index, entry in original_codes.items():
        assert coordinator.access_codes[index] == entry
    assert coordinator.access_codes[4]["name"] == "Test user"
    assert coordinator.access_codes[4]["source"] == "device"
    assert coordinator.access_codes[4]["code"] == ""
    assert coordinator._device_reported_slots == reported_slots
    assert not coordinator._access_code_reply_listeners


@pytest.mark.parametrize(
    ("sync", "expected"), [(False, "sync_failed"), (None, "sync_unconfirmed")]
)
async def test_unsuccessful_sync_does_not_count(
    hass: HomeAssistant, mock_api: MagicMock, sync: bool | None, expected: str
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.async_capture_access_code_reply = AsyncMock(
        return_value={
            "status": "received",
            "returned_index": 4,
            "reply": {"accesscodebyindex": _frame(4), "issyncsuccess": sync},
        }
    )
    result = await coordinator.async_discover_access_codes(4, 4, wait_seconds=1)
    assert result["confirmed_count"] == 0
    assert result["slots"][0]["status"] == expected


async def test_timeout_is_reported_and_later_slots_are_queried(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.async_capture_access_code_reply = AsyncMock(
        side_effect=[
            {"status": "timed_out", "returned_index": None, "reply": None},
            {
                "status": "received",
                "returned_index": 5,
                "reply": {
                    "accesscodebyindex": _frame(5),
                    "issyncsuccess": True,
                },
            },
        ]
    )
    result = await coordinator.async_discover_access_codes(4, 5, wait_seconds=1)
    assert result["confirmed_count"] == 1
    assert [slot["status"] for slot in result["slots"]] == ["timed_out", "occupied"]


@pytest.mark.parametrize(
    "data",
    [
        {"start_index": 5, "end_index": 4},
        {"start_index": 0, "end_index": 16},
        {"start_index": -1},
        {"end_index": 256},
        {"timeout": 0},
        {"timeout": 31},
    ],
)
async def test_invalid_ranges_never_query_cloud(
    hass: HomeAssistant, mock_api: MagicMock, data: dict
) -> None:
    device_id, _ = await _setup_entry_with_device(hass, mock_api)
    mock_api._request = AsyncMock()
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            "discover_access_codes",
            {"device_id": device_id, **data},
            blocking=True,
            return_response=True,
        )
    mock_api._request.assert_not_awaited()


async def test_cloud_error_does_not_expose_payload(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
    mock_api._request = AsyncMock(side_effect=ValueError("private reply"))
    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            DOMAIN,
            "discover_access_codes",
            {"device_id": device_id},
            blocking=True,
            return_response=True,
        )
    assert "private reply" not in str(error.value)
    assert not coordinator._access_code_reply_listeners


async def test_full_range_boundary_queries_hex_indexes_sequentially(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, coordinator = await _setup_entry_with_device(hass, mock_api)
    mock_api._request = AsyncMock(return_value={"data": []})
    result = await hass.services.async_call(
        DOMAIN,
        "discover_access_codes",
        {"device_id": device_id, "start_index": 240, "end_index": 255},
        blocking=True,
        return_response=True,
    )
    assert result is not None
    assert result["confirmed_count"] == 0
    assert all(slot["status"] == "missing_token" for slot in result["slots"])
    assert [
        call.args[1].rsplit("/", 1)[1] for call in mock_api._request.await_args_list
    ] == [f"{index:X}" for index in range(240, 256)]
    assert not coordinator._access_code_reply_listeners
