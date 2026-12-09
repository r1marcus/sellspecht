# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regressionstests für die Befunde des Abschluss-Reviews."""
import csv
import json
import subprocess
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from sellspecht.daemon import Context, run_cycle
from sellspecht.db import schema as t
from sellspecht.discovery.searxng_source import discover_searxng
from sellspecht.enrich.website import enrich_company
from sellspecht.export import export
from sellspecht.http import FetchBlocked, FetchError, fetch
from sellspecht.llm.base import ThinkError
from sellspecht.llm.claude_cli import ClaudeCliThinker
from sellspecht.llm.fake import FakeThinker
from sellspecht.normalize import normalize_domain
from sellspecht.profile.loader import load_profile
from sellspecht.runs import RunLog
from sellspecht.scoring.classify import classify
from sellspecht.signals.base import Observation, run_signals
from sellspecht.signals.search import SearchHit

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")
BAD_HREF = ('<html><body><p>' + 'Wir bauen Sondermaschinen. ' * 20 +
            '</p><a href="http://[x/impressum">Impressum</a></body></html>')


class Search:
    def __init__(self, ok=True, hits=(), fail=False):
        self.ok, self.hits, self.fail, self.calls = ok, list(hits), fail, 0

    def ping(self):
        return (True, "ok") if self.ok else (False, "down")

    def search(self, query, **kw):
        self.calls += 1
        if self.fail:
            raise httpx.ConnectError("weg")
        return list(self.hits)


def _ctx(store, **kw):
    store.register_signal_codes({c: s.description for c, s in PROFILE.signals.items()})
    return Context(store=store, profile=PROFILE, thinker=kw.get("thinker") or FakeThinker(default={"matches": []}),
                   search=kw.get("search") or Search())


# C1 -------------------------------------------------------------------------
def test_normalize_domain_malformed_url():
    assert normalize_domain("http://[x/impressum") is None


def test_malformed_href_does_not_crash_cycle(store, monkeypatch):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["93.184.216.34"])
    ctx = _ctx(store)
    cid, _ = store.upsert_company("Kaputt", "kaputt.de", source="t")
    with respx.mock:
        respx.get(url__regex=r".*").mock(return_value=httpx.Response(200, text=BAD_HREF,
                                                                     headers={"content-type": "text/html"}))
        run_cycle(ctx)
    assert store.get_company(cid)["status"] == "enriched"


def test_unexpected_error_recorded_red_and_cycle_continues(store):
    ctx = _ctx(store)
    store.upsert_company("A", "a.de", source="t")

    def boom(*a, **k):
        raise RuntimeError("unerwartet")

    ctx.fetcher = boom
    results = run_cycle(ctx)
    assert any(r.action == "enrich" and r.status == "red" and "unerwartet" in r.reason for r in results)
    assert any(r["phase"] == "preflight" for r in RunLog(store).last(20))


def test_fetch_invalid_url_is_fetch_error(monkeypatch):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["93.184.216.34"])
    with pytest.raises(FetchError):
        fetch("http://exa mple.de/")


def test_claude_cli_non_dict_envelope(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout="[1]", stderr=""))
    with pytest.raises(ThinkError):
        ClaudeCliThinker().think("p", {})


# C2 -------------------------------------------------------------------------
def test_cgnat_tailscale_blocked(monkeypatch):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["100.110.154.63"])
    with pytest.raises(FetchBlocked):
        fetch("http://evil.example/")


@pytest.mark.pinning
@respx.mock
def test_dns_resolved_once_and_ip_pinned(monkeypatch):
    answers = iter([["93.184.216.34"], ["127.0.0.1"]])
    calls = []

    def resolve(host):
        calls.append(host)
        return next(answers)

    monkeypatch.setattr("sellspecht.http._resolve", resolve)
    route = respx.get("http://93.184.216.34/").mock(return_value=httpx.Response(200, text="ok"))
    res = fetch("http://rebind.example/")
    assert res.text == "ok" and calls == ["rebind.example"]
    assert route.calls[0].request.headers["host"] == "rebind.example"


