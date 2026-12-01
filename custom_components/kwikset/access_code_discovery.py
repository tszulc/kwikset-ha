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
    # shortcut: support the observed length values 4/5 until more are verified.
    if len(frame) < 12 or frame[5] not in (4, 5):
        return {**result, "status": "unrecognized_reply"}
    name_offset = 8 + (frame[5] + 1) // 2
    result["status"] = "unrecognized_reply"
    if (
        len(frame) >= name_offset + 2
        and frame[name_offset] == 0x02
        and frame[name_offset + 1] == len(frame) - name_offset - 2
    ):
        try:
            name = frame[name_offset + 2 :].decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            result.update(status="occupied", name=name)
    return result
