# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import httpx
import respx

from sellspecht.daemon import Context, decide, run_cycle
from sellspecht.llm.fake import FakeThinker
from sellspecht.profile.loader import load_profile
from sellspecht.runs import RunLog
from sellspecht.signals.search import SearchHit

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")
FIX = Path(__file__).parent / "fixtures"


class FakeSearch:
    def __init__(self, ok=True, hits=()):
        self.ok, self.hits = ok, list(hits)

    def ping(self):
        return (True, "ok") if self.ok else (False, "timeout")

    def search(self, query, **kw):
        return list(self.hits)


class DownThinker(FakeThinker):
    def preflight(self):
        return False, "Login abgelaufen"


def _ctx(store, search=None, thinker=None):
    store.register_signal_codes({c: s.description for c, s in PROFILE.signals.items()})
    return Context(store=store, profile=PROFILE, thinker=thinker or FakeThinker(default={"matches": []}),
                   search=search or FakeSearch())


def test_ladder_order(store):
    ctx = _ctx(store)
    store.upsert_company("Neu", "neu.de", source="t")
    cid, _ = store.upsert_company("Angereichert", "an.de", source="t")
    store.update_company(cid, status="enriched")
    health = {"llm": (True, ""), "search": (True, ""), "db": (True, "")}
    actions = decide(ctx, health)
    assert actions[:2] == ["signals", "enrich"] and "score" not in actions


def test_search_down_skips_discover(store):
    ctx = _ctx(store, search=FakeSearch(ok=False))
    store.upsert_company("Neu", "neu.de", source="t")
    with respx.mock:
        respx.get(url__regex=r".*").mock(side_effect=httpx.ConnectError("offline"))
        results = run_cycle(ctx)
    by_action = {r.action: r for r in results}
    assert by_action["discover"].status == "skipped" and "timeout" in by_action["discover"].reason
    assert "enrich" in by_action
    assert any(r["action"] == "discover" and r["status"] == "skipped" for r in RunLog(store).last(10))


def test_llm_down_is_red_not_ok(store):
    ctx = _ctx(store, thinker=DownThinker(default={}))
    results = run_cycle(ctx)
    pre = [r for r in results if r.phase == "preflight" and r.action == "llm"][0]
    assert pre.status == "red" and "Login" in pre.reason


def test_run_end_to_end(store, monkeypatch, tmp_path):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["93.184.216.34"])
    hits = [SearchHit("https://beispiel-mb.de/karriere", "Servicetechniker (m/w/d)",
                      "Beispiel Maschinenbau sucht Servicetechniker (m/w/d) für den Kundendienst.")]
    answers = {"matches": [{"code": "stelle_service", "evidence_index": 0, "quote": "sucht Servicetechniker (m/w/d)"}]}
    classification = {"choices": {"branche": {"row": "maschinenbau", "evidence": "Sondermaschinen"},
                                  "bedarf": {"row": "service", "evidence": "Serviceteam"}},
                      "deductions": [], "employees_estimate": 180}

    def respond(prompt):
        return classification if "Kategorie branche" in prompt else answers

    ctx = _ctx(store, search=FakeSearch(hits=hits), thinker=FakeThinker(default=respond))
    cid, _ = store.upsert_company("Beispiel Maschinenbau GmbH", "beispiel-mb.de", source="csv")
    with respx.mock:
        respx.get("https://beispiel-mb.de/").mock(return_value=httpx.Response(
            200, content=(FIX / "startseite.html").read_bytes(), headers={"content-type": "text/html; charset=utf-8"}))
        respx.get("https://beispiel-mb.de/rechtliches/impressum").mock(return_value=httpx.Response(
            200, content=(FIX / "impressum_gmbh.html").read_bytes(), headers={"content-type": "text/html; charset=utf-8"}))
        respx.get(url__regex=r".*").mock(return_value=httpx.Response(404))
        for _ in range(3):
            run_cycle(ctx)
    c = store.get_company(cid)
    assert c["status"] == "scored", c
    s = store.latest_score(cid)
    assert s["fit"] == 100 and s["intent"] > 0 and s["priority"] > 50
