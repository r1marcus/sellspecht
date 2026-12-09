# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signal-Modul Stellenanzeigen: wer sucht gerade wen?

Metasuchmaschinen ignorieren Operatoren wie Anführungszeichen, OR oder site:. Darum: schlichte Abfrage,
Treffer streng auf die Firma filtern und die eigene Karriereseite direkt lesen.
"""

import re
from urllib.parse import urlparse

from sellspecht.enrich.website import html_to_text
from sellspecht.http import FetchError, fetch
from sellspecht.normalize import normalize_domain
from sellspecht.signals.llm_match import is_relevant, match_hits, search_term
from sellspecht.signals.search import SearchHit

_CAREER = re.compile(r"(karriere|jobs?|stellen|career|vacanc|bewerb)", re.IGNORECASE)


class JobsModule:
    name = "jobs"
    cost_per_company = 0.0

    def __init__(self, search, thinker, profile, fetcher=fetch):
        self.search, self.thinker, self.profile, self.fetcher = search, thinker, profile, fetcher
        self.codes = {c for c in profile.signals if c.startswith("stelle_") or c == "stellenabbau"}

    def _career_page(self, hits: list[SearchHit], company: dict) -> SearchHit | None:
        domain = normalize_domain(company.get("domain"))
        for hit in hits:
            hit_domain = normalize_domain(urlparse(hit.url).hostname)
            if domain and hit_domain == domain and _CAREER.search(urlparse(hit.url).path):
                try:
                    res = self.fetcher(hit.url)
                except FetchError:
                    return None
                if res.status < 400:
                    return SearchHit(res.url, f"Karriereseite {company['name']}", html_to_text(res.text)[:6000])
        return None

    def collect(self, company: dict):
        hits = self.search.search(f"{search_term(company)} Stellenangebote", max_results=10)
        relevant = [h for h in hits if is_relevant(h, company)]
        career = self._career_page(relevant, company)
        if career:
            relevant = [career] + [h for h in relevant if h.url != career.url]
        unique = list({h.url: h for h in relevant}.values())[:8]
        return match_hits(self.thinker, self.profile, company, unique, sorted(self.codes), "Stellenanzeigen")
