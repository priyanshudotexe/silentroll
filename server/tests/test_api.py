import base64
import json

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from silentroll import protocol as P
from silentroll.app import create_app

START = 1767225600
DUR = 3000
ADMIN = {"x-admin-token": "adm"}


class Phone:
    """Behaves like the Android app: device-bound P-256 key, signed JSON bodies."""

    def __init__(self, client, student_id, code):
        self.c = client
        self.key = ec.generate_private_key(ec.SECP256R1())
        der = self.key.public_key().public_bytes(serialization.Encoding.DER,
                                                 serialization.PublicFormat.SubjectPublicKeyInfo)
        r = client.post("/api/devices/register", json={
            "student_id": student_id, "enroll_code": code,
            "public_key_der_b64": base64.b64encode(der).decode()})
        assert r.status_code == 200, r.text
        self.device_id = r.json()["device_id"]

    def post(self, path, body, sent_at, key=None):
        body = {"device_id": self.device_id, "sent_at": sent_at, **body}
        raw = json.dumps(body).encode()
        sig = (key or self.key).sign(raw, ec.ECDSA(hashes.SHA256()))
        return self.c.post(path, content=raw, headers={
            "x-device-id": self.device_id, "x-signature": base64.b64encode(sig).decode(),
            "content-type": "application/json"})


@pytest.fixture
def world(tmp_path):
    clock = [START - 600]
    app = create_app(str(tmp_path / "t.db"), "adm", clock=lambda: clock[0])
    c = TestClient(app)
    room = c.post("/admin/rooms", json={"id": "LH-101", "name": "Lecture Hall 101"}, headers=ADMIN).json()
    c.post("/admin/courses", json={"id": "CS201", "name": "Data Structures"}, headers=ADMIN)
    phones = {}
    for sid in ["s1", "s2", "s3", "s4", "out"]:
        code = c.post("/admin/students", json={"id": sid, "name": sid.upper()}, headers=ADMIN).json()["enroll_code"]
        phones[sid] = Phone(c, sid, code)
    c.post("/admin/enroll", json={"course_id": "CS201", "student_ids": list(phones)}, headers=ADMIN)
    sess = c.post("/admin/sessions", json={"course_id": "CS201", "room_id": "LH-101",
                                           "start": START, "duration": DUR}, headers=ADMIN).json()["id"]
    seed = P.session_seed(bytes.fromhex(room["key_hex"]), START)
    slots = P.slot_starts(seed, START, DUR, 6)
    return dict(c=c, clock=clock, room=room, phones=phones, sess=sess, seed=seed, slots=slots)


def beacon(seed, k, seen_at, rssi):
    major, minor = P.token_to_major_minor(P.slot_token(seed, k))
    return {"major": major, "minor": minor, "seen_at": seen_at, "rssi": [rssi, rssi - 2, rssi + 1]}


