# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signal-Module: jedes liefert belegte Beobachtungen über eine Firma."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sellspecht.db.store import Store, UnknownSignal, now
from sellspecht.profile.model import Profile
from sellspecht.runs import PhaseResult


@dataclass
class Observation:
    signal_code: str
    value: str
    confidence: float
    evidence_url: str | None
    observed_at: datetime


class SignalModule(Protocol):
    name: str
    codes: set[str]
    cost_per_company: float

    def collect(self, company: dict) -> list[Observation]: ...


PARTIAL_ACCEPT_AFTER = 3


def run_signals(store: Store, company_id: str, modules: list[SignalModule], profile: Profile,
                run_id: str | None) -> PhaseResult:
    company = store.get_company(company_id)
    saved, errors, succeeded = 0, [], 0
    for module in modules:
        try:
            observations = module.collect(company)
        except Exception as e:  # ein defektes Modul darf die anderen nicht aufhalten
            errors.append(f"{module.name}: {e}")
            continue
        succeeded += 1
        for obs in observations:
            if obs.signal_code not in profile.signals:
                continue
            try:
                store.add_observation(company_id, obs.signal_code, obs.value, obs.confidence, obs.evidence_url,
                                      module.name, run_id, observed_at=obs.observed_at)
                saved += 1
            except UnknownSignal:
                errors.append(f"{module.name}: Code {obs.signal_code} nicht registriert (sellspecht init)")
    if errors:
        attempts = (company.get("failure_count") or 0) + 1
        reason = f"{company['name']}: " + "; ".join(errors)
        if succeeded and attempts >= PARTIAL_ACCEPT_AFTER:
            # nach mehreren Versuchen mit dem Teilergebnis weitermachen – aber ehrlich rot melden
            store.update_company(company_id, signals_checked_at=now(), last_failure=reason[:1000],
                                 last_failure_step="signals")
            return PhaseResult("work", "signals", "red", reason + " – Teilergebnis übernommen", {"observations": saved})
        store.mark_failure(company_id, "signals", reason, retry_hours=6)
        return PhaseResult("work", "signals", "red", reason, {"observations": saved})
    store.update_company(company_id, signals_checked_at=now(), **store.clear_failure(company_id))
    return PhaseResult("work", "signals", "ok", company["name"], {"observations": saved})
