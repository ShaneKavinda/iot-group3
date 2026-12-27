"""Shared defense modes: B0 baseline, D1 payload padding, D2 fixed-rate slots.

This module encodes the MQTT application payload and says which modes use
fixed slots; sensor_loop.py keeps the slot schedule. Equal application sizes do
not imply equal wire sizes under TCP/TLS.
"""

try:
    import ujson as json
except ImportError:
    import json

MODES = ("B0", "D1", "D2", "D3")
PADDING_MODES = ("D1", "D3")
FIXED_RATE_MODES = ("D2", "D3")
IMPLEMENTED_MODES = ("B0", "D1", "D2")
PAD_FIELD = "pad"
PAD_CHAR = b"x"
# Selected for M15 from measured B0 alarm payloads (241-247 B) plus pad-field
# overhead and float/id headroom. Recheck if the schema grows.
DEFAULT_PADDING_TARGET_BYTES = 320


def normalize_mode(mode):
    """Return a canonical defense mode or raise ValueError."""
    if not isinstance(mode, str) or not mode:
        raise ValueError("DEFENSE_MODE must be a non-empty string")
    normalized = mode.strip().upper()
    if normalized not in MODES:
        raise ValueError("DEFENSE_MODE must be one of {}".format(", ".join(MODES)))
    return normalized


def validate_padding_target(target_bytes):
    """Require a positive integer MQTT application-payload target in bytes."""
    if type(target_bytes) is not int or target_bytes <= 0:
        raise ValueError("PADDING_TARGET_BYTES must be a positive integer")
    return target_bytes


def validate_mode(mode):
    """Reject modes whose publication contract is not implemented yet."""
    mode = normalize_mode(mode)
    if mode not in IMPLEMENTED_MODES:
        raise ValueError("defense mode {} is not implemented yet".format(mode))
    return mode


def mode_uses_padding(mode):
    """True when the mode must emit fixed-length application payloads."""
    return normalize_mode(mode) in PADDING_MODES


def mode_uses_fixed_rate(mode):
    """True when the mode must send exactly one message per publish slot."""
    return normalize_mode(mode) in FIXED_RATE_MODES


def _padding_prefix(message, dumps=None):
    """Serialize once, counting UTF-8 bytes before adding ASCII filler."""
    if dumps is None:
        dumps = json.dumps
    if not isinstance(message, dict):
        raise ValueError("message must be a JSON object")
    if PAD_FIELD in message:
        raise ValueError("logical message must not already contain {!r}".format(
            PAD_FIELD))
    body = dumps(message)
    if (not isinstance(body, str) or not body.startswith("{")
            or not body.endswith("}")):
        raise ValueError("json dumps must return an object ending with '}'")
    separator = "," if message else ""
    return (body[:-1] + separator + '"{}":"'.format(PAD_FIELD)).encode("utf-8")


def minimum_padded_bytes(message, dumps=None):
    """Return the UTF-8 size of message with an empty pad field, in bytes."""
    return len(_padding_prefix(message, dumps)) + len(b'"}')


def pad_message(message, target_bytes, dumps=None):
    """Return UTF-8 MQTT payload bytes of exactly target_bytes.

    Serializes the logical message first, then appends a controlled ASCII pad
    field. Overflow (empty-pad size already above the target) raises ValueError
    so callers increase the shared target rather than silently truncating.
    """
    target_bytes = validate_padding_target(target_bytes)
    prefix = _padding_prefix(message, dumps)
    suffix = b'"}'
    overhead = len(prefix) + len(suffix)
    if overhead > target_bytes:
        raise ValueError(
            "padding overflow: empty-pad payload needs {} bytes but target is {}".format(
                overhead, target_bytes))
    fill = target_bytes - overhead
    payload = prefix + (PAD_CHAR * fill) + suffix
    if len(payload) != target_bytes:
        raise ValueError("internal padding size mismatch")
    return payload


def encode_payload(message, mode="B0", padding_target_bytes=None, dumps=None):
    """Encode one logical message under the selected defense mode."""
    if dumps is None:
        dumps = json.dumps
    mode = validate_mode(mode)
    if not mode_uses_padding(mode):
        encoded = dumps(message)
        if not isinstance(encoded, str):
            raise ValueError("json dumps must return a string")
        return encoded.encode("utf-8")
    if padding_target_bytes is None:
        padding_target_bytes = DEFAULT_PADDING_TARGET_BYTES
    return pad_message(message, padding_target_bytes, dumps=dumps)
