# SilentRoll

Attendance without roll call. Students' phones notice a classroom's Bluetooth beacon at secret random moments during class, in the background, with the app closed. Only when that evidence is unclear does a student get one notification, "Confirm attendance", which runs a 15-second check with an inaudible ultrasonic tone that walls block.

```
 Room unit (ESP32, fixed in the classroom)
   ├─ Tier 1: BLE iBeacon with a rotating secret token, on only during 6 random 60-s slots
   └─ Tier 2: 18–19.5 kHz ultrasonic code, only while a phone is verifying
          │                                   │
          ▼                                   ▼
 Student phone (Android): wakes on the beacon, uploads signed {token, RSSI};
   on request: one tap → listens 15 s → sends the decoded code (never audio)
          │
          ▼
 Server (FastAPI + SQLite): verifies tokens & signatures, scores present / needs check / absent,
   decides who gets the one-tap check, teacher dashboard + CSV export
```

How the pieces fit is in [PROTOCOL.md](PROTOCOL.md).

## Repository layout

| Path | What |
|---|---|
| `server/` | Python server: device API, room-unit API, admin API, teacher dashboard, tests |
| `firmware/room_unit/` | ESP32 room unit (PlatformIO, Arduino framework) + a host test for its crypto |
| `android/` | Student app (Kotlin): background BLE scanning, device key, tap-to-verify listener |
| `tools/simulate_class.py` | Runs a fake 30-student class against a server: no hardware needed |
| `tools/make_fixture.py` | Regenerates the Python→Kotlin ultrasound test fixture |
| `tools/setup_android_sdk.sh` | Installs the Android SDK and Gradle into `$HOME` (no sudo) |

## 1. Server

```bash
cd server
python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements.txt
../.venv/bin/python -m pytest                      # 17 tests
export SILENTROLL_ADMIN_TOKEN=$(openssl rand -hex 16)   # keep this; it is the teacher/admin login
../.venv/bin/uvicorn silentroll.app:app --host 0.0.0.0 --port 8000
```

Open `http://<server>:8000`, sign in with the admin token.

**Try it with no hardware:** in another terminal,

```bash
.venv/bin/python tools/simulate_class.py --admin-token $SILENTROLL_ADMIN_TOKEN
```

Then open the session link it prints.

### Setting up a real class (admin API)

```bash
H="x-admin-token: $SILENTROLL_ADMIN_TOKEN"; S=http://localhost:8000
curl -sH "$H" -H 'content-type: application/json' $S/admin/rooms    -d '{"id":"LH-101","name":"Lecture Hall 101"}'
#   -> {"key_hex": "...", "api_token": "..."}   put both into the room unit's room_config.h
curl -sH "$H" -H 'content-type: application/json' $S/admin/courses  -d '{"id":"CS201","name":"Data Structures"}'
curl -sH "$H" -H 'content-type: application/json' $S/admin/students -d '{"id":"21CS001","name":"Aarav Shah"}'
#   -> {"enroll_code": "K7PQ2M9X"}   give this to the student, once
curl -sH "$H" -H 'content-type: application/json' $S/admin/enroll   -d '{"course_id":"CS201","student_ids":["21CS001"]}'
curl -sH "$H" -H 'content-type: application/json' $S/admin/sessions -d '{"course_id":"CS201","room_id":"LH-101","start":1767225600,"duration":3000,"n_slots":6}'
```

New phone or lost phone: `POST /admin/students/{id}/reset-device` issues a fresh enrolment code.

## 2. Room unit (ESP32)

**Parts (≈ ₹800–1,200):** any ESP32 dev board · MAX98357A I2S amplifier · a small piezo or dome tweeter rated up to 20 kHz (ordinary full-range speakers are weak above 18 kHz) · 5 V USB supply.

| MAX98357A | ESP32 |
|---|---|
| BCLK | GPIO 26 |
| LRC | GPIO 25 |
| DIN | GPIO 22 |
| VIN / GND | 5 V / GND |

```bash
pip install platformio
cd firmware/room_unit
cp src/room_config.example.h src/room_config.h     # fill in Wi-Fi, server URL, room id/token/key
pio run -t upload && pio device monitor
g++ -std=c++17 -Isrc test/host_test.cpp src/protocol.cpp -o /tmp/t && /tmp/t   # crypto vs. Python vectors
```

The serial log prints the day's slot times when it fetches the schedule. The LED is on while the beacon or the tone is active.

**Tuning:** set `BLE_TX_POWER` as low as still reaches the back row, so less leaks into corridors. Start `US_AMPLITUDE` low (0.25). Some young people can faintly hear 18 kHz; the tone only plays during checks and fades in and out.

## 3. Android app

Open `android/` in Android Studio, or from a shell with the SDK installed:

```bash
cd android
gradle testDebugUnitTest assembleDebug      # APK: app/build/outputs/apk/debug/app-debug.apk
```

Student flow: install → enter student ID, one-time code and server address → grant permissions (location "Allow all the time" is the one that matters; Android needs location permission to see beacons) → close the app. Nothing else, unless a "Confirm attendance" notification arrives.

**Test Tier 1 without an ESP32:** install a beacon-simulator app on a second phone and advertise an iBeacon with the UUID and the major/minor of the current slot, from:

```bash
python tools/simulate_class.py tokens --room-key <key_hex> --start <session start> --duration 3000
```

## How attendance is decided

* **Present:** heard all slots so far, with one missed slot forgiven (phones occasionally miss a wake-up), and the signal is not far weaker than the rest of the class.
* **Needs check:** anything in between: late, left early, or a weak signal (10 dB below the class median for that slot, which suggests a wall in between). The phone is asked for the ultrasound check; the teacher can also ask, or override.
* **Absent:** heard at most 20 % of slots.
* About 5 % of present students get a random audit check each class, so nobody can rely on staying just above the line.

The thresholds are constants at the top of `server/silentroll/scoring.py`. Calibrate them with real data from a real room (inside vs. corridor RSSI) before relying on them.

## Known limits and production TODOs

* **Device ≠ person.** A friend can carry your phone. The design makes that inconvenient (one phone per account, random audits); it cannot rule it out. Add an occasional face check during audits if you need to.
* **Play Integrity / App Attest:** `verify_integrity()` in `server/silentroll/app.py` is a stub that accepts every device. Wire up Google's API before a real rollout, or a modified app could fake reports.
* **iPhone app:** not built yet. iOS needs CoreLocation beacon-region monitoring (the room unit already advertises standard iBeacons) and AVAudioSession for Tier 2.
* **HTTPS:** run the server behind TLS. The room unit supports `https://` with `SERVER_CA_CERT`.
* **Room unit offline:** it caches the day's schedule in RAM. A reboot without Wi-Fi means no beacon until it reconnects; persisting the schedule to flash is a small follow-up.
* **Tier 2 delivery:** requests reach the phone at its next beacon wake-up (no push service needed), so a check can arrive up to one slot gap later. Firebase push would make it instant.
* **Privacy:** no location or audio leaves the phone. Only beacon tokens, signal strength and decoded codes are uploaded. Still, publish a clear notice and get consent (e.g. under India's DPDP Act).
