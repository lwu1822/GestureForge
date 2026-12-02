"""Stateless validation for Interface 3 v1 (wireless protocol PDF, pages 1-6).

Decoded messages retain their type and defined fields; unknown v1 fields are
ignored. Session ownership, sequence ordering, counter baselines, command
correlation, and timeouts belong to the bridge, not this decoder.
"""

import json
import math


MAX_DATAGRAM = 512
PROTOCOL_VERSION = 1
UINT32_MAX = (1 << 32) - 1
MOTIONS = ("LEFT", "NEUTRAL", "RIGHT")
SQUEEZES = ("NONE", "LIGHT", "STRONG")
PHASES = ("NEUTRAL", "LEFT", "RIGHT", "LIGHT", "STRONG")
COMMANDS = ("START_CALIBRATION", "CAPTURE", "FINISH_CALIBRATION")
STATE_FIELDS = (
    "type", "version", "session_id", "seq", "timestamp_ms", "tilt", "pressure",
    "motion", "squeeze", "light_count", "strong_count", "calibrated",
)
RESPONSE_FIELDS = ("type", "version", "session_id", "command_id", "status")


def _uint32(value, minimum=0):
    return type(value) is int and minimum <= value <= UINT32_MAX


def _header_valid(packet):
    if not isinstance(packet, dict) or not all(
        isinstance(key, str) and key.isascii() for key in packet
    ):
        return False
    session = packet.get("session_id")
    return (
        type(packet.get("version")) is int
        and packet["version"] == PROTOCOL_VERSION
        and isinstance(session, str)
        and 1 <= len(session) <= 32
        and session.isascii()
    )


def _in_range(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("Non-finite JSON number")
    return value


def _reject_constant(_text):
    raise ValueError("Non-standard JSON numeric constant")


def _state_valid(packet):
    if not all(_uint32(packet.get(field)) for field in (
        "seq", "timestamp_ms", "light_count", "strong_count",
    )):
        return False
    if not _in_range(packet.get("tilt"), -1, 1) or not _in_range(packet.get("pressure"), 0, 1):
        return False
    if packet.get("motion") not in MOTIONS or packet.get("squeeze") not in SQUEEZES:
        return False
    if type(packet.get("calibrated")) is not bool:
        return False
    return packet["calibrated"] or (
        packet["motion"] == "NEUTRAL" and packet["squeeze"] == "NONE"
    )


def decode_packet(data: bytes) -> dict | None:
    """Decode controller state, ACK, or terminal status; return None if invalid.

    Commands are outgoing messages and are checked by validate_command instead.
    The byte limit and finite-number checks also apply to ignored extra fields.
    """
    if not isinstance(data, bytes) or len(data) > MAX_DATAGRAM:
        return None
    try:
        packet = json.loads(
            data.decode("utf-8"), parse_float=_finite_float, parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError):
        return None
    if not _header_valid(packet):
        return None

    kind = packet.get("type")
    if kind == "state":
        if not _state_valid(packet):
            return None
        return {field: packet[field] for field in STATE_FIELDS}

    if kind not in ("ack", "calibration_status") or not _uint32(packet.get("command_id"), 1):
        return None
    status = packet.get("status")
    if not isinstance(status, str) or not status:
        return None
    if kind == "ack":
        # The PDF names OK and BUSY but does not define a closed rejection enum.
        # Only the transaction layer can interpret receipt versus rejection.
        return {field: packet[field] for field in RESPONSE_FIELDS}

    if status not in ("COMPLETE", "ERROR"):
        return None
    if "phase" in packet and packet["phase"] not in PHASES:
        return None
    if "reason" in packet and not isinstance(packet["reason"], str):
        return None
    fields = RESPONSE_FIELDS + tuple(field for field in ("phase", "reason") if field in packet)
    return {field: packet[field] for field in fields}


def validate_command(packet: dict) -> bool:
    """Check an outgoing command's structure, without allocating IDs or sending.

    CAPTURE requires a phase. The PDF does not forbid phase on other commands.
    Use encode_command to also enforce JSON encoding and the datagram byte limit.
    """
    return (
        _header_valid(packet)
        and packet.get("type") == "command"
        and _uint32(packet.get("command_id"), 1)
        and packet.get("command") in COMMANDS
        and ("phase" not in packet or packet["phase"] in PHASES)
        and (packet["command"] != "CAPTURE" or "phase" in packet)
    )


def encode_command(packet: dict) -> bytes | None:
    """Serialize a valid outgoing command as UTF-8 JSON of at most 512 bytes."""
    if not validate_command(packet):
        return None
    try:
        data = json.dumps(
            packet, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        return None
    return data if len(data) <= MAX_DATAGRAM else None
