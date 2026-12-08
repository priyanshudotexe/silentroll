"""UFSK: the near-ultrasonic modem used for Tier 2.

Reference encoder/decoder. The Android decoder (UfskDecoder.kt) and the ESP32
encoder (ultrasound.cpp) implement the same spec:

  * 16 data tones, f_i = 18000 + 100*i Hz  (18.0 .. 19.5 kHz), one nibble per symbol
  * symbol length 50 ms, 4 ms raised-cosine ramp at each end
  * frame = preamble [15, 0, 15, 0] + 10 nibbles (4 payload bytes + CRC-8, high nibble first)
  * 100 ms of silence after each frame
"""
from __future__ import annotations

import numpy as np

BASE_HZ = 18000.0
STEP_HZ = 100.0
N_TONES = 16
SYMBOL_S = 0.050
RAMP_S = 0.004
GAP_S = 0.100
PREAMBLE = [15, 0, 15, 0]
PAYLOAD_LEN = 4
HOPS_PER_SYMBOL = 5
MIN_DOMINANCE = 0.4

FREQS = BASE_HZ + STEP_HZ * np.arange(N_TONES)


def crc8(data: bytes) -> int:
    """CRC-8/SMBUS: poly 0x07, init 0x00, no reflection."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def frame_symbols(payload: bytes) -> list[int]:
    if len(payload) != PAYLOAD_LEN:
        raise ValueError("payload must be 4 bytes")
    data = payload + bytes([crc8(payload)])
    nibbles = []
    for b in data:
        nibbles += [b >> 4, b & 0x0F]
    return PREAMBLE + nibbles


def encode(payload: bytes, fs: int = 48000, amp: float = 0.5) -> np.ndarray:
    n = int(round(SYMBOL_S * fs))
    r = int(round(RAMP_S * fs))
    t = np.arange(n) / fs
    env = np.ones(n)
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)
    env[:r] = ramp
    env[-r:] = ramp[::-1]
    parts = [amp * env * np.sin(2 * np.pi * FREQS[s] * t) for s in frame_symbols(payload)]
    parts.append(np.zeros(int(round(GAP_S * fs))))
    return np.concatenate(parts)


def tone_powers(x: np.ndarray, fs: int) -> np.ndarray:
    """Normalised tone power per hop: shape (hops, 16), each row sums to ~1."""
    n = int(round(SYMBOL_S * fs))
    hop = n // HOPS_PER_SYMBOL
    if len(x) < n:
        return np.zeros((0, N_TONES))
    n_frames = (len(x) - n) // hop + 1
    idx = np.arange(n)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = x[idx]
    basis = np.exp(-2j * np.pi * np.outer(np.arange(n), FREQS) / fs)
    e = np.abs(frames @ basis) ** 2
    return e / (e.sum(axis=1, keepdims=True) + 1e-12)


def decode(x: np.ndarray, fs: int) -> list[bytes]:
    """Return every valid payload found in the recording, in order."""
    p = tone_powers(np.asarray(x, dtype=float), fs)
    best = p.argmax(axis=1)
    n_sym = len(PREAMBLE) + 2 * (PAYLOAD_LEN + 1)
    span = HOPS_PER_SYMBOL * (n_sym - 1)
    found = []
    t0 = 0
    while t0 + span < len(p):
        pre = t0 + HOPS_PER_SYMBOL * np.arange(len(PREAMBLE))
        if list(best[pre]) == PREAMBLE and p[pre, PREAMBLE].min() >= MIN_DOMINANCE:
            idx = t0 + HOPS_PER_SYMBOL * np.arange(len(PREAMBLE), n_sym)
            nib = best[idx]
            data = bytes(int(nib[i] << 4 | nib[i + 1]) for i in range(0, len(nib), 2))
            if crc8(data[:PAYLOAD_LEN]) == data[PAYLOAD_LEN]:
                found.append(data[:PAYLOAD_LEN])
                t0 += span
                continue
        t0 += 1
    return found
