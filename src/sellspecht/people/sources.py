# SPDX-License-Identifier: AGPL-3.0-or-later
"""Quellen für die Personensuche: Team-/Kontaktseiten der Firmenwebsite und Websuche."""

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from sellspecht.enrich.website import _impressum_links, html_to_text
from sellspecht.http import FetchError, fetch
from sellspecht.normalize import normalize_domain, normalize_email
from sellspecht.people.extract import Source
from sellspecht.signals.llm_match import is_relevant, name_core
from sellspecht.signals.search import SearchHit

MAX_SITE_PAGES = 5
MAX_HITS = 15
GUESSED_PATHS = ("/team", "/ansprechpartner", "/kontakt", "/ueber-uns", "/management", "/unternehmen/team",
                 "/impressum")
_TEAM_WORDS = re.compile(
    r"(team|ansprechpartner|kontakt|management|gesch(ä|ae)ftsf(ü|ue)hrung|f(ü|ue)hrung|ueber-uns|über uns|"
    r"unternehmen|mitarbeiter|about|contact|people|ansprechperson)", re.IGNORECASE)
_PRIORITY = ("ansprechpartner", "team", "management", "geschäftsführung", "geschaeftsfuehrung", "führung",
             "kontakt")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_ASSET_TLD = {"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js"}


@dataclass
class SiteResult:
    sources: list[Source] = field(default_factory=list)
    emails: list[tuple[str, str]] = field(default_factory=list)  # (Adresse, URL der Seite)
    reachable: bool = False
    error: str = ""


def _team_links(html: str, base: str) -> list[str]:
    tree = HTMLParser(html)
    host = urlparse(base).hostname
    scored: list[tuple[int, str]] = []
    for a in tree.css("a[href]"):
        href, label = a.attributes.get("href") or "", (a.text() or "")
        if "impressum" in href.lower() or "datenschutz" in href.lower() or href.startswith(("mailto:", "tel:", "#")):
            continue
        if not (_TEAM_WORDS.search(label) or _TEAM_WORDS.search(href)):
            continue
        try:
            url = urljoin(base, href).split("#")[0]
            if urlparse(url).hostname != host:
                continue
        except ValueError:
            continue
        low = f"{label} {href}".lower()
        rank = next((i for i, w in enumerate(_PRIORITY) if w in low), len(_PRIORITY))
        scored.append((rank, url))
    out: list[str] = []
    for _rank, url in sorted(scored, key=lambda x: x[0]):
        if url not in out:
            out.append(url)
    return out


def _emails(raw_html: str, url: str, domain: str) -> list[tuple[str, str]]:
    found = []
    for m in _EMAIL.findall(raw_html):
        email = normalize_email(m)
        if not email or email.rsplit(".", 1)[-1] in _ASSET_TLD:
            continue
        host = email.split("@", 1)[1]
        if host == domain or host.endswith("." + domain):
            found.append((email, url))
    return found


def collect_site(company: dict, fetcher=fetch) -> SiteResult:
    """Startseite, Team-/Kontakt-/Impressum-Seiten derselben Domain lesen. Geratene Pfade dürfen 404 sein."""
    res = SiteResult()
    domain = company.get("domain")
    if not domain:
        res.error = "keine Website"
        return res
    start, errors = None, []
    for base in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        try:
            r = fetcher(base)
        except FetchError as e:
            errors.append(str(e))
            continue
        if r.status < 400:
            start = r
            break
        errors.append(f"{base}: HTTP {r.status}")
    if start is None:
        res.error = "Website nicht erreichbar: " + ("; ".join(errors)[:300] or "?")
        return res
    res.reachable = True
    pages = [(start.url, "website", start.text)]
    team = _team_links(start.text, start.url) + [urljoin(start.url, p) for p in GUESSED_PATHS[:-1]]
    imp = _impressum_links(start.text, start.url) + [urljoin(start.url, GUESSED_PATHS[-1])]
    seen = {start.url}
    plan = [(u, "website") for u in dict.fromkeys(team)][:MAX_SITE_PAGES - 1 - 1] + \
           [(u, "impressum") for u in dict.fromkeys(imp)][:2]
    for url, kind in plan:
        if url in seen or len(pages) >= MAX_SITE_PAGES:
            continue
        seen.add(url)
        try:
            r = fetcher(url)
        except FetchError:
            continue
        if r.status < 400:
            if kind == "impressum" and any(k == "impressum" for _u, k, _t in pages):
                continue
            pages.append((r.url, kind, r.text))
    for i, (url, kind, html) in enumerate(pages):
        res.sources.append(Source(i, url, kind, html_to_text(html), title=""))
        res.emails += _emails(html, url, normalize_domain(domain) or domain)
    return res


def build_queries(company: dict, profile) -> list[str]:
    """Einfache Abfragen ohne Operatoren: Metasuchmaschinen ignorieren Anführungszeichen, OR und site:."""
    core = name_core(company["name"])
    queries = [f"{core} Geschäftsführer"]
    for persona in sorted(profile.personas.roles, key=lambda p: -p.points)[:3]:
        kw = next((k for k in persona.keywords if k.lower() != "geschäftsführer"), None)
        if kw:
            queries.append(f"{core} {kw} LinkedIn")
    return list(dict.fromkeys(queries))


def collect_search(company: dict, profile, search) -> list[Source]:
    """Wirft bei Suchausfall (Aufrufer meldet rot). Nur Treffer, die erkennbar diese Firma betreffen."""
    hits: dict[str, SearchHit] = {}
    for query in build_queries(company, profile):
        for hit in search.search(query, max_results=10):
            if hit.url not in hits and is_relevant(hit, company):
                hits[hit.url] = hit
    return [Source(i, h.url, "search", h.content, title=h.title) for i, h in enumerate(list(hits.values())[:MAX_HITS])]
