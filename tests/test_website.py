# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import httpx
import pytest
import respx

from sellspecht.enrich.website import enrich_company
from sellspecht.http import FetchBlocked, fetch

FIX = Path(__file__).parent / "fixtures"


def _html(name, charset="utf-8"):
    return httpx.Response(200, content=(FIX / name).read_bytes(),
                          headers={"content-type": f"text/html; charset={charset}" if charset else "text/html"})


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["93.184.216.34"])


@respx.mock
def test_enrich_sets_description_text_and_impressum(store):
    respx.get("https://beispiel-mb.de/").mock(return_value=_html("startseite.html"))
    respx.get("https://beispiel-mb.de/rechtliches/impressum").mock(return_value=_html("impressum_gmbh.html"))
    respx.get(url__regex=r".*").mock(return_value=httpx.Response(404))
    cid, _ = store.upsert_company("Beispiel", "beispiel-mb.de", source="t")
    res = enrich_company(store, cid)
    assert res.status == "ok", res.reason
    c = store.get_company(cid)
    assert c["status"] == "enriched" and "Sondermaschinen" in c["description"]
    assert "Serviceteam" in c["page_text"] and "nicht im Text" not in c["page_text"]
    assert c["postal_code"] == "78048" and c["register_number"] == "HRB 123456"
    names = sorted(p["full_name"] for p in store.people_for(cid))
    assert names == ["Dr. Anna Beispiel", "Max Muster"]


@respx.mock
def test_latin1_decoded(store):
    respx.get("https://mueller.de/").mock(return_value=_html("latin1.html", charset=None))
    respx.get(url__regex=r".*").mock(return_value=httpx.Response(404))
    cid, _ = store.upsert_company("Müller", "mueller.de", source="t")
    enrich_company(store, cid)
    assert "Müller" in store.get_company(cid)["page_text"]


@respx.mock
def test_js_only_page_marks_failure(store):
    respx.get(url__regex=r".*").mock(return_value=_html("leer_js.html"))
    cid, _ = store.upsert_company("App", "app.de", source="t")
    res = enrich_company(store, cid)
    c = store.get_company(cid)
    assert res.status == "red" and c["last_failure"] and c["retry_after"] is not None
    assert c["status"] == "new"


@respx.mock
def test_network_error_marks_failure(store):
    respx.get(url__regex=r".*").mock(side_effect=httpx.ConnectError("weg"))
    cid, _ = store.upsert_company("Weg", "weg.de", source="t")
    assert enrich_company(store, cid).status == "red"
    assert "weg" in store.get_company(cid)["last_failure"].lower()


def test_ssrf_blocked(monkeypatch):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["127.0.0.1"])
    with pytest.raises(FetchBlocked):
        fetch("http://intern.example:8080")
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["169.254.169.254"])
    with pytest.raises(FetchBlocked):
        fetch("http://metadata.example/")
    with pytest.raises(FetchBlocked):
        fetch("file:///etc/passwd")


@respx.mock
def test_search_title_name_replaced_by_impressum_name(store):
    respx.get("https://beispiel-mb.de/").mock(return_value=_html("startseite.html"))
    respx.get("https://beispiel-mb.de/rechtliches/impressum").mock(return_value=_html("impressum_gmbh.html"))
    respx.get(url__regex=r".*").mock(return_value=httpx.Response(404))
    cid, _ = store.upsert_company("Ein umfassender Einblick", "beispiel-mb.de", source="searxng")
    enrich_company(store, cid)
    assert store.get_company(cid)["name"] == "Beispiel Maschinenbau GmbH"
