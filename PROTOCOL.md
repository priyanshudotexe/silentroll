# SilentRoll protocol

Three implementations must agree byte for byte:

| Part | File | Checked by |
|---|---|---|
| Server (reference) | `server/silentroll/protocol.py`, `ufsk.py` | `server/tests/test_protocol.py` |
| Room unit (ESP32) | `firmware/room_unit/src/protocol.cpp` | `firmware/room_unit/test/host_test.cpp` |
| Phone (Android) | `android/.../Ufsk.kt` (decoder only) | `android/app/src/test/.../UfskTest.kt` (incl. a fixture made by the Python encoder) |

The phone never knows any secret: it only reports what it heard. Only the server and the room unit hold `room_key`.

## Secrets and seeds

```
room_key      32 random bytes per room (server: POST /admin/rooms; flashed into the room unit)
session_seed  = HMAC-SHA256(room_key, "SEED" || u64_be(session_start))
```

`session_start` is a Unix timestamp (UTC seconds). Both sides learn sessions from the timetable (`GET /api/rooms/{id}/schedule`).

## Tier 1: Bluetooth slots

```
seg           = duration // n_slots                  (must be >= SLOT_LEN = 60)
slot_start[k] = session_start + k*seg + (u32_be(HMAC(seed, "SLOT" || u8(k))[0:4]) mod (seg - 60 + 1))
token[k]      = u32_be(HMAC(seed, "TOK" || u8(k))[0:4])
```

During `[slot_start[k], slot_start[k] + 60)` the room unit advertises an iBeacon:

* company id `0x004C`, type `0x02 0x15`
* proximity UUID `5f1c0a8e-3b7d-4c2a-9e61-7a4d2b8c9e10` (same for every room)
* major = `token >> 16`, minor = `token & 0xFFFF`, measured power = config

Between slots it does not advertise, so each slot is a fresh "beacon appeared" event on phones.

The phone uploads `{major, minor, seen_at, rssi[]}`. The server accepts it for slot `k` when the token matches and `seen_at` is within `[slot_start - 30, slot_start + 60 + 30]`.

## Tier 2: ultrasonic challenge

```
window   = floor(unix_time / 10)
code     = u32_be(HMAC(seed, "CHAL" || u32_be(window))[0:4])
```

The room unit plays the current `code` in a loop while `GET /api/rooms/{id}/tier2` says `active`, which lasts 30 s after a phone calls `/api/tier2/start`. The server accepts a submitted code for windows `w-1, w, w+1` around `heard_at`.

### UFSK modem

| | |
|---|---|
| Tones | 16 tones, `f_i = 18000 + 100*i` Hz (18.0–19.5 kHz) |
| Symbol | 50 ms, 4 ms raised-cosine ramp at each end |
| Frame | preamble `[15, 0, 15, 0]`, then 5 bytes (4 code bytes big-endian + CRC-8) as 10 nibbles, high nibble first |
| CRC | CRC-8/SMBUS (poly 0x07, init 0x00) |
| Gap | 100 ms silence after each frame (0.8 s per frame) |
| Decoder | Goertzel power per tone over 50 ms windows, 10 ms hop; preamble tones must hold ≥ 40 % of the 16-tone power |

## Device binding and request signing

* At registration the phone creates a non-exportable P-256 key in Android Keystore and sends its SubjectPublicKeyInfo (DER, base64) with the one-time enrolment code. The code is then cleared: one student, one phone.
* Every later request is a JSON body with `device_id` and `sent_at`, plus headers `X-Device-Id` and `X-Signature` = base64 DER ECDSA-SHA256 over the exact body bytes.
* The server rejects requests with `|now - sent_at| > 300 s`.

## Test vectors

`room_key = 00 01 02 … 1f`, `session_start = 1767225600`, `duration = 3000`, `n_slots = 6`:

```
seed    560ea9b90c7fe1faf2d6efce673f74f7f7879071503702a214328904ea8b9e8b
slots   1767226010 1767226475 1767226725 1767227307 1767227651 1767228524
tokens  2899434724 2931277129 847902669 2782332450 4008666382 2234826051
code at session_start + 125 (window 176722572): 1322067775 (0x4ecd273f)
```
