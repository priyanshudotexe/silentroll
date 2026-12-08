"""Tier 1 scoring: turn per-slot BLE observations into green / amber / red.

Pure functions, no I/O, so the rules are easy to test and tune.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import median

WEAK_MARGIN_DB = 10.0     # this far below the class median for a slot = "weak" (probably outside)
ABS_FLOOR_DBM = -92.0     # never trust a reading weaker than this
MIN_PEERS_FOR_MEDIAN = 3  # need this many students in a slot to compare against the class
PRESENT_FRACTION = 0.8
ABSENT_FRACTION = 0.2

PRESENT, ABSENT, UNCERTAIN, PENDING = "present", "absent", "uncertain", "pending"


@dataclass
class SlotCell:
    heard: bool
    rssi: float | None = None
    weak: bool = False


@dataclass
class StudentResult:
    student_id: str
    status: str
    reason: str
    slots: list[SlotCell] = field(default_factory=list)
    heard: int = 0
    good: int = 0


def allowed_misses(elapsed: int) -> int:
    """Phones occasionally miss a wake-up, so one missed slot is always forgiven."""
    return max(1, math.floor((1 - PRESENT_FRACTION) * elapsed))


def class_medians(obs: dict[str, dict[int, float]], n_slots: int) -> list[float | None]:
    out = []
    for k in range(n_slots):
        vals = [s[k] for s in obs.values() if k in s]
        out.append(median(vals) if len(vals) >= MIN_PEERS_FOR_MEDIAN else None)
    return out


def score_student(student_id: str, mine: dict[int, float], medians: list[float | None],
                  elapsed: int, tier2_ok: bool = False, override: str | None = None
                  ) -> StudentResult:
    """elapsed = how many slots have finished so far (n_slots once the class is over)."""
    cells = []
    for k in range(len(medians)):
        if k not in mine:
            cells.append(SlotCell(heard=False))
            continue
        r = mine[k]
        weak = r < ABS_FLOOR_DBM or (medians[k] is not None and r < medians[k] - WEAK_MARGIN_DB)
        cells.append(SlotCell(heard=True, rssi=r, weak=weak))

    counted = cells[:elapsed]
    heard = sum(c.heard for c in counted)
    good = sum(c.heard and not c.weak for c in counted)
    res = StudentResult(student_id, PENDING, "no slots yet", cells, heard, good)

    if override:
        res.status, res.reason = override, "teacher override"
    elif tier2_ok:
        res.status, res.reason = PRESENT, "verified by ultrasound"
    elif elapsed == 0:
        pass
    elif good >= max(1, elapsed - allowed_misses(elapsed)):
        res.status, res.reason = PRESENT, f"{good}/{elapsed} slots, signal normal"
    elif elapsed >= 2 and heard <= math.floor(ABSENT_FRACTION * elapsed):
        res.status, res.reason = ABSENT, f"heard {heard}/{elapsed} slots"
    elif heard == 0:
        res.status, res.reason = PENDING, "nothing heard yet"
    else:
        weak = heard - good
        res.status = UNCERTAIN
        res.reason = f"{good}/{elapsed} good slots" + (f", {weak} weak signal" if weak else "")
    return res


def score_session(obs: dict[str, dict[int, float]], roster: list[str], n_slots: int,
                  elapsed: int, tier2_ok: set[str] = frozenset(),
                  overrides: dict[str, str] | None = None) -> list[StudentResult]:
    overrides = overrides or {}
    med = class_medians(obs, n_slots)
    return [score_student(s, obs.get(s, {}), med, elapsed, s in tier2_ok, overrides.get(s))
            for s in roster]
