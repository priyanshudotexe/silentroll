from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    key_hex TEXT NOT NULL, api_token TEXT NOT NULL,
    tier2_until INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS courses (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS students (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    enroll_code TEXT,               -- one-time code, cleared once a device is bound
    device_id TEXT UNIQUE, device_pubkey_pem TEXT
);
CREATE TABLE IF NOT EXISTS enrollments (
    course_id TEXT NOT NULL REFERENCES courses(id),
    student_id TEXT NOT NULL REFERENCES students(id),
    PRIMARY KEY (course_id, student_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id TEXT NOT NULL REFERENCES courses(id),
    room_id TEXT NOT NULL REFERENCES rooms(id),
    start INTEGER NOT NULL, duration INTEGER NOT NULL, n_slots INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    session_id INTEGER NOT NULL, student_id TEXT NOT NULL, slot INTEGER NOT NULL,
    rssi REAL NOT NULL, n_samples INTEGER NOT NULL,
    seen_at INTEGER NOT NULL, received_at INTEGER NOT NULL,
    PRIMARY KEY (session_id, student_id, slot)
);
CREATE TABLE IF NOT EXISTS tier2 (
    session_id INTEGER NOT NULL, student_id TEXT NOT NULL,
    reason TEXT NOT NULL, requested_at INTEGER NOT NULL,
    delivered_at INTEGER, completed_at INTEGER, ok INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (session_id, student_id)
);
CREATE TABLE IF NOT EXISTS overrides (
    session_id INTEGER NOT NULL, student_id TEXT NOT NULL,
    status TEXT NOT NULL, at INTEGER NOT NULL,
    PRIMARY KEY (session_id, student_id)
);
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn
