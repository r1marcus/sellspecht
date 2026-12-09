# SPDX-License-Identifier: AGPL-3.0-or-later
import time
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from sellspecht.daemon import Context, core_registry, decide
from sellspecht.llm.fake import FakeThinker
from sellspecht.people import repo
from sellspecht.plugins import load_actions
from sellspecht.profile.loader import load_profile
from test_people_find import COMPANY, FakeSearch, _mock_site  # noqa: F401  (public_dns-Fixture unten)

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr("sellspecht.http._resolve", lambda host: ["93.184.216.34"])


def _ctx(store, thinker=None):
    return Context(store=store, profile=PROFILE, thinker=thinker or FakeThinker(default={"people": []}),
                   search=FakeSearch())


def _scored(store):
    cid, _ = store.upsert_company(*COMPANY, source="t")
    store.update_company(cid, status="scored")
    store.save_score(cid, 80, 0, 80.0, {}, "v")
    return cid


def test_ranks_in_ladder():
    reg = load_actions(core_registry())
    names = [a.name for a in reg.ladder()]
    assert names.index("find_people") < names.index("verify_email") < names.index("score")
    assert reg.actions["find_people"].rank == 40 and reg.actions["verify_email"].rank == 45
    assert set(reg.actions["find_people"].requires) == {"llm", "search"}
    assert reg.actions["verify_email"].requires == ()


def test_has_work_cheap_and_correct(store):
    ctx = _ctx(store)
    assert not ctx.registry.actions["find_people"].has_work(ctx)
    cid = _scored(store)
    assert ctx.registry.actions["find_people"].has_work(ctx)
    pid = store.add_person(cid, "Max Muster", source="impressum", role="Geschäftsführer")
    assert not ctx.registry.actions["verify_email"].has_work(ctx)  # noch ohne Score
    repo.rescore_company(store, PROFILE, cid)
    assert ctx.registry.actions["verify_email"].has_work(ctx) and pid


@respx.mock
def test_run_find_people_records_and_survives_exception(store):
    _mock_site()
    ctx = _ctx(store)
    cid = _scored(store)
    results = []
    ctx.registry.actions["find_people"].run(ctx, time.monotonic() + 60, results.append)
    assert [r.action for r in results] == ["find_people"] and results[0].status == "ok"
    assert store.get_company(cid)["people_checked_at"] is not None

    cid2, _ = store.upsert_company("Zweite GmbH", "zweite.de", source="t")
    store.update_company(cid2, status="scored")
    store.save_score(cid2, 80, 0, 80.0, {}, "v")
    boom = _ctx(store, FakeThinker(default={"people": []}))
    boom.search = type("S", (), {"search": lambda self, q, **kw: 1 / 0})()
    results.clear()
    boom.registry.actions["find_people"].run(boom, time.monotonic() + 60, results.append)
    assert results and results[0].status == "red"


def test_run_respects_deadline(store):
    ctx = _ctx(store)
    _scored(store)
    results = []
    ctx.registry.actions["find_people"].run(ctx, time.monotonic() - 1, results.append)
    assert results[0].status == "skipped"


def test_verify_email_action_runs_without_mx_extra(store, monkeypatch):
    monkeypatch.setattr("sellspecht.people.register.get_mx_checker", lambda: None)
    ctx = _ctx(store)
    cid = _scored(store)
    pid = store.add_person(cid, "Max Muster", source="impressum", role="Geschäftsführer")
    repo.rescore_company(store, PROFILE, cid)
    repo.add_evidence(store, cid, pid, "email", "https://muster-mb.de", "max.muster@muster-mb.de")
    results = []
    ctx.registry.actions["verify_email"].run(ctx, time.monotonic() + 60, results.append)
    assert results[0].status == "ok" and "MX" in results[0].reason
    assert not ctx.registry.actions["verify_email"].has_work(ctx)


def test_decide_orders_find_before_score(store):
    ctx = _ctx(store)
    cid = _scored(store)
    store.upsert_company("Neu", "neu.de", source="t")
    health = {"db": (True, ""), "llm": (True, ""), "search": (True, "")}
    actions = decide(ctx, health)
    assert actions.index("find_people") < actions.index("enrich") and cid


def test_cli_people_lists_sorted(store, tmp_path, monkeypatch):
    from sellspecht.cli import app
    db = tmp_path / "x.db"
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{db}")
    monkeypatch.setenv("SELLSPECHT_WORKSPACE", "w1")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(Path(__file__).parent.parent / "profiles" / "beispiel.yaml"))
    from sellspecht.cli import _store
    from sellspecht.config import Settings
    s = _store(Settings())
    s.init_schema()
    cid, _ = s.upsert_company(*COMPANY, source="t")
    low = s.add_person(cid, "Pia Fach", source="website", role="Servicetechniker")
    high = s.add_person(cid, "Max Muster", source="impressum", role="Geschäftsführer",
                        salutation="Herr")
    repo.rescore_company(s, PROFILE, cid)
    repo.update_person(s, high, email="max.muster@muster-mb.de", email_status="found")
    res = CliRunner().invoke(app, ["people", "https://www.muster-mb.de/"])
    assert res.exit_code == 0, res.output
    assert res.output.index("Max Muster") < res.output.index("Pia Fach")
    assert "found" in res.output and "Herr" in res.output and low
    missing = CliRunner().invoke(app, ["people", "gibtesnicht.de"])
    assert missing.exit_code == 1 and "nicht gefunden" in missing.output


def test_http_unused():
    assert httpx  # respx braucht httpx importierbar
