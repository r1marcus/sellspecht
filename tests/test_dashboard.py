# SPDX-License-Identifier: AGPL-3.0-or-later
import re

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("jinja2")
pytest.importorskip("multipart")
from fastapi.testclient import TestClient  # noqa: E402

from sellspecht.dashboard.app import create_app, safe_url  # noqa: E402
from sellspecht.runs import PhaseResult, RunLog  # noqa: E402
from test_daemon import PROFILE  # noqa: E402

XSS = '<script>alert(1)</script>'


@pytest.fixture
def client(store):
    return TestClient(create_app(store, PROFILE), base_url="http://127.0.0.1:8787")


@pytest.fixture
def seeded(store):
    cid, _ = store.upsert_company(f"Evil {XSS} GmbH", "evil.de", source="t", city="<b>Ort</b>")
    store.update_company(cid, status="scored")
    store.save_score(cid, 70, 40, 55.5, {"fit": {"branche": {"row": "x", "label": f"Label {XSS}", "points": 30,
                                                           "evidence": XSS}, "deductions": []},
                                         "intent_contributions": [], "note": f"Notiz {XSS}"}, "v1")
    store.add_observation(cid, "stelle_service", f"Wert {XSS}", 0.9, "javascript:alert(1)", "t", None)
    store.add_observation(cid, "insolvenz", "ok", 0.9, "https://beleg.example/x?a=1&b=2", "t", None)
    pid = store.add_person(cid, f"Max {XSS}", "t", email="m@evil.de")
    mid = store.create_message(pid, "email", "first", f"Hallo {XSS}")
    store.set_message_status(mid, "pending_review")
    return cid, pid, mid


def test_pages_ok(client, seeded, store):
    RunLog(store).record(PhaseResult("work", "score", "red", "kaputt"))
    for path in ("/", "/companies", f"/companies/{seeded[0]}", "/review", "/suppressions"):
        r = client.get(path)
        assert r.status_code == 200, path
    assert "Freigabe über <code>sellspecht review</code>" in client.get("/review").text
    assert "rot" in client.get("/").text


def test_everything_escaped(client, seeded):
    for path in ("/", "/companies", f"/companies/{seeded[0]}", "/review"):
        html = client.get(path).text
        assert XSS not in html, path
        assert "<b>Ort</b>" not in html


def test_evidence_links_only_http(client, seeded):
    html = client.get(f"/companies/{seeded[0]}").text
    assert 'href="javascript:' not in html
    assert 'href="https://beleg.example/x?a=1&amp;b=2"' in html
    assert safe_url("javascript:alert(1)") == "" and safe_url("data:text/html,x") == ""
    assert safe_url("https://a.de") == "https://a.de"


def test_filter_and_sort(client, store):
    for name, prio in (("Alpha", 10), ("Beta", 90), ("Gamma", 50)):
        cid, _ = store.upsert_company(name, f"{name.lower()}.de", source="t")
        store.update_company(cid, status="scored")
        store.save_score(cid, 50, 50, prio, {"fit": {}}, "v")
    html = client.get("/companies").text
    assert html.index("Beta") < html.index("Gamma") < html.index("Alpha")
    html = client.get("/companies?min_priority=40").text
    assert "Alpha" not in html and "Beta" in html
    assert "Gamma" not in client.get("/companies?q=alp").text
    assert client.get("/companies?min_priority=abc").status_code == 200


def test_unknown_company_404(client):
    assert client.get("/companies/gibt-es-nicht").status_code == 404


def _token(client):
    html = client.get("/suppressions").text
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def test_suppression_post_requires_csrf(client, store):
    r = client.post("/suppressions", data={"kind": "domain", "value": "x.de"})
    assert r.status_code == 403
    r = client.post("/suppressions", data={"kind": "domain", "value": "x.de", "csrf": "falsch"})
    assert r.status_code == 403
    assert not store.is_suppressed(domain="x.de")


def test_suppression_post_with_csrf(client, store):
    tok = _token(client)
    r = client.post("/suppressions", data={"kind": "email", "value": "A@X.de", "csrf": tok, "reason": "Wunsch"},
                    follow_redirects=False)
    assert r.status_code == 303 and store.is_suppressed(email="a@x.de")
    assert "a@x.de" in client.get("/suppressions").text


def test_suppression_bad_input(client, store):
    tok = _token(client)
    r = client.post("/suppressions", data={"kind": "email", "value": "kein-mail", "csrf": tok})
    assert r.status_code == 200 and "ungültiger Wert" in r.text
    r = client.post("/suppressions", data={"kind": "evil", "value": "x", "csrf": tok})
    assert "unbekannte Art" in r.text


def test_no_write_routes_besides_suppressions(client):
    paths = {(m, r.path) for r in client.app.routes for m in getattr(r, "methods", set()) if m not in ("HEAD", "GET")}
    assert paths == {("POST", "/suppressions")}


def test_host_check_and_headers(store):
    app = create_app(store, PROFILE)
    bad = TestClient(app, base_url="http://evil.example:8787")
    assert bad.get("/").status_code == 400
    ok = TestClient(app, base_url="http://127.0.0.1:8787").get("/")
    assert "script" not in ok.headers["content-security-policy"].replace("no script", "")
    assert "default-src 'none'" in ok.headers["content-security-policy"]


def test_cli_binds_loopback_only(monkeypatch, store):
    from sellspecht.dashboard import app as appmod
    captured = {}
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: captured.update(kw))
    appmod.serve(store, PROFILE, 9999)
    assert captured["host"] == "127.0.0.1" and captured["port"] == 9999
