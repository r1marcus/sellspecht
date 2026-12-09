# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

from sellspecht.discovery.csv_import import import_csv
from sellspecht.discovery.searxng_source import discover_searxng
from sellspecht.discovery.stock import needs_discovery, stock_days
from sellspecht.profile.loader import load_profile
from sellspecht.signals.search import SearchHit

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")


class FakeSearch:
    def __init__(self, hits):
        self.hits = hits

    def search(self, query, **kw):
        return list(self.hits)


def test_blocklist_and_duplicates(store):
    hits = [SearchHit("https://de.wikipedia.org/wiki/Maschinenbau", "Maschinenbau – Wikipedia", ""),
            SearchHit("https://www.kununu.com/de/firma", "Firma Bewertungen", ""),
            SearchHit("https://www.beispiel-mb.de/service/", "Service | Beispiel Maschinenbau GmbH", "")]
    res = discover_searxng(store, FakeSearch(hits), PROFILE, limit=50)
    # 3 Queries liefern dieselben Treffer: Query 1 (Sondermaschinenbau/Kundendienst) passt nicht → aussortiert,
    # Query 2 und 3 enthalten „Maschinenbau“ → 1 neu, 1 Dublette
    assert res.counts["new"] == 1 and res.counts["duplicate"] == 1
    companies = store.list_companies()
    assert [c["domain"] for c in companies] == ["beispiel-mb.de"]
    assert companies[0]["name"] == "Beispiel Maschinenbau GmbH"


def test_csv_semicolon_bom(store, tmp_path):
    p = tmp_path / "liste.csv"
    p.write_text("﻿Firma;Website;PLZ;Ort\nMusterbau GmbH;musterbau.de;78048;VS\n;;;\nOhne Web AG;;80331;München\n",
                 encoding="utf-8")
    res = import_csv(store, p)
    assert res.counts == {"new": 2, "duplicate": 0, "skipped": 1}
    c = [x for x in store.list_companies() if x["domain"] == "musterbau.de"][0]
    assert c["postal_code"] == "78048" and c["city"] == "VS" and c["source"] == "csv"


def test_needs_discovery(store):
    assert needs_discovery(store, PROFILE) is True
    for i in range(10):
        cid, _ = store.upsert_company(f"F{i}", f"f{i}.de", source="t")
        store.save_score(cid, 60, 0, 30.0, {}, "v")
        store.update_company(cid, status="scored")
    # quota 50/Woche -> 7,14 pro Tag -> 10 Firmen = 1,4 Tage < 5
    assert round(stock_days(store, PROFILE), 1) == 1.4
    assert needs_discovery(store, PROFILE) is True
    small = PROFILE.model_copy(deep=True)
    small.discovery.weekly_quota = 7
    assert needs_discovery(store, small) is False
