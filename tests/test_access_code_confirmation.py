"""Token-correlated mutation confirmation and observed inventory are separate."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.kwikset.const import DOMAIN

from .conftest import MOCK_DEVICE_ID
from .test_access_code_discovery import _frame
from .test_services import _setup_entry_with_device

OPERATION_TOKEN = "request-token"


def _event(
    *, command: str = "15", success: bool = True, request_id: str = "request-token"
) -> dict:
    return {
        "deviceid": MOCK_DEVICE_ID,
        "lockmqresponse": f"{request_id},030107,{command}",
        "issyncsuccess": success,
        "email": "private-marker",
        "failurereason": "private-marker",
    }


@pytest.mark.parametrize("before_ack", [True, False])
@pytest.mark.parametrize("command", ["15", "A0"])
async def test_capture_before_or_after_ack_including_unknown_command(
    hass: HomeAssistant, mock_api: MagicMock, *, before_ack: bool, command: str
) -> None:
    _, co = await _setup_entry_with_device(hass, mock_api, confirm_mutations=False)

    async def request():
        co.handle_realtime_event(_event(request_id="unrelated"))
        co.handle_realtime_event({**_event(), "deviceid": "other-device"})
        if before_ack:
            co.handle_realtime_event(_event(command=command))
        else:
            asyncio.get_running_loop().call_soon(
                co.handle_realtime_event, _event(command=command)
            )
        return SimpleNamespace(token=OPERATION_TOKEN)

    query = AsyncMock(side_effect=request)
    result = await co.async_confirm_access_code_operation(query, wait_seconds=1)
    assert result["status"] == "confirmed"
    assert result["command"] == int(command, 16)
    assert result["assigned_slot"] == (7 if command == "15" else None)
    assert "private-marker" not in str(result)
    assert "030107" not in str(result)
    query.assert_awaited_once()
    assert not co._access_code_reply_listeners


async def test_timeout_failure_missing_token_and_exception_clean_up(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    _, co = await _setup_entry_with_device(hass, mock_api, confirm_mutations=False)
    for response in [{}, {"data": []}, {"data": [{"token": None}]}]:
        result = await co.async_confirm_access_code_operation(
            AsyncMock(return_value=response), wait_seconds=0
        )
        assert result["status"] == "missing_token"
        assert not co._access_code_reply_listeners
    query = AsyncMock(return_value=SimpleNamespace(token=OPERATION_TOKEN))
    result = await co.async_confirm_access_code_operation(query, wait_seconds=0)
    assert result["status"] == "unconfirmed"
    query.assert_awaited_once()
    assert not co._access_code_reply_listeners
    with pytest.raises(ValueError, match="transport"):
        await co.async_confirm_access_code_operation(
            AsyncMock(side_effect=ValueError("transport"))
        )
    assert not co._access_code_reply_listeners


async def test_cancellation_cleans_up(hass: HomeAssistant, mock_api: MagicMock) -> None:
    _, co = await _setup_entry_with_device(hass, mock_api, confirm_mutations=False)
    started = asyncio.Event()

    async def request():
        started.set()
        return SimpleNamespace(token=OPERATION_TOKEN)

    task = asyncio.create_task(co.async_confirm_access_code_operation(request))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not co._access_code_reply_listeners


@pytest.mark.parametrize("operation", ["create", "edit", "delete", "enable", "disable"])
@pytest.mark.parametrize("success", [True, False])
async def test_service_changes_metadata_only_on_device_confirmation(
    hass: HomeAssistant, mock_api: MagicMock, operation: str, *, success: bool
) -> None:
    device_id, co = await _setup_entry_with_device(
        hass, mock_api, confirm_mutations=False
    )
    await co.async_track_access_code(
        slot=7, name="Old", code="0000", schedule_type="all_day"
    )
    commands = {
        "create": "11",
        "edit": "15",
        "delete": "19",
        "enable": "15",
        "disable": "15",
    }

    async def mutate(*args, **kwargs):
        co.handle_realtime_event(_event(command=commands[operation], success=success))
        return (
            {"data": [{"token": "request-token"}]}
            if operation == "delete"
            else SimpleNamespace(token=OPERATION_TOKEN)
        )

    async def read(method, url, **kwargs):
        if method == "delete":
            return await mutate()
        raw = "1B0207FD" if operation == "delete" else _frame(7, "New")
        co.handle_realtime_event(
            {
                "deviceid": MOCK_DEVICE_ID,
                "accesscodebyindex": raw,
                "lockmqresponse": f"scan-token,{raw},1B",
                "issyncsuccess": True,
            }
        )
        return {"data": [{"token": "scan-token"}]}

    mock_api._request = AsyncMock(side_effect=read)
    mock_api.device.enable_access_code = AsyncMock(side_effect=mutate)
    mock_api.device.disable_access_code = AsyncMock(side_effect=mutate)
    mock_api.device.create_access_code = AsyncMock(side_effect=mutate)
    mock_api.device.edit_access_code = AsyncMock(side_effect=mutate)
    data = {"device_id": device_id, "slot": 7}
    if operation != "delete":
        data.update(code="1234", name="New", schedule_type="all_day")
    response = await hass.services.async_call(
        DOMAIN, f"{operation}_access_code", data, blocking=True, return_response=True
    )
    assert response["status"] == ("confirmed" if success else "failed")
    if not success:
        assert co.get_tracked_code(7)["name"] == "Old"
        assert mock_api._request.await_count == (1 if operation == "delete" else 0)
    elif operation == "delete":
        assert co.get_tracked_code(7) is None
        assert co.discovered_access_code_count == 0
    else:
        assert co.get_tracked_code(7)["name"] == "New"
        assert co.get_tracked_code(7)["enabled"] is (operation != "disable")
        assert co.discovered_access_code_count == 1
        assert response["discovery_status"] == "completed"
    mock_api.device.get_access_code_status.assert_not_awaited()
    mock_api.device.get_access_codes.assert_not_called()


@pytest.mark.parametrize("command", ["11", "A0"])
async def test_auto_assignment_never_invents_an_ha_slot(
    hass: HomeAssistant, mock_api: MagicMock, command: str
) -> None:
    device_id, co = await _setup_entry_with_device(
        hass, mock_api, confirm_mutations=False
    )

    await co.async_track_access_code(
        slot=0, name="Old pending record", code="0000", schedule_type="all_day"
    )

    async def create(*args, **kwargs):
        co.handle_realtime_event(_event(command=command))
        return SimpleNamespace(token=OPERATION_TOKEN)

    async def read(method, url):
        index = int(url.rsplit("/", 1)[1], 16)
        raw = _frame(7, "New") if index == 7 else "1B0200FD"
        co.handle_realtime_event(
            {
                "deviceid": MOCK_DEVICE_ID,
                "accesscodebyindex": raw,
                "lockmqresponse": f"scan-token,{raw},1B",
                "issyncsuccess": True,
            }
        )
        return {"data": [{"token": "scan-token"}]}

    mock_api.device.create_access_code = AsyncMock(side_effect=create)
    mock_api._request = AsyncMock(side_effect=read)
    result = await hass.services.async_call(
        DOMAIN,
        "create_access_code",
        {
            "device_id": device_id,
            "code": "1234",
            "name": "New",
            "schedule_type": "all_day",
        },
        blocking=True,
        return_response=True,
    )
    assert result["status"] == "confirmed"
    assert result["slot"] == (7 if command == "11" else 0)
    assert co.get_tracked_code(0)["name"] == "Old pending record"
    assert (co.get_tracked_code(7) is not None) == (command == "11")
    if command == "11":
        assert co.get_tracked_code(7)["code"] == "1234"
    assert co.discovered_access_code_count == 1


async def test_confirmed_edit_with_discovery_failure_is_not_resubmitted(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, co = await _setup_entry_with_device(
        hass, mock_api, confirm_mutations=False
    )

    async def edit(*args, **kwargs):
        co.handle_realtime_event(_event())
        return SimpleNamespace(token=OPERATION_TOKEN)

    mock_api.device.edit_access_code = AsyncMock(side_effect=edit)
    co.async_discover_access_codes = AsyncMock(side_effect=ValueError("refresh failed"))
    result = await hass.services.async_call(
        DOMAIN,
        "edit_access_code",
        {
            "device_id": device_id,
            "slot": 7,
            "code": "1234",
            "name": "New",
            "schedule_type": "all_day",
        },
        blocking=True,
        return_response=True,
    )
    assert result["status"] == "confirmed"
    assert result["discovery_status"] == "failed"
    mock_api.device.edit_access_code.assert_awaited_once()
    assert co.get_tracked_code(7)["name"] == "New"


async def test_missing_token_does_not_update_metadata(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    device_id, co = await _setup_entry_with_device(
        hass, mock_api, confirm_mutations=False
    )
    await co.async_track_access_code(
        slot=7, name="Old", code="0000", schedule_type="all_day"
    )
    mock_api.device.edit_access_code = AsyncMock(return_value=SimpleNamespace(token=""))
    co.async_refresh_access_code_inventory = AsyncMock()
    result = await hass.services.async_call(
        DOMAIN,
        "edit_access_code",
        {
            "device_id": device_id,
            "slot": 7,
            "code": "1234",
            "name": "New",
            "schedule_type": "all_day",
        },
        blocking=True,
        return_response=True,
    )
    assert result["status"] == "missing_token"
    assert co.get_tracked_code(7)["name"] == "Old"
    co.async_refresh_access_code_inventory.assert_not_awaited()


@pytest.mark.parametrize(
    "fields",
    [
        {"schedule_type": "weekly", "days_of_week": ["monday", "friday"]},
        {
            "schedule_type": "date_range",
            "start_date": "2027-03-02",
            "end_date": "2027-04-04",
        },
    ],
)
async def test_toggle_restores_schedule(hass, mock_api, fields):
    device_id, co = await _setup_entry_with_device(hass, mock_api)
    target = {"device_id": device_id, "slot": 7}
    await hass.services.async_call(
        DOMAIN,
        "create_access_code",
        {
            **target,
            **fields,
            "name": "Guest",
            "code": "1234",
            "start_time": "09:30:00",
            "end_time": "12:45:00",
        },
        blocking=True,
    )
    original = mock_api.device.create_access_code.call_args.args[3]
    for action in ("disable_access_code", "enable_access_code"):
        await hass.services.async_call(DOMAIN, action, target, blocking=True)
        assert getattr(mock_api.device, action).call_args.args[3] == original
    assert co.get_tracked_code(7)["enabled"] is True

    # Change only the end time, then reuse the confirmed override by slot.
    await hass.services.async_call(
        DOMAIN, "disable_access_code", {**target, "end_time": "11:15:00"}, blocking=True
    )
    expected = replace(original, end_hour=11, end_minute=15)
    assert mock_api.device.disable_access_code.call_args.args[3] == expected
    await hass.services.async_call(DOMAIN, "enable_access_code", target, blocking=True)
    assert mock_api.device.enable_access_code.call_args.args[3] == expected


async def test_delayed_disable_cannot_overwrite_later_edit(hass, mock_api):
    device_id, co = await _setup_entry_with_device(
        hass, mock_api, confirm_mutations=False
    )
    await co.async_track_access_code(
        slot=7, code="1111", name="Old", schedule_type="all_day"
    )
    co.async_refresh_access_code_inventory = AsyncMock(return_value="completed")
    submitted = asyncio.Event()
    disable_id, edit_id = "disable", "edit"

    async def disable(*args, **kwargs):
        submitted.set()
        return SimpleNamespace(token=disable_id)

    async def edit(*args, **kwargs):
        co.handle_realtime_event(_event(request_id=edit_id))
        return SimpleNamespace(token=edit_id)

    mock_api.device.disable_access_code.side_effect = disable
    mock_api.device.edit_access_code.side_effect = edit
    target = {"device_id": device_id, "slot": 7}
    first = asyncio.create_task(
        hass.services.async_call(DOMAIN, "disable_access_code", target, blocking=True)
    )
    await submitted.wait()
    second = asyncio.create_task(
        hass.services.async_call(
            DOMAIN,
            "edit_access_code",
            {
                **target,
                "name": "New",
                "code": "2222",
                "schedule_type": "weekly",
                "days_of_week": ["friday"],
            },
            blocking=True,
        )
    )
    await asyncio.sleep(0)
    co.handle_realtime_event(_event(request_id=disable_id))
    await asyncio.gather(first, second)
    tracked = co.get_tracked_code(7)
    assert tracked["code"] == "2222"
    assert tracked["schedule"]["days_of_week"] == ["friday"]
    assert tracked["enabled"] is True


@pytest.mark.parametrize(
    "fields",
    [
        {"schedule_type": "weekly", "days_of_week": ["monday"]},
        {
            "schedule_type": "date_range",
            "start_date": "2027-03-02",
            "end_date": "2027-04-04",
        },
    ],
)
async def test_legacy_toggle_requires_explicit_hours(hass, mock_api, fields):
    from homeassistant.exceptions import HomeAssistantError

    device_id, co = await _setup_entry_with_device(hass, mock_api)
    await co.async_track_access_code(
        slot=7, name="Old", code="1111", schedule_type=fields["schedule_type"]
    )
    co._access_code_store_data[MOCK_DEVICE_ID]["7"].pop("schedule", None)
    target = {"device_id": device_id, "slot": 7}
    for partial in ({}, {"start_time": "09:00:00"}, {"end_time": "10:00:00"}):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                DOMAIN,
                "disable_access_code",
                {**target, **fields, **partial},
                blocking=True,
            )
    mock_api.device.disable_access_code.assert_not_awaited()
    await hass.services.async_call(
        DOMAIN,
        "disable_access_code",
        {**target, **fields, "start_time": "09:00:00", "end_time": "10:00:00"},
        blocking=True,
    )
    await hass.services.async_call(DOMAIN, "enable_access_code", target, blocking=True)
    schedule = mock_api.device.enable_access_code.call_args.args[3]
    assert (schedule.start_hour, schedule.end_hour) == (9, 10)
