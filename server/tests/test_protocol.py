import numpy as np
import pytest

from silentroll import protocol as P
from silentroll import ufsk

KEY = bytes(range(32))
START = 1767225600  # 2026-01-01 00:00:00 UTC
DUR = 3000
N = 6


def test_vectors_are_stable():
    # These exact values are also checked by the ESP32 host test. Do not change.
    seed = P.session_seed(KEY, START)
    assert seed.hex() == VECTORS["seed"]
    assert P.slot_starts(seed, START, DUR, N) == VECTORS["slots"]
    assert [P.slot_token(seed, k) for k in range(N)] == VECTORS["tokens"]
    assert P.tier2_code(seed, P.tier2_window(START + 125)) == VECTORS["chal"]


def test_slots_fall_inside_their_segments():
    seed = P.session_seed(KEY, START)
    seg = DUR // N
    for k, s in enumerate(P.slot_starts(seed, START, DUR, N)):
        assert START + k * seg <= s <= START + (k + 1) * seg - P.SLOT_LEN


def test_slot_too_short():
    with pytest.raises(ValueError):
        P.slot_starts(b"x" * 32, START, 300, 6)


def test_major_minor_roundtrip():
    t = 0xDEADBEEF
    assert P.major_minor_to_token(*P.token_to_major_minor(t)) == t


def test_crc8_known_value():
    assert ufsk.crc8(b"123456789") == 0xF4  # CRC-8/SMBUS check value


@pytest.mark.parametrize("fs", [48000, 44100])
def test_modem_roundtrip_with_noise_and_offset(fs):
    rng = np.random.default_rng(1)
    payload = bytes.fromhex("a1b2c3d4")
    sig = ufsk.encode(payload, fs=fs, amp=0.05)
    lead = rng.normal(0, 0.02, int(0.337 * fs))
    x = np.concatenate([lead, sig, sig]) + rng.normal(0, 0.02, len(lead) + 2 * len(sig))
    # add loud audible "speech-like" interference well below 18 kHz
    t = np.arange(len(x)) / fs
    x += 0.5 * np.sin(2 * np.pi * 440 * t) + 0.3 * np.sin(2 * np.pi * 3000 * t)
    assert ufsk.decode(x, fs) == [payload, payload]


def test_modem_ignores_pure_noise():
    rng = np.random.default_rng(2)
    assert ufsk.decode(rng.normal(0, 1, 48000 * 3), 48000) == []


def test_modem_encode_vector():
    # first preamble symbol is tone 15 (19.5 kHz); sanity-check length
    sig = ufsk.encode(b"\x00\x00\x00\x00", fs=48000)
    assert len(sig) == 14 * 2400 + 4800


VECTORS = {
    "seed": "560ea9b90c7fe1faf2d6efce673f74f7f7879071503702a214328904ea8b9e8b",
    "slots": [1767226010, 1767226475, 1767226725, 1767227307, 1767227651, 1767228524],
    "tokens": [2899434724, 2931277129, 847902669, 2782332450, 4008666382, 2234826051],
    "chal": 1322067775,
}