# I1 -------------------------------------------------------------------------
def test_postgres_ddl_boolean_default():
    ddl = str(CreateTable(t.messages).compile(dialect=postgresql.dialect()))
    assert "DEFAULT 0" not in ddl and "DEFAULT false" in ddl


# I2 -------------------------------------------------------------------------
def test_empty_choices_is_think_error():
    company = {"name": "A", "description": "", "page_text": ""}
    with pytest.raises(ThinkError):
        classify(FakeThinker([{"choices": {}, "deductions": [], "employees_estimate": None}]), PROFILE, company)


def test_duplicate_deduction_counted_once():
    company = {"name": "A", "description": "", "page_text": ""}
    ans = {"choices": {"branche": {"row": "maschinenbau", "evidence": "x"}, "bedarf": {"row": "service", "evidence": "y"}},
           "deductions": [{"id": "haendler", "evidence": "a"}, {"id": "haendler", "evidence": "b"}], "employees_estimate": None}
    assert len(classify(FakeThinker([ans]), PROFILE, company).deductions) == 1


# I3 -------------------------------------------------------------------------
class Good:
    name, codes, cost_per_company = "gut", {"stelle_service"}, 0.0

    def collect(self, company):
        from datetime import UTC, datetime
        return [Observation("stelle_service", "Servicetechniker", 0.8, "https://x", datetime.now(UTC))]


class Broken:
    name, codes, cost_per_company = "kaputt", set(), 0.0

    def collect(self, company):
        raise RuntimeError("API down")


def test_partial_module_failure_is_red_and_retried(store):
    store.register_signal_codes({c: s.description for c, s in PROFILE.signals.items()})
    cid, _ = store.upsert_company("A", "a.de", source="t")
    res = run_signals(store, cid, [Good(), Broken()], PROFILE, run_id=None)
    assert res.status == "red" and "kaputt" in res.reason
    c = store.get_company(cid)
    assert c["signals_checked_at"] is None and c["retry_after"] is not None


def test_partial_failure_accepted_after_attempts(store):
    store.register_signal_codes({c: s.description for c, s in PROFILE.signals.items()})
    cid, _ = store.upsert_company("A", "a.de", source="t")
    store.update_company(cid, failure_count=2)
    res = run_signals(store, cid, [Good(), Broken()], PROFILE, run_id=None)
    assert res.status == "red" and store.get_company(cid)["signals_checked_at"] is not None


def test_discover_partial_query_failure_red(store):
    class Half(Search):
        def search(self, query, **kw):
            if "Bayern" in query:
                raise httpx.ConnectError("weg")
            return []
    assert discover_searxng(store, Half(), PROFILE).status == "red"


# I4 -------------------------------------------------------------------------
def test_discovery_backoff_after_zero_new(store):
    search = Search(hits=[])
    ctx = _ctx(store, search=search)
    run_cycle(ctx)
    first = search.calls
    run_cycle(ctx)
    assert first > 0 and search.calls == first
    assert any(r.action == "discover" and r.status == "skipped" for r in run_cycle(ctx))


def test_discovery_respects_weekly_quota(store):
    hits = [SearchHit(f"https://firma{i}.de/", f"Firma {i} GmbH", "") for i in range(80)]
    ctx = _ctx(store, search=Search(hits=hits))

    def offline(url):
        raise FetchError("offline im Test")

    ctx.fetcher = offline
    run_cycle(ctx)
    run_cycle(ctx)
    assert len([c for c in store.list_companies() if c["source"] == "searxng"]) <= PROFILE.discovery.weekly_quota


# Minor -> hochgestuft --------------------------------------------------------
def test_retry_cap(store):
    cid, _ = store.upsert_company("A", "a.de", source="t")
    for _ in range(5):
        store.mark_failure(cid, "enrich", "x", retry_hours=0)
    assert store.companies_needing("enrich", 10) == []


def test_csv_formula_injection_escaped(store, tmp_path):
    cid, _ = store.upsert_company('=HYPERLINK("http://evil") GmbH', "evil.de", source="t")
    store.save_score(cid, 80, 0, 40.0, {"fit": {}}, "v")
    store.update_company(cid, status="scored")
    p = tmp_path / "o.csv"
    export(store, p)
    row = next(csv.DictReader(p.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))
    assert row["name"].startswith("'=")