def test_full_class_flow(world):
    c, clock, phones, seed, slots = world["c"], world["clock"], world["phones"], world["seed"], world["slots"]
    room = world["room"]
    rh = {"x-room-token": room["api_token"]}

    sched = c.get("/api/rooms/LH-101/schedule", headers=rh).json()
    assert sched["sessions"] == [{"start": START, "duration": DUR, "n_slots": 6}]
    assert c.get("/api/rooms/LH-101/schedule", headers={"x-room-token": "nope"}).status_code == 401

    last = {}
    for k in range(3):
        clock[0] = slots[k] + 20
        for sid, p in phones.items():
            rssi = -88 if sid == "out" else -60 - k
            r = p.post("/api/observations", {"observations": [beacon(seed, k, clock[0] - 5, rssi)]}, clock[0])
            assert r.status_code == 200 and r.json()["accepted"] == 1, r.text
            last[sid] = r.json()

    # the weak-signal student gets asked for an ultrasound check; normal students do not
    assert [t["reason"] for t in last["out"]["tier2"]] == ["uncertain"]
    assert all(not last[s]["tier2"] or last[s]["tier2"][0]["reason"] == "audit" for s in ["s1", "s2", "s3", "s4"])

    out = phones["out"]
    assert c.get("/api/rooms/LH-101/tier2", headers=rh).json()["active"] is False
    r = out.post("/api/tier2/start", {"session_id": world["sess"]}, clock[0])
    assert r.json()["listen_seconds"] == 15
    assert c.get("/api/rooms/LH-101/tier2", headers=rh).json()["active"] is True

    # wrong code fails, right code (as the room unit would play it) passes
    assert out.post("/api/tier2/submit", {"session_id": world["sess"], "code": 1234,
                                          "heard_at": clock[0]}, clock[0]).json() == {"ok": False}
    code = P.tier2_code(seed, P.tier2_window(clock[0]))
    assert out.post("/api/tier2/submit", {"session_id": world["sess"], "code": code,
                                          "heard_at": clock[0]}, clock[0]).json() == {"ok": True}

    clock[0] = START + DUR + 10
    csv = c.get(f"/sessions/{world['sess']}/export.csv", headers=ADMIN).text
    rows = {l.split(",")[0]: l.split(",")[2] for l in csv.strip().splitlines()[1:]}
    # 3 of 6 slots heard -> not enough on Tier 1 alone; "out" verified by ultrasound
    assert rows["out"] == "present"
    assert rows["s1"] == "uncertain"


def test_rejects_bad_requests(world):
    c, clock, phones, seed, slots = world["c"], world["clock"], world["phones"], world["seed"], world["slots"]
    p = phones["s1"]
    clock[0] = slots[0] + 10
    # token from the wrong slot / time is ignored
    r = p.post("/api/observations", {"observations": [beacon(seed, 3, clock[0], -60)]}, clock[0])
    assert r.json()["accepted"] == 0
    # signed by a different key
    other = ec.generate_private_key(ec.SECP256R1())
    assert p.post("/api/observations", {"observations": []}, clock[0], key=other).status_code == 401
    # replayed old request
    assert p.post("/api/observations", {"observations": []}, clock[0] - 3600).status_code == 401
    # enrolment code is single use
    r = c.post("/api/devices/register", json={"student_id": "s1", "enroll_code": "ANYTHING",
                                              "public_key_der_b64": ""})
    assert r.status_code == 403
    # tier 2 outside class
    clock[0] = START + DUR + 3600
    assert p.post("/api/tier2/start", {"session_id": world["sess"]}, clock[0]).status_code == 409


def test_dashboard_pages(world):
    c, clock = world["c"], world["clock"]
    assert c.get("/", follow_redirects=False).status_code == 303
    r = c.post("/login", data={"token": "adm"}, follow_redirects=False)
    assert r.status_code == 303
    clock[0] = START + 100
    assert "Data Structures" in c.get("/").text
    page = c.get(f"/sessions/{world['sess']}").text
    assert "S1" in page and "Live" in page
    r = c.post(f"/sessions/{world['sess']}/override", data={"student_id": "s2", "status": "absent"},
               follow_redirects=True)
    assert "teacher override" in r.text
    r = c.post(f"/sessions/{world['sess']}/verify", data={"student_id": "s3"}, follow_redirects=True)
    assert "Asked (teacher)" in r.text


def test_late_batch_upload_is_not_flagged(world):
    """A phone that was offline uploads three slots at once: it must not be asked to verify."""
    clock, phones, seed, slots = world["clock"], world["phones"], world["seed"], world["slots"]
    clock[0] = slots[2] + 20
    for sid in ["s1", "s2", "s3", "s4"]:
        obs = [beacon(seed, k, slots[k] + 5, -60) for k in range(3)]
        r = phones[sid].post("/api/observations", {"observations": obs}, clock[0])
        assert r.json()["accepted"] == 3
        assert all(t["reason"] == "audit" for t in r.json()["tier2"]), (sid, r.json())
