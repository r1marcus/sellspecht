# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import httpx
import pytest
import respx

from sellspecht.llm.base import ThinkError
from sellspecht.llm.fake import FakeThinker
from sellspecht.http import fetch
from sellspecht.people import repo
from sellspecht.people.find import find_people
from sellspecht.profile.loader import load_profile
from sellspecht.signals.search import SearchHit

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")

HOME = ("<html><body><nav><a href='/team'>Team</a><a href='/impressum'>Impressum</a>"
        "<a href='https://fremd.example/team'>Team extern</a></nav><p>" + "Wir bauen Sondermaschinen. " * 20 +
        "</p></body></html>")
TEAM = ("<html><body><h1>Ansprechpartner</h1><p>Herr Dr. Jörg Müller<br>Leiter Service<br>"
        "<a href='mailto:j.mueller@muster-mb.de'>j.mueller@muster-mb.de</a></p>"
        "<p>Lisa Lern<br>Azubi Service</p></body></html>")
IMPRESSUM = "<html><body><p>Muster Maschinenbau GmbH, Geschäftsführer: Max Muster</p></body></html>"

COMPANY = ("Muster Maschinenbau GmbH", "muster-mb.de")


class FakeSearch:
    def __init__(self, hits=(), error=None):
        self.hits, self.error, self.queries = list(hits), error, []

    def search(self, query, **kw):
        self.queries.append(query)
        if self.error:
            raise self.error
        return list(self.hits)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["93.184.216.34"])


def _company(store, fit=80):
    cid, _ = store.upsert_company(*COMPANY, source="t")
    store.update_company(cid, status="scored")
    store.save_score(cid, fit, 0, float(fit), {}, "v")
    return cid


def _thinker(site=None, search=None):
    def respond(prompt):
        if 'label="webseiten"' in prompt:
            return {"people": site or []}
        return {"people": search or []}
    return FakeThinker(default=respond)


def _mock_site():
    respx.get("https://muster-mb.de/").mock(return_value=httpx.Response(200, html=HOME))
    respx.get("https://muster-mb.de/team").mock(return_value=httpx.Response(200, html=TEAM))
    respx.get("https://muster-mb.de/impressum").mock(return_value=httpx.Response(200, html=IMPRESSUM))
    respx.get(url__regex=r".*").mock(return_value=httpx.Response(404))


JOERG = {"name": "Jörg Müller", "role": "Leiter Service", "evidence_index": 1,
         "quote": "Herr Dr. Jörg Müller Leiter Service j.mueller@muster-mb.de", "email": "j.mueller@muster-mb.de"}


def _run(store, cid, thinker, search):
    return find_people(store, thinker, search, PROFILE, cid, fetcher=fetch)


@respx.mock
def test_team_page_person_found_scored_and_evidence(store):
    _mock_site()
    cid = _company(store)
    res = _run(store, cid, _thinker(site=[
        {"name": "Jörg Müller", "role": "Leiter Service", "evidence_index": 1,
         "quote": "Herr Dr. Jörg Müller Leiter Service"}]), FakeSearch())
    assert res.status == "ok", res.reason
    people = store.people_for(cid)
    p = next(x for x in people if x["full_name"] == "Jörg Müller")
    assert p["persona"] == "service_leitung" and p["person_score"] >= 80 and p["salutation"] == "Herr"
    assert p["source"] == "website"
    c = store.get_company(cid)
    assert c["people_checked_at"] is not None
    emails = [e["quote"] for e in repo.evidence_for(store, cid) if e["kind"] == "email"]
    assert "j.mueller@muster-mb.de" in emails


@respx.mock
def test_azubi_and_unmatched_roles_not_created(store):
    _mock_site()
    cid = _company(store)
    res = _run(store, cid, _thinker(site=[
        {"name": "Lisa Lern", "role": "Azubi Service", "evidence_index": 1, "quote": "Lisa Lern Azubi Service"},
        {"name": "Ute Buch", "role": "Buchhalterin", "evidence_index": 1, "quote": "Ute Buch Buchhalterin"}]),
        FakeSearch())
    assert res.status == "ok"
    assert [p["full_name"] for p in store.people_for(cid)] == []


@respx.mock
def test_impressum_person_scored_without_search(store):
    _mock_site()
    cid = _company(store)
    store.add_person(cid, "Max Muster", source="impressum", role="Geschäftsführer")
    _run(store, cid, _thinker(), FakeSearch())
    p = store.people_for(cid)[0]
    assert p["persona"] == "geschaeftsfuehrung" and p["person_score"] >= 80


