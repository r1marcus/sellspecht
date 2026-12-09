# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signal-Modul News: womit beschäftigt sich die Firma gerade öffentlich?"""

from sellspecht.signals.llm_match import is_relevant, match_hits, search_term


class NewsModule:
    name = "news"
    cost_per_company = 0.0

    def __init__(self, search, thinker, profile):
        self.search, self.thinker, self.profile = search, thinker, profile
        self.codes = {c for c in profile.signals
                      if c.startswith("news_") or c in {"ki_initiative", "stellenabbau", "insolvenz", "wachstum"}}

    def collect(self, company: dict):
        hits = self.search.search(search_term(company), categories="news", max_results=12)
        relevant = [h for h in hits if is_relevant(h, company)][:10]
        return match_hits(self.thinker, self.profile, company, relevant, sorted(self.codes), "Nachrichten")
