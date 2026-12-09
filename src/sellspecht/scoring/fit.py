# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fit-Punkte deterministisch aus Profil + Einordnung berechnen."""

from dataclasses import dataclass

from sellspecht.profile.model import Component, Profile
from sellspecht.scoring.classify import Classification


@dataclass
class FitResult:
    total: int
    breakdown: dict
    disqualified: bool
    note: str = ""


def _employees_row(comp: Component, company: dict, estimate: int | None) -> tuple[str | None, bool]:
    lo, hi = company.get("employees_min"), company.get("employees_max")
    estimated = False
    if lo is None and hi is None and estimate:
        lo = hi = estimate
        estimated = True
    if lo is None and hi is None:
        return comp.default_row, False
    value = lo if hi is None else (hi if lo is None else (lo + hi) // 2)
    for row in comp.rows:
        if row.min is None and row.max is None:
            continue
        if (row.min is None or value >= row.min) and (row.max is None or value <= row.max):
            return row.id, estimated
    return comp.default_row, estimated


def _region_row(comp: Component, company: dict) -> str | None:
    country = (company.get("country") or "").upper()
    plz = company.get("postal_code") or ""
    if not country and plz.isdigit() and len(plz) == 5:
        country = "DE"
    if not country:
        return comp.default_row
    for row in comp.rows:  # Reihenfolge im Profil = Vorrang
        if not row.countries:
            continue
        if country in row.countries or "*" in row.countries:
            if row.postal_prefixes and not any(plz.startswith(p) for p in row.postal_prefixes):
                continue
            return row.id
    return comp.default_row


def compute_fit(profile: Profile, company: dict, cls: Classification, observations: list[dict]) -> FitResult:
    breakdown: dict = {}
    for comp in profile.fit.components:
        entry: dict = {}
        if comp.kind == "llm_choice":
            choice = cls.choices.get(comp.id, {"row": comp.default_row, "evidence": ""})
            row_id, entry["evidence"] = choice["row"], choice.get("evidence", "")
        elif comp.kind == "employees":
            row_id, estimated = _employees_row(comp, company, cls.employees_estimate)
            entry["estimated"] = estimated
        else:
            row_id = _region_row(comp, company)
        row = comp.row(row_id) if row_id else None
        entry.update(row=row_id, label=row.label if row else "–", points=row.points if row else 0)
        breakdown[comp.id] = entry

    deductions = []
    for d in cls.deductions:
        spec = next(x for x in profile.fit.deductions if x.id == d["id"])
        deductions.append({"id": spec.id, "label": spec.label, "points": spec.points, "evidence": d["evidence"]})
    breakdown["deductions"] = deductions
    raw = sum(breakdown[c.id]["points"] for c in profile.fit.components) + sum(d["points"] for d in deductions)
    total = max(0, raw)

    present = {o["signal_code"] for o in observations}
    disqualified, note = False, ""
    for rule in profile.fit.hard_rules:
        comp_entry = breakdown[rule.when_component]
        comp = profile.fit.component(rule.when_component)
        if comp_entry["row"] == comp.default_row and comp.kind == "region":
            continue  # unbekannter Ort ist kein auswärtiger Ort
        if comp_entry["points"] <= rule.max_points and not (rule.unless_signal and rule.unless_signal in present):
            disqualified, note = True, rule.note
            break
    breakdown["total"] = total
    return FitResult(total, breakdown, disqualified, note)
