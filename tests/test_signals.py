# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime
from pathlib import Path

import httpx
import respx

from sellspecht.profile.loader import load_profile
from sellspecht.signals.base import Observation, run_signals
from sellspecht.signals.search import SearchClient

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")


class GoodModule:
    name, codes, cost_per_company = "gut", {"stelle_service", "fremd_code"}, 0.0

    def collect(self, company):
        ts = datetime.now(UTC)
        return [Observation("stelle_service", "Servicetechniker (m/w/d)", 0.8, "https://x.de/job", ts),
                Observation("fremd_code", "x", 0.5, None, ts)]


class BrokenModule:
    name, codes, cost_per_company = "kaputt", {"news_digitalisierung"}, 0.0

    def collect(self, company):
        raise RuntimeError("API down")


def test_only_profile_codes_saved_and_module_error_reported(store):
    store.register_signal_codes({c: s.description for c, s in PROFILE.signals.items()})
    cid, _ = store.upsert_company("A", "a.de", source="t")
    res = run_signals(store, cid, [GoodModule(), BrokenModule()], PROFILE, run_id=None)
    # Teilausfall: Beobachtungen bleiben, aber Status rot und Wiederholung (Review-Befund I3)
    assert res.status == "red" and "kaputt" in res.reason
    assert [o["signal_code"] for o in store.observations_for(cid)] == ["stelle_service"]


def test_all_modules_broken_is_red(store):
    cid, _ = store.upsert_company("A", "a.de", source="t")
    res = run_signals(store, cid, [BrokenModule()], PROFILE, run_id=None)
    assert res.status == "red"
    assert store.get_company(cid)["signals_checked_at"] is None


@respx.mock
def test_search_client_parses():
    respx.get("http://sx.local/search").mock(return_value=httpx.Response(200, json={"results": [
        {"url": "https://a.de/jobs", "title": "Jobs", "content": "Servicetechniker", "publishedDate": "2026-11-02T00:00:00"},
        {"url": "https://b.de", "title": "B", "content": ""}]}))
    hits = SearchClient("http://sx.local").search("x", max_results=1)
    assert len(hits) == 1 and hits[0].url == "https://a.de/jobs" and hits[0].published.year == 2026


@respx.mock
def test_search_ping_timeout():
    respx.get("http://sx.local/search").mock(side_effect=httpx.ConnectTimeout("t"))
    ok, reason = SearchClient("http://sx.local").ping()
    assert ok is False and reason
