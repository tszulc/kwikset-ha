"""Opaque CRC diagnostics never create occupied slots or replace known slots."""

import logging
from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.kwikset.device import AccessCodeSlotData

from .conftest import MOCK_DEVICE_ID
from .test_access_code_discovery import _frame
from .test_services import _setup_entry_with_device


@pytest.mark.parametrize(
    "field", ["accesscodecrc", "accesscodeeight", "accesscodesixtyfour"]
)
@pytest.mark.parametrize(
    "raw", ["FFFFFFFFFFFFFFFF", "03", "232101" + "FF" * 32, "212101" + "FF" * 32]
)
async def test_checksum_never_becomes_occupancy(
    hass: HomeAssistant, mock_api: MagicMock, field: str, raw: str
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    assert coordinator._discover_device_slots({field: raw}) == {}
    coordinator.handle_realtime_event({"deviceid": MOCK_DEVICE_ID, field: raw})
    assert coordinator.total_access_codes == 0
    existing = AccessCodeSlotData(slot=4, occupied=True, crc_token=None, raw_data=None)
    coordinator._device_reported_slots = {4: existing}
    coordinator.handle_realtime_event({"deviceid": MOCK_DEVICE_ID, field: raw})
    assert coordinator._device_reported_slots == {4: existing}


async def test_structured_slot_data_still_merges(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    coordinator.handle_realtime_event(
        {"deviceid": MOCK_DEVICE_ID, "accesscodebyindex": {"4": True}}
    )
    assert coordinator.occupied_slots == [4]
    coordinator.handle_realtime_event(
        {"deviceid": MOCK_DEVICE_ID, "accesscodebyindex": '{"5": true}'}
    )
    assert coordinator.occupied_slots == [4, 5]


async def test_debug_logging_omits_raw_payloads(
    hass: HomeAssistant, mock_api: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    caplog.set_level(logging.DEBUG, logger="custom_components.kwikset")
    raw = _frame(4, "Private synthetic name")
    marker = "private-payload-marker"
    callback = mock_api.subscriptions.set_callback.call_args.args[0]
    callback("onManageDevice", {"email": marker, "lockmqresponse": raw})
    callback(
        "onManageDevice",
        {
            "deviceid": MOCK_DEVICE_ID,
            "email": marker,
            "accesscodebyindex": raw,
            "lockmqresponse": f"request-id,{raw},1B",
        },
    )
    coordinator._parse_access_code_by_index(raw)
    coordinator._handle_lock_mq_response(marker)
    coordinator._handle_single_access_code_crc(marker)
    assert raw not in caplog.text
    assert marker not in caplog.text
    assert "Private synthetic name" not in caplog.text
    assert "Real-time event for device" in caplog.text


@pytest.mark.parametrize(
    ("field", "command"),
    [
        ("accesscodebyindex", 0x1B),
        ("accesscodeeight", 0x23),
        ("accesscodesixtyfour", 0x21),
    ],
)
async def test_diagnostic_reply_does_not_log_parse_failure(
    hass: HomeAssistant,
    mock_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
    field: str,
    command: int,
) -> None:
    _, coordinator = await _setup_entry_with_device(hass, mock_api)
    caplog.set_level(logging.DEBUG, logger="custom_components.kwikset")
    raw = _frame(4) if command == 0x1B else (bytes([command, 33, 1]) + bytes(32)).hex()
    coordinator.handle_realtime_event(
        {
            "deviceid": MOCK_DEVICE_ID,
            field: raw,
            "lockmqresponse": f"request-id,{raw},{command:X}",
            "issyncsuccess": True,
        }
    )
    assert "Could not parse" not in caplog.text
    assert "Unsupported structured" not in caplog.text


async def test_raw_logging_requires_explicit_opt_in_and_can_be_disabled(
    hass: HomeAssistant, mock_api: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    await _setup_entry_with_device(hass, mock_api)
    caplog.set_level(logging.DEBUG, logger="custom_components.kwikset")
    caplog.set_level(logging.DEBUG, logger="custom_components.kwikset.raw_payloads")
    callback = mock_api.subscriptions.set_callback.call_args.args[0]
    event = {"deviceid": MOCK_DEVICE_ID, "lockmqresponse": "synthetic-raw-marker"}
    callback("onManageDevice", {"onManageDevice": event})
    assert "SENSITIVE raw WebSocket payload" in caplog.text
    assert "synthetic-raw-marker" in caplog.text
    caplog.clear()
    caplog.set_level(logging.WARNING, logger="custom_components.kwikset.raw_payloads")
    caplog.set_level(logging.DEBUG, logger="custom_components.kwikset")
    callback("onManageDevice", {"onManageDevice": event})
    assert "synthetic-raw-marker" not in caplog.text
    assert "Real-time event for device" in caplog.text
