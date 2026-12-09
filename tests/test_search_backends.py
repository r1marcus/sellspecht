# SPDX-License-Identifier: AGPL-3.0-or-later
"""Such-Backends: Serper (Google-Ergebnisse) und Brave – nur gemockt, nie echte Anfragen."""
import json

import httpx
import pytest
import respx

from sellspecht.config import Settings
from sellspecht.signals.search import BraveClient, SearchClient, SerperClient, make_search


def test_serper_web_and_news():
    with respx.mock:
        web = respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={
            "organic": [{"title": "Muster GmbH", "link": "https://muster.de/", "snippet": "Sondermaschinenbau"}]}))
        news = respx.post("https://google.serper.dev/news").mock(return_value=httpx.Response(200, json={
            "news": [{"title": "Muster wächst", "link": "https://zeitung.de/a", "snippet": "neuer Standort",
                      "date": "2026-11-02T10:00:00Z"}]}))
        c = SerperClient("KEY", language="de")
        hits = c.search("Sondermaschinenbau", max_results=5)
        nhits = c.search("Muster", categories="news")
    assert hits[0].url == "https://muster.de/" and hits[0].content == "Sondermaschinenbau"
    req = json.loads(web.calls[0].request.content)
    assert req["gl"] == "de" and req["hl"] == "de" and web.calls[0].request.headers["X-API-KEY"] == "KEY"
    assert nhits[0].published is not None and news.called


def test_brave_web_and_news():
    with respx.mock:
        web = respx.get("https://api.search.brave.com/res/v1/web/search").mock(return_value=httpx.Response(200, json={
            "web": {"results": [{"title": "Muster GmbH", "url": "https://muster.de/", "description": "Anlagenbau"}]}}))
        respx.get("https://api.search.brave.com/res/v1/news/search").mock(return_value=httpx.Response(200, json={
            "results": [{"title": "Muster", "url": "https://z.de/a", "description": "x"}]}))
        c = BraveClient("TOK", language="de")
        hits = c.search("Anlagenbau")
        nhits = c.search("Muster", categories="news")
    assert hits[0].url == "https://muster.de/" and nhits[0].url == "https://z.de/a"
    params = web.calls[0].request.url.params
    assert params["country"] == "DE" and params["search_lang"] == "de"
    assert web.calls[0].request.headers["X-Subscription-Token"] == "TOK"


def test_api_ping_costs_nothing_and_reports_last_error():
    with respx.mock(assert_all_called=False) as m:
        route = m.post("https://google.serper.dev/search").mock(return_value=httpx.Response(401, json={}))
        c = SerperClient("KEY")
        ok, _ = c.ping()
        assert ok and not route.called  # Preflight je Zyklus darf kein Guthaben kosten
        with pytest.raises(httpx.HTTPError):
            c.search("x")
        ok, reason = c.ping()
    assert not ok and "401" in reason


def test_api_live_check_for_doctor():
    with respx.mock:
        respx.get("https://api.search.brave.com/res/v1/web/search").mock(return_value=httpx.Response(
            200, json={"web": {"results": []}}))
        ok, reason = BraveClient("TOK").ping(live=True)
    assert ok and "Brave" in reason


def test_make_search_picks_backend(monkeypatch):
    monkeypatch.setenv("SELLSPECHT_SEARCH", "serper")
    monkeypatch.setenv("SELLSPECHT_SEARCH_API_KEY", "K")
    assert isinstance(make_search(Settings()), SerperClient)
    monkeypatch.setenv("SELLSPECHT_SEARCH", "brave")
    assert isinstance(make_search(Settings()), BraveClient)
    monkeypatch.setenv("SELLSPECHT_SEARCH", "searxng")
    assert isinstance(make_search(Settings()), SearchClient)


def test_make_search_without_key_is_clear_error(monkeypatch):
    monkeypatch.setenv("SELLSPECHT_SEARCH", "serper")
    monkeypatch.delenv("SELLSPECHT_SEARCH_API_KEY", raising=False)
    with pytest.raises(ValueError, match="SELLSPECHT_SEARCH_API_KEY"):
        make_search(Settings(_env_file=None))
