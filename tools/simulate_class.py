"""Simulate a class against a running SilentRoll server (no hardware needed).

Creates a room, a course, 30 students with signed fake phones, and a 60-minute class that
started 35 minutes ago, then replays what the phones would have reported for the slots so
far: most students inside, a few in the corridor, a few late, a couple absent. One
corridor student then passes the ultrasound check. Open the dashboard to see the result.

    python tools/simulate_class.py --server http://127.0.0.1:8000 --admin-token <token>

Other helpers:
    python tools/simulate_class.py tokens --room-key <hex> --start <unix> --duration 3000
        prints each slot's time and iBeacon major/minor (to test a phone with a beacon app)
"""
from __future__ import annotations

import argparse
import base64
import json
import pathlib
import random
import sys
import time
import urllib.error
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "server"))
from silentroll import protocol as P  # noqa: E402

NAMES = ["Aarav Shah", "Diya Patel", "Ishaan Rao", "Ananya Iyer", "Kabir Singh", "Meera Nair",
         "Rohan Gupta", "Saanvi Reddy", "Vihaan Joshi", "Aisha Khan", "Arjun Menon", "Kavya Das",
         "Reyansh Kumar", "Myra Bose", "Aditya Verma", "Tara Pillai", "Krish Malhotra", "Zara Ali",
         "Neel Kapoor", "Riya Sen", "Dev Chauhan", "Isha Bhat", "Yash Agarwal", "Nisha Rana",
         "Om Trivedi", "Pooja Hegde", "Sahil Mehta", "Anika Roy", "Vivaan Saxena", "Leela Kulkarni"]


def call(server, method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(server + path, data=data, method=method,
                                 headers={"content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path} -> {e.code}: {e.read().decode()}")


class Phone:
    def __init__(self, server, sid, code):
        self.server = server
        self.key = ec.generate_private_key(ec.SECP256R1())
        der = self.key.public_key().public_bytes(serialization.Encoding.DER,
                                                 serialization.PublicFormat.SubjectPublicKeyInfo)
        self.device_id = call(server, "POST", "/api/devices/register", {
            "student_id": sid, "enroll_code": code,
            "public_key_der_b64": base64.b64encode(der).decode()})["device_id"]

    def post(self, path, body):
        body = {"device_id": self.device_id, "sent_at": int(time.time()), **body}
        raw = json.dumps(body).encode()
        sig = base64.b64encode(self.key.sign(raw, ec.ECDSA(hashes.SHA256()))).decode()
        req = urllib.request.Request(self.server + path, data=raw, method="POST", headers={
            "content-type": "application/json", "x-device-id": self.device_id, "x-signature": sig})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())


def simulate(args):
    s, adm = args.server.rstrip("/"), {"x-admin-token": args.admin_token}
    rnd = random.Random(args.seed)
    tag = str(int(time.time()))[-5:]
    room_id, course_id = f"LH-{tag}", f"CS201-{tag}"
    room = call(s, "POST", "/admin/rooms", {"id": room_id, "name": f"Lecture Hall {tag}"}, adm)
    call(s, "POST", "/admin/courses", {"id": course_id, "name": "Data Structures (demo)"}, adm)
    students = []
    for i, name in enumerate(NAMES):
        sid = f"21CS{tag}{i:02d}"
        code = call(s, "POST", "/admin/students", {"id": sid, "name": name}, adm)["enroll_code"]
        students.append((sid, name, Phone(s, sid, code)))
    call(s, "POST", "/admin/enroll", {"course_id": course_id, "student_ids": [x[0] for x in students]}, adm)
    start = int(time.time()) - 35 * 60
    sess = call(s, "POST", "/admin/sessions", {"course_id": course_id, "room_id": room_id,
                                               "start": start, "duration": 3600, "n_slots": 6}, adm)["id"]
    seed = P.session_seed(bytes.fromhex(room["key_hex"]), start)
    slots = P.slot_starts(seed, start, 3600, 6)
    now = int(time.time())
    done = [k for k, t in enumerate(slots) if t + P.SLOT_LEN <= now]

    kinds = ["inside"] * 23 + ["corridor"] * 3 + ["late"] * 2 + ["absent"] * 2
    rnd.shuffle(kinds)
    for (sid, name, phone), kind in zip(students, kinds):
        obs = []
        for k in done:
            if kind == "absent" or (kind == "late" and k < 2):
                continue
            if kind == "inside" and rnd.random() < 0.04:   # the odd missed wake-up
                continue
            base = -86 if kind == "corridor" else rnd.uniform(-75, -55)
            major, minor = P.token_to_major_minor(P.slot_token(seed, k))
            rssi = [round(base + rnd.gauss(0, 3)) for _ in range(rnd.randint(3, 10))]
            obs.append({"major": major, "minor": minor, "seen_at": slots[k] + rnd.randint(1, 40), "rssi": rssi})
        if not obs:
            continue
        # like a phone that was offline: everything so far in one signed upload
        r = phone.post("/api/observations", {"observations": obs})
        if r["tier2"]:
            print(f"  {name:16s} {kind:8s} -> asked to verify ({r['tier2'][0]['reason']})")

    # one corridor student was actually inside (phone deep in a bag): passes the ultrasound check
    corridor = [st for st, kd in zip(students, kinds) if kd == "corridor"][0]
    corridor[2].post("/api/tier2/start", {"session_id": sess})
    t = int(time.time())
    code = P.tier2_code(seed, P.tier2_window(t))
    ok = corridor[2].post("/api/tier2/submit", {"session_id": sess, "code": code, "heard_at": t})["ok"]
    print(f"  {corridor[1]:16s} ultrasound check -> {'passed' if ok else 'FAILED'}")
    print(f"\nSession {sess}: {len(done)} of 6 checks done so far.")
    print(f"Dashboard: {s}/sessions/{sess}  (sign in with the admin token)")


def tokens(args):
    seed = P.session_seed(bytes.fromhex(args.room_key), args.start)
    for k, t in enumerate(P.slot_starts(seed, args.start, args.duration, args.n_slots)):
        major, minor = P.token_to_major_minor(P.slot_token(seed, k))
        print(f"slot {k}: {time.strftime('%H:%M:%S', time.localtime(t))}  uuid {P.BEACON_UUID}  "
              f"major {major}  minor {minor}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    tk = sub.add_parser("tokens")
    tk.add_argument("--room-key", required=True)
    tk.add_argument("--start", type=int, required=True)
    tk.add_argument("--duration", type=int, default=3000)
    tk.add_argument("--n-slots", type=int, default=6)
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--admin-token")
    ap.add_argument("--seed", type=int, default=4)
    args = ap.parse_args()
    if args.cmd == "tokens":
        tokens(args)
    else:
        if not args.admin_token:
            ap.error("--admin-token is required")
        simulate(args)


if __name__ == "__main__":
    main()
