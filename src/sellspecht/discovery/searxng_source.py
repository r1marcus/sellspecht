# SPDX-License-Identifier: AGPL-3.0-or-later
"""Firmen über die Websuche finden."""

import re
from functools import lru_cache
from pathlib import Path

from sellspecht.db.store import Store
from sellspecht.normalize import normalize_domain
from sellspecht.profile.model import Profile
from sellspecht.runs import PhaseResult

_LEGAL = re.compile(r"\b(GmbH|AG|KG|SE|e\.K\.|UG|OHG|GbR|Inc\.?|Ltd\.?)\b")
_SEP = re.compile(r"\s+[|–—·:\-]\s+")


@lru_cache
def blocklist() -> frozenset[str]:
    lines = (Path(__file__).parent / "blocklist.txt").read_text().splitlines()
    return frozenset(ln.strip() for ln in lines if ln.strip() and not ln.startswith("#"))


def is_blocked(domain: str) -> bool:
    return any(domain == b or domain.endswith("." + b) for b in blocklist())


_GENERIC_TLDS = frozenset({"com", "net", "org", "eu", "info", "biz", "gmbh", "de", "at", "ch", "io", "tech",
                           "industries", "group", "company", "online", "systems", "solutions", "engineering"})
_LATIN = re.compile(r"[A-Za-zÀ-ɏ]")
_NON_LATIN = re.compile(r"[Ѐ-ӿ一-鿿぀-ヿ가-힯؀-ۿ֐-׿]")


def _target_tlds(profile: Profile) -> set[str]:
    countries = {c.lower() for comp in profile.fit.components if comp.kind == "region"
                 for row in comp.rows for c in (row.countries or []) if c != "*"}
    return countries | {c for c in ("de", "at", "ch") if not countries}


def hit_rejection(hit, domain: str, profile: Profile) -> str | None:
    """Warum ein Suchtreffer keine Zielfirma ist – oder None. Ohne Modell, billig."""
    if is_blocked(domain):
        return "blocklist"
    tld = domain.rsplit(".", 1)[-1]
    if len(tld) == 2 and tld not in _target_tlds(profile) and tld not in _GENERIC_TLDS:
        return f"Länderdomain .{tld} außerhalb der Zielregion"
    title = hit.title or ""
    if len(_NON_LATIN.findall(title)) > len(_LATIN.findall(title)):
        return "fremde Schrift"
    return None


_UMLAUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _fold(text: str) -> str:
    return text.lower().translate(_UMLAUT)


def off_topic(hit, query: str) -> bool:
    """Treffer enthält keinen der tragenden Suchbegriffe (≥ 5 Zeichen) – z. B. wenn eine Engine die Anfrage
    umdeutet („Kundendienst“ → Windows-Hilfe)."""
    terms = [t for t in re.split(r"[^\wäöüß]+", _fold(query)) if len(t) >= 5]
    if not terms:
        return False
    haystack = _fold(f"{hit.title} {hit.content} {hit.url}")
    return not any(t in haystack for t in terms)


def clean_title(title: str, domain: str) -> str:
    parts = [p.strip() for p in _SEP.split(title) if p.strip()]
    for part in parts:
        if _LEGAL.search(part):
            return part
    return parts[-1] if parts else domain


def discover_searxng(store: Store, search, profile: Profile, limit: int = 50) -> PhaseResult:
    new = duplicate = blocked = 0
    errors = []
    for query in profile.discovery.queries:
        try:
            hits = search.search(query, max_results=20)
        except Exception as e:
            errors.append(f"{query!r}: {e}")
            continue
        for hit in hits:
            domain = normalize_domain(hit.url)
            if not domain or hit_rejection(hit, domain, profile) or off_topic(hit, query):
                blocked += 1
                continue
            _, created = store.upsert_company(clean_title(hit.title, domain), domain, source="searxng")
            if created:
                new += 1
                if new >= limit:
                    break
            else:
                duplicate += 1
        if new >= limit:
            break
    status = "red" if errors else "ok"
    return PhaseResult("work", "discover", status, "; ".join(errors),
                       {"new": new, "duplicate": duplicate, "blocked": blocked})
