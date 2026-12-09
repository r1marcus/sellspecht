# SPDX-License-Identifier: AGPL-3.0-or-later
"""Namen und Rollen aus Fremdtext holen. Das Modell liest, der Code prüft: ohne wörtlichen Beleg keine Person."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from sellspecht.llm.base import ThinkError, Thinker
from sellspecht.normalize import normalize_domain, normalize_email, normalize_linkedin
from sellspecht.people.names import fold, name_key, split_name
from sellspecht.signals.llm_match import is_relevant, name_core
from sellspecht.signals.search import SearchHit
from sellspecht.untrusted import PREAMBLE, fence_untrusted

SCHEMA = {
    "type": "object",
    "properties": {"people": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "role": {"type": "string"}, "evidence_index": {"type": "integer"},
        "quote": {"type": "string"}, "email": {"type": "string"}},
        "required": ["name", "evidence_index", "quote"]}}},
    "required": ["people"],
}

_NAME_OK = re.compile(r"^[A-Za-zÄÖÜäöüßÀ-ÿ.'\-]+$")
PER_SOURCE_CHARS = 4500


@dataclass
class Source:
    index: int
    url: str
    kind: str  # impressum | website | search
    text: str
    title: str = ""


@dataclass
class Candidate:
    name: str
    role: str | None
    salutation: str | None
    linkedin_url: str | None
    quote: str
    url: str
    kind: str  # Belegart: impressum | website | linkedin | search
    emails: list[str] = field(default_factory=list)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _valid_name(name: str) -> bool:
    tokens = name.split()
    first, last = split_name(name)
    return (first is not None and last is not None and len(tokens) <= 5
            and all(_NAME_OK.match(tok) for tok in tokens))


def salutation_from_text(text: str, name: str) -> str | None:
    """Herr/Frau nur, wenn der Text sie unmittelbar vor dem Namen (oder Nachnamen) nennt – nie vom Modell."""
    first, last = split_name(name)
    if not first or not last:
        return None
    title = r"(?:(?:Dr|Prof)\.?\s*(?:-?Ing\.?)?\s+|Dipl\.-\w+\.?\s+)*"
    pattern = re.compile(rf"\b(Herrn?|Frau)\s+{title}(?:{re.escape(first)}\s+)?(?:\w+\s+)?{re.escape(last)}\b")
    found = {("Herr" if m.group(1).startswith("Herr") else "Frau") for m in pattern.finditer(text)}
    return found.pop() if len(found) == 1 else None


def _linkedin_ok(hit_text: str, name: str, company: dict) -> bool:
    first, last = split_name(name)
    folded = fold(hit_text)
    tokens = [t for t in fold(name_core(company["name"])).split() if len(t) >= 3]
    return bool(first and last and fold(first) in folded and fold(last) in folded
                and tokens and all(t in folded for t in tokens))


def extract_people(thinker: Thinker, company: dict, sources: list[Source], label: str) -> list[Candidate]:
    """Eine Modellanfrage über alle Quellen. Wirft ThinkError, wenn das Modell ausfällt."""
    if not sources:
        return []
    material = "\n\n".join(
        f"[{s.index}] {s.title}\nURL: {s.url}\n{s.text[:PER_SOURCE_CHARS]}" for s in sources)
    prompt = (
        f"{PREAMBLE}\n\nAufgabe: Finde in den Texten Personen, die bei der Firma „{company['name']}“ "
        f"({company.get('domain') or '–'}) arbeiten, mit ihrer Rolle. Nur Personen mit vollem Vor- und Nachnamen, "
        "die eindeutig zu dieser Firma gehören. Für jede Person: name, role (Titel wie im Text), "
        "evidence_index (Nummer der Quelle), quote (wörtlicher Auszug aus der Quelle, der Namen und Rolle enthält; "
        "höchstens drei Zeilen) und optional email (nur wenn sie im quote steht). Nichts erfinden, nichts ergänzen. "
        "Leere Liste ist erlaubt.\n\n" + fence_untrusted(material, label))
    try:
        answer = thinker.think(prompt, SCHEMA)
    except ThinkError:
        raise
    out: list[Candidate] = []
    seen: set[str] = set()
    for m in answer.get("people") or []:
        if not isinstance(m, dict):
            continue
        name, idx, quote = str(m.get("name") or "").strip(), m.get("evidence_index"), str(m.get("quote") or "")
        if not isinstance(idx, int) or isinstance(idx, bool):
            continue
        source = next((s for s in sources if s.index == idx), None)
        if source is None or not _valid_name(name):
            continue
        full_text = f"{source.title}\n{source.text}"
        if len(_norm(quote)) < 8 or _norm(quote) not in _norm(full_text) or _norm(name) not in _norm(quote):
            continue
        key = name_key(name)
        if key in seen:
            continue
        role = str(m.get("role") or "").strip() or None
        if role and _norm(role) not in _norm(quote):
            role = None
        linkedin, kind = None, source.kind
        if source.kind == "search":
            hit = SearchHit(source.url, source.title, source.text)
            if not is_relevant(hit, company):
                continue  # Firma nicht erkennbar im Treffer → verwerfen
            li = normalize_linkedin(source.url)
            if li and li.startswith("linkedin.com/in/") and _linkedin_ok(full_text, name, company):
                linkedin, kind = li, "linkedin"
        email = normalize_email(str(m.get("email") or ""))
        emails = [email] if email and email in _norm(quote) else []
        seen.add(key)
        out.append(Candidate(name, role, salutation_from_text(full_text, name), linkedin, quote.strip(),
                             source.url, kind, emails))
    return out


def domain_of(url: str) -> str | None:
    return normalize_domain(urlparse(url).hostname)
