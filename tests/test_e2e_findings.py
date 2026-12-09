# SPDX-License-Identifier: AGPL-3.0-or-later
"""Befunde aus dem echten Lauf vom 09.12.2026."""
from pathlib import Path

from sellspecht.discovery.searxng_source import discover_searxng, hit_rejection
from sellspecht.profile.loader import load_profile
from sellspecht.signals.llm_match import search_term
from sellspecht.signals.search import SearchHit

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")


def test_rejects_foreign_cctld_non_latin_and_media():
    assert hit_rejection(SearchHit("https://volleyball.ru/", "Волейбол.ру", ""), "volleyball.ru", PROFILE)
    assert hit_rejection(SearchHit("https://jingyan.baidu.cn/x", "在 Word 文档中添加下划线", ""), "jingyan.baidu.cn", PROFILE)
    assert hit_rejection(SearchHit("https://www.zdf.de/x", "ZDFmediathek", ""), "zdf.de", PROFILE)
    assert hit_rejection(SearchHit("https://archive.org/", "Archive.org", ""), "archive.org", PROFILE)


def test_keeps_dach_and_generic_company_domains():
    for url, dom in (("https://pps-beispiel.de/", "pps-beispiel.de"), ("https://arku-beispiel.com/", "arku-beispiel.com"),
                     ("https://werk-beispiel.at/", "werk-beispiel.at"), ("https://werk-beispiel.ch/", "werk-beispiel.ch")):
        assert hit_rejection(SearchHit(url, "Beispiel Maschinenbau GmbH", ""), dom, PROFILE) is None


def test_discover_counts_rejected(store):
    class S:
        def search(self, q, **kw):
            return [SearchHit("https://volleyball.ru/", "Волейбол.ру", ""),
                    SearchHit("https://muster-maschinen.de/", "Muster Maschinen GmbH", "Sondermaschinenbau und Anlagenbau")]
    r = discover_searxng(store, S(), PROFILE, limit=10)
    assert r.counts["new"] == 1 and r.counts["blocked"] >= 1


def test_search_term_falls_back_to_domain_when_name_is_only_legal_form():
    assert search_term({"name": "GmbH", "domain": "strassenfugen.de"}) == "strassenfugen"
    assert search_term({"name": "Muster Maschinen GmbH", "domain": "x.de"}) == "Muster Maschinen"


def test_kein_unternehmen_deduction_always_available():
    assert "kein_unternehmen" in {d.id for d in PROFILE.fit.deductions}


def test_export_contains_contacts(store):
    from sellspecht.export import rows
    cid, _ = store.upsert_company("Muster GmbH", "muster.de", source="t")
    store.add_person(cid, "Max Muster", source="impressum", role="Geschäftsführer", salutation="Herr",
                     person_score=80, email="max@muster.de", email_status="found")
    store.update_company(cid, status="scored")
    store.save_score(cid, 80, 0, 40.0, {"fit_components": [], "intent_contributions": []}, "t")
    row = rows(store)[0]
    assert "Herr Max Muster (Geschäftsführer) max@muster.de" in row["ansprechpartner"]


def test_discovery_requires_query_term_in_hit():
    from sellspecht.discovery.searxng_source import off_topic
    q = "Sondermaschinenbau Kundendienst Baden-Württemberg"
    assert off_topic(SearchHit("https://support.microsoft.com/de-de/windows/x", "So erhalten Sie Hilfe in Windows",
                               "Hilfe und Support für Windows 11"), q)
    assert not off_topic(SearchHit("https://muster.de/", "Muster GmbH – Sondermaschinenbau", "Service weltweit"), q)
    assert not off_topic(SearchHit("https://muster.de/", "Muster GmbH", "Kundendienst in Baden-Württemberg"), q)


def test_ping_reports_degraded_engines():
    import httpx
    import respx

    from sellspecht.signals.search import SearchClient
    body = {"results": [{"url": "https://x.de", "title": "t", "content": ""}],
            "unresponsive_engines": [["google", "Suspended: access denied"], ["duckduckgo", "CAPTCHA"]]}
    with respx.mock:
        respx.get("http://s/search").mock(return_value=httpx.Response(200, json=body))
        ok, reason = SearchClient("http://s").ping()
    assert ok and "eingeschränkt" in reason and "google" in reason
