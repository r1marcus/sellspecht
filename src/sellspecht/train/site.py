# SPDX-License-Identifier: AGPL-3.0-or-later
"""Website des Anbieters lesen: Startseite plus wenige Unterseiten (Leistungen, Produkte, Über uns, Impressum)."""

from urllib.parse import urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from sellspecht.enrich.website import html_to_text, meta_description
from sellspecht.http import FetchError, fetch

# je Gruppe höchstens eine Unterseite, Reihenfolge = Vorrang
LINK_GROUPS = (
    ("leistung", "service", "angebot", "dienstleistung"),
    ("produkt", "loesung", "lösung", "portfolio"),
    ("ueber-uns", "über uns", "uber-uns", "unternehmen", "about", "wir-sind", "firma"),
)
IMPRESSUM_WORDS = ("impressum", "imprint")
MAX_PAGE_CHARS = 6000
MIN_TOTAL_CHARS = 200


class TrainError(RuntimeError):
    """Profil-Entwurf nicht möglich (Website unlesbar, Modell liefert keinen gültigen Entwurf)."""


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def _links(html: str, base: str) -> list[tuple[str, str]]:
    out = []
    for a in HTMLParser(html).css("a[href]"):
        href = a.attributes.get("href") or ""
        try:
            url = urljoin(base, href).split("#")[0]
        except ValueError:
            continue
        if url.startswith("http") and _host(url) == _host(base):
            out.append((url, f"{urlparse(url).path} {(a.text() or '')}".lower()))
    return out


def pick_subpages(html: str, base: str) -> list[str]:
    links = _links(html, base)
    chosen: list[str] = []
    for words in (*LINK_GROUPS, IMPRESSUM_WORDS):
        for url, hay in links:
            if url not in chosen and url.rstrip("/") != base.rstrip("/") and any(w in hay for w in words):
                chosen.append(url)
                break
    return chosen


def read_site(url: str, fetcher=None) -> list[tuple[str, str]]:
    """Liefert [(url, text)], Startseite zuerst. Wirft TrainError, wenn nichts Brauchbares lesbar ist."""
    fetcher = fetcher or fetch
    if "://" not in url:
        url = f"https://{url}"
    parsed = urlparse(url)
    bases = [url if parsed.path else url + "/"]
    if parsed.hostname and not parsed.hostname.startswith("www."):
        bases.append(parsed._replace(netloc=f"www.{parsed.netloc}", path=parsed.path or "/").geturl())
    start, errors = None, []
    for base in bases:
        try:
            res = fetcher(base)
        except FetchError as e:
            errors.append(str(e))
            continue
        if res.status < 400:
            start = res
            break
        errors.append(f"{base}: HTTP {res.status}")
    if start is None:
        raise TrainError(f"Website nicht lesbar: {'; '.join(errors)[:300]}")

    desc = meta_description(start.text)
    first = html_to_text(start.text)
    pages = [(start.url, ((desc + "\n") if desc else "") + first[:MAX_PAGE_CHARS])]
    for sub in pick_subpages(start.text, start.url):
        try:
            res = fetcher(sub)
        except FetchError:
            continue
        if res.status < 400:
            pages.append((res.url, html_to_text(res.text)[:MAX_PAGE_CHARS]))
    if sum(len(t) for _, t in pages) < MIN_TOTAL_CHARS:
        raise TrainError("zu wenig Text auf der Website (reine JavaScript-Seite?)")
    return pages
