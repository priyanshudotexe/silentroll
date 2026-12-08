from silentroll.scoring import (ABSENT, PENDING, PRESENT, UNCERTAIN, score_session)

ROSTER = ["inside1", "inside2", "inside3", "corridor", "late", "skipper", "verified", "fixed"]
N = 6
INSIDE = {k: -60.0 for k in range(N)}

OBS = {
    "inside1": dict(INSIDE),
    "inside2": {k: -64.0 for k in range(N)},
    "inside3": {k: -58.0 for k in range(N)},
    "corridor": {k: -82.0 for k in range(N)},        # heard every slot, but ~20 dB weaker
    "late": {k: -61.0 for k in range(3, N)},          # arrived halfway
    "skipper": {0: -60.0},                            # left after the first slot
    "verified": {k: -84.0 for k in range(N)},
}


def by_id(results):
    return {r.student_id: r for r in results}


def test_full_class():
    r = by_id(score_session(OBS, ROSTER, N, elapsed=N, tier2_ok={"verified"},
                            overrides={"fixed": PRESENT}))
    assert r["inside1"].status == PRESENT
    assert r["inside2"].status == PRESENT
    assert r["corridor"].status == UNCERTAIN and "weak" in r["corridor"].reason
    assert r["late"].status == UNCERTAIN
    assert r["skipper"].status == ABSENT
    assert r["verified"].status == PRESENT
    assert r["fixed"].status == PRESENT and r["fixed"].reason == "teacher override"


def test_live_scoring_only_counts_elapsed_slots():
    r = by_id(score_session(OBS, ROSTER, N, elapsed=1))
    assert r["inside1"].status == PRESENT
    assert r["late"].status == PENDING
    assert r["skipper"].status == PRESENT  # was there for slot 0
    r = by_id(score_session(OBS, ROSTER, N, elapsed=0))
    assert {x.status for x in r.values()} == {PENDING}


def test_no_class_median_with_few_peers():
    obs = {"a": {0: -85.0}, "b": {0: -60.0}}
    r = by_id(score_session(obs, ["a", "b"], 1, elapsed=1))
    assert r["a"].status == PRESENT  # can't call it weak without enough peers


def test_one_missed_wakeup_is_forgiven():
    obs = {s: {k: -60.0 for k in range(N)} for s in ["a", "b", "c"]}
    del obs["a"][1]
    r = by_id(score_session(obs, ["a", "b", "c"], N, elapsed=3))
    assert r["a"].status == PRESENT          # 2 of 3 so far
    del obs["a"][4]
    r = by_id(score_session(obs, ["a", "b", "c"], N, elapsed=N))
    assert r["a"].status == UNCERTAIN        # 4 of 6 at the end is not enough
