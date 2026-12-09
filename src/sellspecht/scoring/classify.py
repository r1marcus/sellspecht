# SPDX-License-Identifier: AGPL-3.0-or-later
"""Das Modell ordnet ein – es vergibt keine Punkte. Erfundene IDs werden verworfen."""

from dataclasses import dataclass, field

from sellspecht.llm.base import ThinkError, Thinker
from sellspecht.profile.model import Profile
from sellspecht.untrusted import PREAMBLE, fence_untrusted


@dataclass
class Classification:
    choices: dict[str, dict] = field(default_factory=dict)   # component_id -> {"row", "evidence"}
    deductions: list[dict] = field(default_factory=list)      # [{"id", "evidence"}]
    employees_estimate: int | None = None


def _schema(profile: Profile) -> dict:
    comps = [c for c in profile.fit.components if c.kind == "llm_choice"]
    return {
        "type": "object",
        "properties": {
            "choices": {"type": "object", "properties": {
                c.id: {"type": "object", "properties": {"row": {"enum": [r.id for r in c.rows]},
                                                        "evidence": {"type": "string"}}} for c in comps}},
            "deductions": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"enum": [d.id for d in profile.fit.deductions]}, "evidence": {"type": "string"}}}},
            "employees_estimate": {"type": ["integer", "null"]},
        },
        "required": ["choices", "deductions", "employees_estimate"],
    }


def _prompt(profile: Profile, company: dict) -> str:
    lines = [PREAMBLE, "", f"Angebot des Anwenders: {profile.offer.strip()}", "",
             f"Ordne die Firma „{company.get('name')}“ ein. Wähle je Kategorie genau eine Zeile (ID) und belege die "
             "Wahl mit einem kurzen Zitat oder Fakt aus dem Material. Ohne Hinweis: die Zeile für „kein Hinweis“ bzw. "
             "„sonstige“ wählen. Erfinde nichts.", ""]
    for comp in profile.fit.components:
        if comp.kind != "llm_choice":
            continue
        lines.append(f"Kategorie {comp.id} ({comp.label}):")
        lines += [f"  - {r.id}: {r.label}" + (f" ({r.hint})" if r.hint else "") for r in comp.rows]
    if profile.fit.deductions:
        lines.append("Abzüge – nur angeben, wenn klar belegt:")
        lines += [f"  - {d.id}: {d.label}" + (f" ({d.hint})" if d.hint else "") for d in profile.fit.deductions]
    lines += ["", "employees_estimate: geschätzte Mitarbeiterzahl, nur wenn im Material genannt oder klar ableitbar, "
              "sonst null.", "",
              fence_untrusted(company.get("description") or "", "beschreibung"),
              fence_untrusted(company.get("page_text") or "", "website")]
    return "\n".join(lines)


def classify(thinker: Thinker, profile: Profile, company: dict) -> Classification:
    answer = thinker.think(_prompt(profile, company), _schema(profile))
    choices_raw = answer.get("choices")
    if not isinstance(choices_raw, dict):
        raise ThinkError("Antwort ohne choices")
    result = Classification()
    for comp in profile.fit.components:
        if comp.kind != "llm_choice":
            continue
        choice = choices_raw.get(comp.id)
        if choice is None:  # unvollständige Antwort ist kein Beleg für "kein Hinweis"
            raise ThinkError(f"Kategorie {comp.id} fehlt in der Antwort")
        row = choice.get("row") if isinstance(choice, dict) else None
        if comp.row(str(row)) is None:
            raise ThinkError(f"Kategorie {comp.id}: unbekannte Zeile {row!r}")
        result.choices[comp.id] = {"row": row, "evidence": str(choice.get("evidence") or "")[:300]}
    valid = {d.id for d in profile.fit.deductions}
    for d in answer.get("deductions") or []:
        if not isinstance(d, dict) or d.get("id") not in valid:
            raise ThinkError(f"unbekannter Abzug {d!r}")
        if any(x["id"] == d["id"] for x in result.deductions):
            continue
        result.deductions.append({"id": d["id"], "evidence": str(d.get("evidence") or "")[:300]})
    est = answer.get("employees_estimate")
    result.employees_estimate = est if isinstance(est, int) and est > 0 else None
    return result
