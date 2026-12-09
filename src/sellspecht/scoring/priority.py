# SPDX-License-Identifier: AGPL-3.0-or-later
"""Priorität = Fit, verstärkt durch Anlass. Und der komplette Bewertungslauf für eine Firma."""

from datetime import datetime

from sellspecht.db.store import Store, now as utcnow
from sellspecht.llm.base import ThinkError, Thinker
from sellspecht.profile.model import Profile
from sellspecht.runs import PhaseResult
from sellspecht.scoring.classify import classify
from sellspecht.scoring.fit import compute_fit
from sellspecht.scoring.intent import compute_intent


def compute_priority(profile: Profile, fit: int, intent: int) -> float:
    floor = profile.priority.intent_floor
    return round(fit * (floor + (1 - floor) * intent / 100), 2)


def score_company(store: Store, thinker: Thinker, profile: Profile, company_id: str,
                  now: datetime | None = None) -> PhaseResult:
    now = now or utcnow()
    company = store.get_company(company_id)
    observations = store.observations_for(company_id)
    try:
        cls = classify(thinker, profile, company)
    except ThinkError as e:
        store.mark_failure(company_id, "score", str(e), retry_hours=6)
        return PhaseResult("work", "score", "red", f"{company['name']}: {e}")
    fit = compute_fit(profile, company, cls, observations)
    intent, contributions = compute_intent(profile, observations, now)
    excluded = sorted({o["signal_code"] for o in observations
                       if o["signal_code"] in profile.signals and profile.signals[o["signal_code"]].kind == "exclude"})
    disqualified = fit.disqualified or bool(excluded)
    note = fit.note or (f"Ausschluss-Signal: {', '.join(excluded)}" if excluded else "")
    priority = 0.0 if disqualified else compute_priority(profile, fit.total, intent)
    breakdown = {"fit": fit.breakdown, "intent_contributions": contributions, "note": note,
                 "disqualified": disqualified, "profile_version": profile.version}
    store.save_score(company_id, fit.total, intent, priority, breakdown, profile.version)
    store.update_company(company_id, status="disqualified" if disqualified else "scored", scored_at=now,
                         **store.clear_failure(company_id))
    return PhaseResult("work", "score", "ok", company["name"],
                       {"fit": fit.total, "intent": intent, "priority": priority, "disqualified": disqualified})
