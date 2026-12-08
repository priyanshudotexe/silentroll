"""Writes the cross-language UFSK test fixture used by the Android unit test.

The audio comes from the Python reference encoder, with noise and a loud 1 kHz tone,
so the Kotlin decoder is checked against the reference rather than against itself.
    python tools/make_fixture.py
"""
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "server"))
from silentroll import protocol as P, ufsk  # noqa: E402

FS = 44100
seed = P.session_seed(bytes(range(32)), 1767225600)
code = P.tier2_code(seed, P.tier2_window(1767225600 + 125))   # the PROTOCOL.md vector
rng = np.random.default_rng(7)
sig = ufsk.encode(code.to_bytes(4, "big"), fs=FS, amp=0.08)
x = np.concatenate([np.zeros(int(0.21 * FS)), sig, np.zeros(int(0.1 * FS))])
x += rng.normal(0, 0.01, len(x)) + 0.3 * np.sin(2 * np.pi * 1000 * np.arange(len(x)) / FS)
assert ufsk.decode(x, FS) == [code.to_bytes(4, "big")]
out = pathlib.Path(__file__).resolve().parents[1] / f"android/app/src/test/resources/ufsk_{code:08x}_{FS}.pcm"
out.write_bytes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
print(f"wrote {out} ({code:#010x}, {len(x)} samples)")
