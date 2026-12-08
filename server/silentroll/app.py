"""SilentRoll server: device API, room-unit API, admin API and teacher dashboard.

Run:  uvicorn silentroll.app:app --host 0.0.0.0 --port 8000
Env:  SILENTROLL_DB (default silentroll.db), SILENTROLL_ADMIN_TOKEN (required)
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import secrets
import time
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import db as dbmod
from . import protocol as P
from .scoring import ABSENT, PRESENT, UNCERTAIN, score_session

MAX_CLOCK_SKEW = 300          # signed requests must be this fresh (seconds)
TIER2_EMIT_SECONDS = 30       # room unit plays ultrasound this long after a phone asks
TIER2_LISTEN_SECONDS = 15     # phone listens this long
TIER2_MAX_FAILS = 5
UPLOAD_LAG = 180              # seconds a slot's uploads may trail behind before we judge it
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def verify_integrity(token: str | None) -> bool:
    """Hook for Play Integrity / App Attest verdicts.

    TODO(production): send `token` to Google's Play Integrity API (or Apple's App Attest
    verification) and require MEETS_DEVICE_INTEGRITY + a recognised app certificate.
    The MVP accepts every device so it can be tested on debug builds.
    """
    return True


def create_app(db_path: str | None = None, admin_token: str | None = None,
               clock: Callable[[], float] = time.time) -> FastAPI:
    db_path = db_path or os.environ.get("SILENTROLL_DB", "silentroll.db")
    admin_token = admin_token or os.environ.get("SILENTROLL_ADMIN_TOKEN")
    if not admin_token:
        raise RuntimeError("set SILENTROLL_ADMIN_TOKEN")
    conn = dbmod.connect(db_path)
    tier2_fails: dict[tuple[int, str], int] = {}
    app = FastAPI(title="SilentRoll")

    def now() -> int:
        return int(clock())

    def one(sql, *args):
        return conn.execute(sql, args).fetchone()

    def all_(sql, *args):
        return conn.execute(sql, args).fetchall()

    # ------------------------------------------------------------------ helpers
    def require_admin(request: Request):
        tok = request.headers.get("x-admin-token") or request.cookies.get("admin")
        if not tok or not secrets.compare_digest(tok, admin_token):
            raise HTTPException(401, "admin token required")

    def require_room(request: Request, room_id: str):
        room = one("SELECT * FROM rooms WHERE id=?", room_id)
        tok = request.headers.get("x-room-token", "")
        if not room or not secrets.compare_digest(tok, room["api_token"]):
            raise HTTPException(401, "bad room token")
        return room

    async def signed(request: Request) -> tuple[dict, dict]:
        """Verify an ECDSA-P256 signature from a bound device. Returns (student_row, body)."""
        raw = await request.body()
        device_id = request.headers.get("x-device-id", "")
        sig = request.headers.get("x-signature", "")
        student = one("SELECT * FROM students WHERE device_id=?", device_id)
        if not student:
            raise HTTPException(401, "unknown device")
        try:
            pub = serialization.load_pem_public_key(student["device_pubkey_pem"].encode())
            pub.verify(base64.b64decode(sig), raw, ec.ECDSA(hashes.SHA256()))
            body = json.loads(raw)
        except (InvalidSignature, ValueError):
            raise HTTPException(401, "bad signature")
        if body.get("device_id") != device_id:
            raise HTTPException(401, "device mismatch")
        if abs(now() - int(body.get("sent_at", 0))) > MAX_CLOCK_SKEW:
            raise HTTPException(401, "stale request (check the phone clock)")
        return student, body

    def room_seed(session) -> bytes:
        room = one("SELECT key_hex FROM rooms WHERE id=?", session["room_id"])
        return P.session_seed(bytes.fromhex(room["key_hex"]), session["start"])

    def session_slots(session) -> list[int]:
        return P.slot_starts(room_seed(session), session["start"], session["duration"],
                             session["n_slots"])

    def sessions_for_student(student_id: str, t: int):
        return all_("""SELECT s.* FROM sessions s JOIN enrollments e ON e.course_id = s.course_id
                       WHERE e.student_id=? AND s.start - ? <= ? AND ? <= s.start + s.duration + ?""",
                    student_id, P.SLOT_GRACE, t, t, P.SLOT_GRACE)

    def results(session, t: int):
        slots = session_slots(session)
        if t >= session["start"] + session["duration"]:
            elapsed = session["n_slots"]
        else:
            elapsed = sum(1 for s in slots if s + P.SLOT_LEN <= t)
        return _results(session, slots, elapsed)

    def _results(session, slots, elapsed):
        roster_rows = all_("""SELECT st.id, st.name, st.device_id FROM students st
                              JOIN enrollments e ON e.student_id = st.id
                              WHERE e.course_id=? ORDER BY st.name""", session["course_id"])
        obs: dict[str, dict[int, float]] = {}
        for o in all_("SELECT student_id, slot, rssi FROM observations WHERE session_id=?", session["id"]):
            obs.setdefault(o["student_id"], {})[o["slot"]] = o["rssi"]
        t2 = {r["student_id"]: r for r in all_("SELECT * FROM tier2 WHERE session_id=?", session["id"])}
        ov = {r["student_id"]: r["status"] for r in
              all_("SELECT * FROM overrides WHERE session_id=?", session["id"])}
        scored = score_session(obs, [r["id"] for r in roster_rows], session["n_slots"], elapsed,
                               {s for s, r in t2.items() if r["ok"]}, ov)
        names = {r["id"]: r for r in roster_rows}
        return slots, elapsed, [(names[r.student_id], r, t2.get(r.student_id)) for r in scored]

    def maybe_request_tier2(session, student_id: str, t: int):
        if one("SELECT 1 FROM tier2 WHERE session_id=? AND student_id=?", session["id"], student_id):
            return
        slots = session_slots(session)
        # Judge missed slots only once they are "settled" (ended UPLOAD_LAG ago), so a phone
        # whose earlier uploads are still queued is not flagged for slots we haven't received.
        settled = sum(1 for s in slots if s + P.SLOT_LEN + UPLOAD_LAG <= t)
        started = sum(1 for s in slots if s <= t)
        _, _, rows = _results(session, slots, settled)
        res = next(r for _, r, _ in rows if r.student_id == student_id)
        weak_slots = sum(c.weak for c in res.slots[:started])
        reason = None
        if weak_slots >= 2 or (res.status == UNCERTAIN and settled >= 2):
            reason = "uncertain"
        elif res.status == PRESENT:
            audit_after = P.audit_pick(room_seed(session), student_id, session["n_slots"])
            if audit_after is not None and settled - 1 >= audit_after:
                reason = "audit"
        if reason:
            conn.execute("INSERT INTO tier2 (session_id, student_id, reason, requested_at) VALUES (?,?,?,?)",
                         (session["id"], student_id, reason, t))

    def pending_tier2(student_id: str, t: int) -> list[dict]:
        rows = all_("""SELECT t.session_id, t.reason, s.start + s.duration AS ends
                       FROM tier2 t JOIN sessions s ON s.id = t.session_id
                       WHERE t.student_id=? AND t.ok=0 AND s.start <= ? AND ? <= s.start + s.duration""",
                    student_id, t, t)
        for r in rows:
            conn.execute("UPDATE tier2 SET delivered_at=COALESCE(delivered_at, ?) "
                         "WHERE session_id=? AND student_id=?", (t, r["session_id"], student_id))
        return [{"session_id": r["session_id"], "reason": r["reason"], "expires_at": r["ends"]}
                for r in rows]

    def live_session(session_id: int, t: int):
        s = one("SELECT * FROM sessions WHERE id=?", session_id)
        if not s or not (s["start"] <= t <= s["start"] + s["duration"] + 120):
            raise HTTPException(409, "session is not running")
        return s

    # ------------------------------------------------------------- admin API
    @app.post("/admin/rooms")
    async def admin_room(request: Request):
        require_admin(request)
        b = await request.json()
        key, tok = secrets.token_hex(32), secrets.token_urlsafe(24)
        conn.execute("INSERT INTO rooms (id, name, key_hex, api_token) VALUES (?,?,?,?)",
                     (b["id"], b.get("name", b["id"]), key, tok))
        return {"id": b["id"], "key_hex": key, "api_token": tok}

    @app.post("/admin/courses")
    async def admin_course(request: Request):
        require_admin(request)
        b = await request.json()
        conn.execute("INSERT INTO courses (id, name) VALUES (?,?)", (b["id"], b.get("name", b["id"])))
        return {"id": b["id"]}

    def new_code() -> str:
        return "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))

    @app.post("/admin/students")
    async def admin_student(request: Request):
        require_admin(request)
        b = await request.json()
        code = new_code()
        conn.execute("INSERT INTO students (id, name, enroll_code) VALUES (?,?,?)",
                     (b["id"], b.get("name", b["id"]), code))
        return {"id": b["id"], "enroll_code": code}

    @app.post("/admin/students/{student_id}/reset-device")
    async def admin_reset_device(student_id: str, request: Request):
        require_admin(request)
        code = new_code()
        cur = conn.execute("UPDATE students SET device_id=NULL, device_pubkey_pem=NULL, enroll_code=? "
                           "WHERE id=?", (code, student_id))
        if not cur.rowcount:
            raise HTTPException(404)
        return {"id": student_id, "enroll_code": code}

    @app.post("/admin/enroll")
    async def admin_enroll(request: Request):
        require_admin(request)
        b = await request.json()
        for sid in b["student_ids"]:
            conn.execute("INSERT OR IGNORE INTO enrollments VALUES (?,?)", (b["course_id"], sid))
        return {"ok": True}

    @app.post("/admin/sessions")
    async def admin_session(request: Request):
        require_admin(request)
        b = await request.json()
        n = int(b.get("n_slots", 6))
        if int(b["duration"]) // n < P.SLOT_LEN:
            raise HTTPException(400, "session too short for that many slots")
        cur = conn.execute("INSERT INTO sessions (course_id, room_id, start, duration, n_slots) "
                           "VALUES (?,?,?,?,?)", (b["course_id"], b["room_id"], int(b["start"]),
                                                  int(b["duration"]), n))
        return {"id": cur.lastrowid}

    # ------------------------------------------------------------ device API
    @app.post("/api/devices/register")
    async def register(request: Request):
        b = await request.json()
        st = one("SELECT * FROM students WHERE id=?", b.get("student_id", ""))
        code = (b.get("enroll_code") or "").strip().upper()
        if not st or not st["enroll_code"] or not secrets.compare_digest(code, st["enroll_code"]):
            raise HTTPException(403, "wrong student id or enrolment code")
        if not verify_integrity(b.get("integrity_token")):
            raise HTTPException(403, "device failed integrity check")
        try:
            der = base64.b64decode(b["public_key_der_b64"])
            pub = serialization.load_der_public_key(der)
            assert isinstance(pub, ec.EllipticCurvePublicKey)
        except Exception:
            raise HTTPException(400, "bad public key")
        pem = pub.public_bytes(serialization.Encoding.PEM,
                               serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        device_id = secrets.token_urlsafe(12)
        conn.execute("UPDATE students SET device_id=?, device_pubkey_pem=?, enroll_code=NULL WHERE id=?",
                     (device_id, pem, st["id"]))
        return {"device_id": device_id, "student_name": st["name"], "beacon_uuid": P.BEACON_UUID}

    @app.post("/api/observations")
    async def observations(request: Request):
        student, b = await signed(request)
        t = now()
        accepted, touched = 0, {}
        for o in b.get("observations", []):
            seen = int(o["seen_at"])
            rssi = [float(x) for x in o.get("rssi", []) if -127 <= float(x) <= 20]
            if not rssi or seen > t + 60:
                continue
            token = P.major_minor_to_token(int(o["major"]), int(o["minor"]))
            for s in sessions_for_student(student["id"], seen):
                seed = room_seed(s)
                slots = P.slot_starts(seed, s["start"], s["duration"], s["n_slots"])
                for k, st in enumerate(slots):
                    if (P.slot_token(seed, k) == token and
                            st - P.SLOT_GRACE <= seen <= st + P.SLOT_LEN + P.SLOT_GRACE):
                        conn.execute(
                            """INSERT INTO observations VALUES (?,?,?,?,?,?,?)
                               ON CONFLICT (session_id, student_id, slot) DO UPDATE SET
                                 rssi=excluded.rssi, n_samples=excluded.n_samples,
                                 seen_at=excluded.seen_at, received_at=excluded.received_at
                               WHERE excluded.n_samples > observations.n_samples""",
                            (s["id"], student["id"], k, median(rssi), len(rssi), seen, t))
                        accepted += 1
                        touched[s["id"]] = s
        for s in touched.values():
            if s["start"] <= t <= s["start"] + s["duration"]:
                maybe_request_tier2(s, student["id"], t)
        return {"accepted": accepted, "tier2": pending_tier2(student["id"], t)}

    @app.post("/api/tier2/pending")
    async def tier2_pending(request: Request):
        student, _ = await signed(request)
        return {"tier2": pending_tier2(student["id"], now())}

    @app.post("/api/tier2/start")
    async def tier2_start(request: Request):
        student, b = await signed(request)
        t = now()
        s = live_session(int(b["session_id"]), t)
        if not one("SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?",
                   s["course_id"], student["id"]):
            raise HTTPException(403, "not enrolled")
        conn.execute("UPDATE rooms SET tier2_until=MAX(tier2_until, ?) WHERE id=?",
                     (t + TIER2_EMIT_SECONDS, s["room_id"]))
        return {"listen_seconds": TIER2_LISTEN_SECONDS}

    @app.post("/api/tier2/submit")
    async def tier2_submit(request: Request):
        student, b = await signed(request)
        t = now()
        s = live_session(int(b["session_id"]), t)
        key = (s["id"], student["id"])
        if tier2_fails.get(key, 0) >= TIER2_MAX_FAILS:
            raise HTTPException(429, "too many failed attempts, ask your teacher")
        heard = int(b["heard_at"])
        room = one("SELECT tier2_until FROM rooms WHERE id=?", s["room_id"])
        seed = room_seed(s)
        w = P.tier2_window(heard)
        valid = {P.tier2_code(seed, w + d) for d in (-1, 0, 1)}
        ok = (t - 60 <= heard <= t + 5 and heard <= room["tier2_until"] + 5
              and int(b["code"]) in valid)
        if not ok:
            tier2_fails[key] = tier2_fails.get(key, 0) + 1
            return {"ok": False}
        conn.execute("""INSERT INTO tier2 (session_id, student_id, reason, requested_at, completed_at, ok)
                        VALUES (?,?,?,?,?,1)
                        ON CONFLICT (session_id, student_id) DO UPDATE SET ok=1, completed_at=excluded.completed_at""",
                     (s["id"], student["id"], "voluntary", t, t))
        return {"ok": True}

    # --------------------------------------------------------- room unit API
    @app.get("/api/rooms/{room_id}/schedule")
    def room_schedule(room_id: str, request: Request):
        require_room(request, room_id)
        t = now()
        rows = all_("SELECT start, duration, n_slots FROM sessions WHERE room_id=? "
                    "AND start + duration >= ? AND start <= ? ORDER BY start", room_id, t - 60, t + 86400)
        return {"now": t, "slot_len": P.SLOT_LEN, "sessions": [dict(r) for r in rows]}

    @app.get("/api/rooms/{room_id}/tier2")
    def room_tier2(room_id: str, request: Request):
        room = require_room(request, room_id)
        t = now()
        return {"active": room["tier2_until"] >= t, "now": t}

    # ------------------------------------------------------------- dashboard
    def fmt(t: int, f="%a %d %b, %H:%M") -> str:
        return datetime.fromtimestamp(t).strftime(f)

    TEMPLATES.env.filters["clock"] = lambda t: fmt(t, "%H:%M:%S")
    TEMPLATES.env.filters["when"] = fmt

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, error: str = ""):
        return TEMPLATES.TemplateResponse(request, "login.html", {"error": error})

    @app.post("/login")
    def login(token: str = Form(...)):
        if not secrets.compare_digest(token, admin_token):
            return RedirectResponse("/login?error=1", status_code=303)
        r = RedirectResponse("/", status_code=303)
        r.set_cookie("admin", token, httponly=True, samesite="strict")
        return r

    def dash_auth(request: Request):
        try:
            require_admin(request)
            return None
        except HTTPException:
            return RedirectResponse("/login", status_code=303)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        if (r := dash_auth(request)):
            return r
        t = now()
        rows = all_("""SELECT s.*, c.name AS course, r.name AS room FROM sessions s
                       JOIN courses c ON c.id=s.course_id JOIN rooms r ON r.id=s.room_id
                       WHERE s.start + s.duration >= ? ORDER BY s.start DESC LIMIT 100""", t - 14 * 86400)
        return TEMPLATES.TemplateResponse(request, "sessions.html", {"sessions": rows, "now": t})

    @app.get("/sessions/{sid}", response_class=HTMLResponse)
    def session_page(sid: int, request: Request):
        if (r := dash_auth(request)):
            return r
        s = one("""SELECT s.*, c.name AS course, r.name AS room FROM sessions s
                   JOIN courses c ON c.id=s.course_id JOIN rooms r ON r.id=s.room_id WHERE s.id=?""", sid)
        if not s:
            raise HTTPException(404)
        t = now()
        slots, elapsed, rows = results(s, t)
        counts = {k: sum(1 for _, r, _ in rows if r.status == k)
                  for k in (PRESENT, UNCERTAIN, ABSENT, "pending")}
        live = s["start"] <= t <= s["start"] + s["duration"]
        return TEMPLATES.TemplateResponse(request, "session.html", {
            "s": s, "slots": slots, "elapsed": elapsed, "rows": rows, "counts": counts,
            "live": live, "now": t, "slot_len": P.SLOT_LEN})

    @app.post("/sessions/{sid}/override")
    def override(sid: int, request: Request, student_id: str = Form(...), status: str = Form(...)):
        if (r := dash_auth(request)):
            return r
        if status == "clear":
            conn.execute("DELETE FROM overrides WHERE session_id=? AND student_id=?", (sid, student_id))
        elif status in (PRESENT, ABSENT):
            conn.execute("INSERT OR REPLACE INTO overrides VALUES (?,?,?,?)", (sid, student_id, status, now()))
        return RedirectResponse(f"/sessions/{sid}", status_code=303)

    @app.post("/sessions/{sid}/verify")
    def request_verify(sid: int, request: Request, student_id: str = Form(...)):
        if (r := dash_auth(request)):
            return r
        conn.execute("""INSERT INTO tier2 (session_id, student_id, reason, requested_at) VALUES (?,?,?,?)
                        ON CONFLICT (session_id, student_id) DO UPDATE SET
                          reason='teacher', requested_at=excluded.requested_at, delivered_at=NULL
                        WHERE ok=0""", (sid, student_id, "teacher", now()))
        tier2_fails.pop((sid, student_id), None)
        return RedirectResponse(f"/sessions/{sid}", status_code=303)

    @app.get("/sessions/{sid}/export.csv", response_class=PlainTextResponse)
    def export(sid: int, request: Request):
        require_admin(request)
        s = one("SELECT * FROM sessions WHERE id=?", sid)
        if not s:
            raise HTTPException(404)
        _, _, rows = results(s, now())
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["student_id", "name", "status", "reason", "slots_heard", "slots_good"])
        for st, r, _ in rows:
            w.writerow([st["id"], st["name"], r.status, r.reason, r.heard, r.good])
        return PlainTextResponse(buf.getvalue(), media_type="text/csv")

    app.state.conn = conn
    return app


# `uvicorn silentroll.app:app` needs a module-level app; tests call create_app() directly.
app = create_app() if os.environ.get("SILENTROLL_ADMIN_TOKEN") else None
