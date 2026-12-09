# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemeinsame Logik: Suchtreffer per Modell Signal-Codes zuordnen – mit Belegzwang im Code."""

import re
from datetime import UTC, datetime
from urllib.parse import urlparse

from sellspecht.llm.base import ThinkError, Thinker
from sellspecht.normalize import normalize_domain
from sellspecht.profile.model import Profile
from sellspecht.signals.base import Observation
from sellspecht.signals.search import SearchHit
from sellspecht.untrusted import PREAMBLE, fence_untrusted

SCHEMA = {
    "type": "object",
    "properties": {"matches": {"type": "array", "items": {"type": "object", "properties": {
        "code": {"type": "string"}, "evidence_index": {"type": "integer"}, "quote": {"type": "string"}},
        "required": ["code", "evidence_index", "quote"]}}},
    "required": ["matches"],
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def match_hits(thinker: Thinker, profile: Profile, company: dict, hits: list[SearchHit], codes: list[str],
               context: str) -> list[Observation]:
    codes = [c for c in codes if c in profile.signals]
    if not hits or not codes:
        return []
    listing = "\n".join(f"- {c}: {profile.signals[c].description}" for c in codes)
    material = "\n\n".join(f"[{i}] {h.title}\nURL: {h.url}\n{h.content}" for i, h in enumerate(hits))
    prompt = (
        f"{PREAMBLE}\n\nAufgabe: Prüfe {context} zur Firma „{company['name']}“ ({company.get('domain') or '–'}). "
        f"Ordne nur Treffer zu, die eindeutig diese Firma betreffen, und nur diesen Signal-Codes:\n{listing}\n\n"
        "Für jede Zuordnung: code, evidence_index (Nummer des Treffers) und quote (wörtliches Zitat aus dem Treffer, "
        "das die Zuordnung belegt). Keine Zuordnung, wenn unsicher. Leere Liste ist erlaubt.\n\n"
        + fence_untrusted(material, "suchtreffer"))
    try:
        answer = thinker.think(prompt, SCHEMA)
    except ThinkError:
        raise
    domain = normalize_domain(company.get("domain"))
    result: list[Observation] = []
    seen: set[str] = set()
    for m in answer.get("matches") or []:
        if not isinstance(m, dict):
            continue
        code, idx, quote = m.get("code"), m.get("evidence_index"), str(m.get("quote") or "")
        if code not in codes or code in seen or not isinstance(idx, int) or not 0 <= idx < len(hits):
            continue
        hit = hits[idx]
        if len(_norm(quote)) < 8 or _norm(quote) not in _norm(f"{hit.title} {hit.content}"):
            continue
        hit_domain = normalize_domain(urlparse(hit.url).hostname)
        confidence = 0.8 if domain and hit_domain and (hit_domain == domain or hit_domain.endswith("." + domain)) else 0.5
        result.append(Observation(code, quote[:500], confidence, hit.url, hit.published or datetime.now(UTC)))
        seen.add(code)
    return result


_LEGAL = re.compile(r"\b(GmbH\s*&\s*Co\.?\s*KG|GmbH|AG|KG|SE|e\.\s?K\.?|UG\s*\(haftungsbeschränkt\)|UG|OHG|GbR|mbH|Co\.)",
                    re.IGNORECASE)


def name_core(name: str) -> str:
    """Firmenname ohne Rechtsform – für Suchanfragen und den Relevanzfilter."""
    core = _LEGAL.sub(" ", name)
    return re.sub(r"\s+", " ", re.sub(r"[,&|]", " ", core)).strip()


def search_term(company: dict) -> str:
    """Suchbegriff für eine Firma: Namenskern, sonst der Domainname (wenn der Name nur eine Rechtsform ist)."""
    core = name_core(company.get("name") or "")
    if len(core) >= 3:
        return core
    domain = normalize_domain(company.get("domain")) or ""
    return domain.split(".")[0] if domain else core


def is_relevant(hit: SearchHit, company: dict) -> bool:
    """Nur Treffer, die erkennbar diese Firma betreffen: eigene Domain oder alle Namensbestandteile im Text."""
    domain = normalize_domain(company.get("domain"))
    hit_domain = normalize_domain(urlparse(hit.url).hostname)
    if domain and hit_domain and (hit_domain == domain or hit_domain.endswith("." + domain)):
        return True
    tokens = [t for t in _norm(name_core(company["name"])).split() if len(t) >= 3]
    haystack = _norm(f"{hit.title} {hit.content} {hit.url}")
    return bool(tokens) and all(t in haystack for t in tokens)