@respx.mock
def test_search_queries_simple_and_linkedin_adopted(store):
    _mock_site()
    cid = _company(store)
    hit = SearchHit("https://de.linkedin.com/in/anna-beispiel-9",
                    "Anna Beispiel - Leiterin Service - Muster Maschinenbau | LinkedIn",
                    "Leiterin Service bei Muster Maschinenbau GmbH in Ulm")
    search = FakeSearch([hit])
    res = _run(store, cid, _thinker(search=[
        {"name": "Anna Beispiel", "role": "Leiterin Service", "evidence_index": 0,
         "quote": "Anna Beispiel - Leiterin Service - Muster Maschinenbau"}]), search)
    assert res.status == "ok", res.reason
    assert search.queries[0] == "Muster Maschinenbau Geschäftsführer"
    assert any("LinkedIn" in q for q in search.queries)
    assert all('"' not in q and "site:" not in q and " OR " not in q for q in search.queries)
    p = next(x for x in store.people_for(cid) if x["full_name"] == "Anna Beispiel")
    assert p["linkedin_url"] == "linkedin.com/in/anna-beispiel-9" and p["source"] == "linkedin"


@respx.mock
def test_suppressed_linkedin_and_domain(store):
    _mock_site()
    cid = _company(store)
    store.add_suppression("linkedin", "linkedin.com/in/anna-beispiel-9")
    hit = SearchHit("https://www.linkedin.com/in/anna-beispiel-9", "Anna Beispiel - Leiterin Service - Muster "
                    "Maschinenbau | LinkedIn", "Muster Maschinenbau")
    res = _run(store, cid, _thinker(search=[
        {"name": "Anna Beispiel", "role": "Leiterin Service", "evidence_index": 0,
         "quote": "Anna Beispiel - Leiterin Service"}]), FakeSearch([hit]))
    assert store.people_for(cid) == [] and res.counts["suppressed"] == 1


@respx.mock
def test_search_down_is_red_with_retry_and_people_still_saved(store):
    _mock_site()
    cid = _company(store)
    res = _run(store, cid, _thinker(site=[JOERG]), FakeSearch(error=httpx.ConnectError("aus")))
    assert res.status == "red" and "Suche" in res.reason
    c = store.get_company(cid)
    assert c["people_checked_at"] is None and c["failure_count"] == 1 and c["retry_after"] is not None
    assert any(p["full_name"] == "Jörg Müller" for p in store.people_for(cid))


@respx.mock
def test_partial_result_accepted_after_three_attempts_but_red(store):
    _mock_site()
    cid = _company(store)
    store.update_company(cid, failure_count=2)
    res = _run(store, cid, _thinker(), FakeSearch(error=httpx.ConnectError("aus")))
    assert res.status == "red" and "Teilergebnis" in res.reason
    assert store.get_company(cid)["people_checked_at"] is not None


@respx.mock
def test_website_unreachable_and_search_down_no_acceptance(store):
    respx.get(url__regex=r".*").mock(side_effect=httpx.ConnectError("aus"))
    cid = _company(store)
    store.update_company(cid, failure_count=2)
    res = _run(store, cid, _thinker(), FakeSearch(error=httpx.ConnectError("aus")))
    assert res.status == "red"
    assert store.get_company(cid)["people_checked_at"] is None


@respx.mock
def test_llm_failure_is_red(store):
    _mock_site()
    cid = _company(store)
    res = _run(store, cid, FakeThinker(), FakeSearch())  # keine Antworten → ThinkError
    assert res.status == "red" and store.get_company(cid)["people_checked_at"] is None


@respx.mock
def test_external_links_not_followed(store):
    _mock_site()
    cid = _company(store)
    _run(store, cid, _thinker(), FakeSearch())
    assert not any("fremd.example" in str(call.request.url) for call in respx.calls)


@respx.mock
def test_idempotent_second_run_no_duplicates(store):
    _mock_site()
    cid = _company(store)
    t = lambda: _thinker(site=[{"name": "Jörg Müller", "role": "Leiter Service", "evidence_index": 1,  # noqa: E731
                                "quote": "Herr Dr. Jörg Müller Leiter Service"}])
    _run(store, cid, t(), FakeSearch())
    _run(store, cid, t(), FakeSearch())
    assert len([p for p in store.people_for(cid) if p["full_name"] == "Jörg Müller"]) == 1


@respx.mock
def test_suppressed_company_domain_creates_nobody(store):
    _mock_site()
    cid = _company(store)
    store.add_suppression("domain", "muster-mb.de")
    res = _run(store, cid, _thinker(site=[JOERG]), FakeSearch())
    assert store.people_for(cid) == [] and res.status == "skipped"


def test_think_error_class_used():
    assert issubclass(ThinkError, RuntimeError)
