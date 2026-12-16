"""History fetched after startup must reflect actual lock events."""

from unittest.mock import MagicMock

import pytest

from custom_components.kwikset.event import KwiksetLockEvent


@pytest.mark.parametrize(
    ("action", "offset", "expected"),
    [("Unlocked", 1, "unlocked"), ("Locked", -1, None), ("Unexpected", 1, None)],
)
def test_first_history_update(mock_coordinator, action, offset, expected):
    mock_coordinator.history_events = []
    entity = KwiksetLockEvent(mock_coordinator)
    entity.async_write_ha_state = MagicMock()
    entity._trigger_event = MagicMock()
    mock_coordinator.history_events = [
        {"event": action, "timestamp": entity._started_at + offset, "id": 1}
    ]
    entity._handle_coordinator_update()
    entity._handle_coordinator_update()
    if expected:
        entity._trigger_event.assert_called_once()
        assert entity._trigger_event.call_args.args[0] == expected
    else:
        entity._trigger_event.assert_not_called()
