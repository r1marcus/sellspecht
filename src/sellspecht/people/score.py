# SPDX-License-Identifier: AGPL-3.0-or-later
"""Personen-Score: deterministisch aus Persona-Treffer (Titel, Entscheidungsebene) und Belegqualität."""

from sellspecht.profile.model import Profile
from sellspecht.profile.personas import PersonaSpec

LEVEL_BONUS = {"gf": 10, "bereichsleitung": 5, "fach": 0, "unbekannt": 0}
# Belegart -> Bonus: Impressum ist rechtlich verbindlich, Websuche am schwächsten.
EVIDENCE_BONUS = {"impressum": 10, "website": 8, "linkedin": 4, "search": 0}
MULTI_SOURCE_BONUS = 5


def match_persona(profile: Profile, role: str | None) -> tuple[PersonaSpec | None, bool]:
    """(Persona mit den meisten Punkten, die zur Rolle passt; ausgeschlossen?). Ausschluss schlägt Treffer."""
    if not role:
        return None, False
    low = role.lower()
    if any(k.lower() in low for k in profile.personas.exclude_keywords):
        return None, True
    best = None
    for persona in profile.personas.roles:
        if any(k.lower() in low for k in persona.keywords) and (best is None or persona.points > best.points):
            best = persona
    return best, False


def score_person(persona: PersonaSpec | None, evidence: set[str]) -> int:
    if persona is None:
        return 0
    quality = max((EVIDENCE_BONUS.get(k, 0) for k in evidence), default=0)
    multi = MULTI_SOURCE_BONUS if len(evidence) >= 2 else 0
    return max(0, min(100, persona.points + LEVEL_BONUS.get(persona.decision_level, 0) + quality + multi))
