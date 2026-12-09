# SPDX-License-Identifier: AGPL-3.0-or-later
"""Website und Impressum einer Firma lesen – ohne Modell."""

import re
from urllib.parse import urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from sellspecht.db.store import Store, now
from sellspecht.enrich.impressum import parse_impressum
from sellspecht.http import FetchError, fetch
from sellspecht.runs import PhaseResult

IMPRESSUM_PATHS = ("/impressum", "/impressum.html", "/impressum/", "/de/impressum", "/kontakt", "/imprint",
                   "/ueber-uns", "/unternehmen")
MAX_TEXT = 15_000
MIN_TEXT = 200


def html_to_text(html: str) -> str:
    tree = HTMLParser(html)
    for tag in tree.css("script, style, noscript, svg, template, iframe"):
        tag.decompose()
    body = tree.body or tree.root
    text = body.text(separator="\n") if body else ""
    lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def meta_description(html: str) -> str | None:
    tree = HTMLParser(html)
    for sel in ('meta[name="description"]', 'meta[property="og:description"]'):
        node = tree.css_first(sel)
        if node and node.attributes.get("content"):
            return node.attributes["content"].strip()
    return None


def _impressum_links(html: str, base: str) -> list[str]:
    tree = HTMLParser(html)
    host = urlparse(base).hostname
    links = []
    for a in tree.css("a[href]"):
        href, label = a.attributes.get("href") or "", (a.text() or "").lower()
        if "impressum" in label or "imprint" in label or "impressum" in href.lower():
            try:
                url = urljoin(base, href)
                same_host = urlparse(url).hostname == host
            except ValueError:  # kaputte Links auf fremden Seiten dürfen nichts abbrechen
                continue
            if same_host and url not in links:
                links.append(url)
    return links


def _split_name(full: str) -> tuple[str | None, str | None]:
    parts = [p for p in full.split() if not p.endswith(".")]
    if len(parts) < 2:
        return None, None
    return parts[0], parts[-1]


def enrich_company(store: Store, company_id: str, fetcher=fetch) -> PhaseResult:
    company = store.get_company(company_id)
    if not company.get("domain"):
        store.mark_failure(company_id, "enrich", "keine Website", retry_hours=24 * 30)
        return PhaseResult("work", "enrich", "red", f"{company['name']}: keine Website")
    start = None
    errors = []
    for base in (f"https://{company['domain']}/", f"https://www.{company['domain']}/", f"http://{company['domain']}/"):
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
        reason = "; ".join(errors)[:500] or "nicht erreichbar"
        store.mark_failure(company_id, "enrich", reason)
        return PhaseResult("work", "enrich", "red", f"{company['name']}: {reason}")

    texts = [html_to_text(start.text)]
    impressum_text = ""
    candidates = _impressum_links(start.text, start.url) + [urljoin(start.url, p) for p in IMPRESSUM_PATHS]
    for url in dict.fromkeys(candidates):
        try:
            res = fetcher(url)
        except FetchError:
            continue
        if res.status < 400:
            impressum_text = html_to_text(res.text)
            texts.append(impressum_text)
            break

    page_text = "\n\n".join(texts)[:MAX_TEXT]
    if len(texts[0]) < MIN_TEXT and len(impressum_text) < MIN_TEXT:
        store.mark_failure(company_id, "enrich", "zu wenig Text (JS-Seite?)", retry_hours=24 * 7)
        return PhaseResult("work", "enrich", "red", f"{company['name']}: zu wenig Text")

    imp = parse_impressum(impressum_text or page_text)
    description = meta_description(start.text) or texts[0][:300]
    fields = {"description": description, "page_text": page_text, "status": "enriched", "enriched_at": now(),
              "last_checked_at": now(), **store.clear_failure(company_id)}
    for key in ("legal_form", "register_court", "register_number", "street", "postal_code", "city", "country"):
        value = getattr(imp, key)
        if value and not company.get(key):
            fields[key] = value
    if imp.company_name and company.get("source") == "searxng":
        fields["name"] = imp.company_name  # Suchtitel sind oft keine Firmennamen
    store.update_company(company_id, **fields)
    suppressed = store.is_suppressed(domain=company["domain"])
    for name in ([] if suppressed else imp.managing_directors):
        first, last = _split_name(name)
        store.add_person(company_id, full_name=name, first_name=first, last_name=last, role="Geschäftsführer",
                         salutation=imp.salutations.get(name), source="impressum")
    return PhaseResult("work", "enrich", "ok", company["name"],
                       {"people": len(imp.managing_directors), "chars": len(page_text)})
