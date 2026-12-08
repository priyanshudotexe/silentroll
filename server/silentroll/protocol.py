"""SilentRoll shared protocol (reference implementation).

The ESP32 room unit (firmware/room_unit/src/protocol.cpp) must produce exactly
the same values. Test vectors live in PROTOCOL.md and tests/test_protocol.py.
"""
from __future__ import annotations

import hashlib
import hmac
import struct

# Fixed iBeacon proximity UUID for every SilentRoll room unit.
BEACON_UUID = "5f1c0a8e-3b7d-4c2a-9e61-7a4d2b8c9e10"

SLOT_LEN = 60          # seconds a slot token is broadcast
SLOT_GRACE = 30        # seconds of clock tolerance either side of a slot
TIER2_WINDOW = 10      # seconds per ultrasonic challenge code


def _h(key: bytes, msg: bytes) -> bytes:
    return hmac.new(key, msg, hashlib.sha256).digest()


def _u32(b: bytes) -> int:
    return struct.unpack(">I", b[:4])[0]


def session_seed(room_key: bytes, session_start: int) -> bytes:
    """Secret per-session seed. Only the server and the room unit know room_key."""
    return _h(room_key, b"SEED" + struct.pack(">Q", session_start))


def slot_starts(seed: bytes, session_start: int, duration: int, n_slots: int,
                slot_len: int = SLOT_LEN) -> list[int]:
    """One random slot inside each of n_slots equal segments of the session."""
    seg = duration // n_slots
    if seg < slot_len:
        raise ValueError("session too short for that many slots")
    span = seg - slot_len
    out = []
    for k in range(n_slots):
        r = _u32(_h(seed, b"SLOT" + bytes([k])))
        out.append(session_start + k * seg + r % (span + 1))
    return out


def slot_token(seed: bytes, k: int) -> int:
    """32-bit token broadcast during slot k (iBeacon major = hi 16, minor = lo 16)."""
    return _u32(_h(seed, b"TOK" + bytes([k])))


def token_to_major_minor(token: int) -> tuple[int, int]:
    return token >> 16, token & 0xFFFF


def major_minor_to_token(major: int, minor: int) -> int:
    return ((major & 0xFFFF) << 16) | (minor & 0xFFFF)


def tier2_window(t: int) -> int:
    return t // TIER2_WINDOW


def tier2_code(seed: bytes, window: int) -> int:
    """32-bit ultrasonic challenge, rotating every TIER2_WINDOW seconds."""
    return _u32(_h(seed, b"CHAL" + struct.pack(">I", window)))


def audit_pick(seed: bytes, student_id: str, n_slots: int, rate_per_256: int = 13):
    """Deterministic ~5% random audit. Returns the slot index after which to audit, or None."""
    d = _h(seed, b"AUDIT" + student_id.encode())
    if d[0] >= rate_per_256:
        return None
    return d[1] % n_slots
