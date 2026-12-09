# SPDX-License-Identifier: AGPL-3.0-or-later
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sellspecht.llm.fake import FakeThinker
from sellspecht.profile.loader import load_profile
from sellspecht.scoring.intent import compute_intent
from sellspecht.scoring.priority import compute_priority, score_company

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")
NOW = datetime(2026, 12, 7, tzinfo=UTC)


def _obs(code, days_ago, conf=1.0):
    return {"signal_code": code, "confidence": conf, "observed_at": NOW - timedelta(days=days_ago),
            "evidence_url": "https://x", "value": "v"}


def test_intent_decay():
    score, contrib = compute_intent(PROFILE, [_obs("stelle_service", 60)], NOW)
    assert math.isclose(contrib[0]["contribution"], 0.4, rel_tol=1e-6)
    assert score == round(100 * (1 - math.exp(-0.4)))


def test_latest_observation_per_code_only():
    _, contrib = compute_intent(PROFILE, [_obs("stelle_service", 200), _obs("stelle_service", 0)], NOW)
    assert len(contrib) == 1 and math.isclose(contrib[0]["contribution"], 0.8)


def test_no_signals_zero():
    assert compute_intent(PROFILE, [], NOW) == (0, [])


def test_priority_formula():
    assert compute_priority(PROFILE, 80, 0) == 40.0
    assert compute_priority(PROFILE, 80, 100) == 80.0


ANSWER = {"choices": {"branche": {"row": "maschinenbau", "evidence": "x"}, "bedarf": {"row": "service", "evidence": "y"}},
          "deductions": [], "employees_estimate": 150}


def _company(store):
    store.register_signal_codes({c: s.description for c, s in PROFILE.signals.items()})
    cid, _ = store.upsert_company("A", "a.de", source="t", postal_code="78048", country="DE")
    store.update_company(cid, status="enriched", page_text="Text")
    return cid


def test_score_company_saves(store):
    cid = _company(store)
    store.add_observation(cid, "stelle_service", "Servicetechniker", 1.0, "https://a.de/j", "jobs", None, observed_at=NOW)
    res = score_company(store, FakeThinker([ANSWER]), PROFILE, cid, NOW)
    assert res.status == "ok"
    s = store.latest_score(cid)
    assert s["fit"] == 100 and s["intent"] == 55 and s["priority"] == 77.5
    assert s["profile_version"] == "beispiel-1" and s["breakdown"]["intent_contributions"][0]["code"] == "stelle_service"
    assert store.get_company(cid)["status"] == "scored"


def test_exclude_signal_disqualifies(store):
    cid = _company(store)
    store.add_observation(cid, "insolvenz", "Insolvenz angemeldet", 0.8, "https://n", "news", None, observed_at=NOW)
    score_company(store, FakeThinker([ANSWER]), PROFILE, cid, NOW)
    c = store.get_company(cid)
    assert c["status"] == "disqualified" and "insolvenz" in store.latest_score(cid)["breakdown"]["note"]


def test_think_error_no_score_written(store):
    cid = _company(store)
    res = score_company(store, FakeThinker(["kaputt"]), PROFILE, cid, NOW)
    assert res.status == "red" and store.latest_score(cid) is None
    c = store.get_company(cid)
    assert c["last_failure_step"] == "score" and c["status"] == "enriched"
