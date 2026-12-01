"""Conservative decoding of observed remote access-code slot replies."""

from typing import Any


def decode_access_code_slot(raw: str, index: int) -> dict[str, Any]:
    """Decode supported slot metadata without interpreting or returning PIN bytes."""
    try:
        frame = bytes.fromhex(raw)
    except ValueError:
        return {"status": "malformed_reply", "returned_index": None}
    if len(frame) < 3 or frame[0] != 0x1B or frame[1] != len(frame) - 2:
        return {"status": "malformed_reply", "returned_index": None}
    # This reply does not identify the requested slot; FD's meaning is unverified.
    if frame == bytes.fromhex("1B0200FD"):
        return {"status": "unavailable", "returned_index": None}
    result: dict[str, Any] = {"returned_index": frame[2]}
    if frame[2] != index:
        return {**result, "status": "index_mismatch"}
    # shortcut: support only the observed name tag/layout until more are verified.
    result["status"] = "unrecognized_reply"
    if len(frame) >= 12 and frame[10] == 0x02 and frame[11] == len(frame) - 12:
        try:
            name = frame[12:].decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            result.update(status="occupied", name=name)
    return result
