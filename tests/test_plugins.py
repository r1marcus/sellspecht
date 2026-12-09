# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from sellspecht.daemon import Context, core_registry, decide, run_cycle
from sellspecht.plugins import Action, Registry
from sellspecht.runs import PhaseResult
from test_daemon import PROFILE, FakeSearch, FakeThinker


def _ctx(store, reg):
    store.register_signal_codes({c: s.description for c, s in PROFILE.signals.items()})
    from sellspecht.http import FetchError

    def offline(url, **kw):
        raise FetchError("offline (Test)")

    return Context(store=store, profile=PROFILE, thinker=FakeThinker(default={"matches": []}),
                   search=FakeSearch(), registry=reg, fetcher=offline)


def test_core_ladder_ranks():
    names = [a.name for a in core_registry().ladder()]
    assert names == ["score", "signals", "enrich", "discover"]


def test_duplicate_action_rejected():
    reg = Registry()
    a = Action("x", 1, (), lambda ctx: False, lambda ctx, d, r: None)
    reg.add_action(a)
    with pytest.raises(ValueError):
        reg.add_action(a)


def test_plugin_action_runs_before_core_and_probe_gates_it(store):
    calls = []
    reg = core_registry()
    reg.add_action(Action("send", 10, ("smtp",), lambda ctx: True,
                          lambda ctx, d, record: (calls.append("send"),
                                                  record(PhaseResult("work", "send", "ok", "")))))
    reg.add_probe("smtp", lambda ctx: (True, "smtp bereit"))
    ctx = _ctx(store, reg)
    store.upsert_company("Neu", "neu.de", source="t")
    health = {"db": (True, ""), "llm": (True, ""), "search": (True, ""), "smtp": (True, "")}
    assert decide(ctx, health)[0] == "send"

    reg.probes["smtp"] = lambda ctx: (False, "SMTP nicht eingerichtet")
    results = run_cycle(ctx)
    assert calls == []
    send = [r for r in results if r.action == "send"]
    assert send and send[0].status == "skipped" and "SMTP" in send[0].reason


def test_probe_only_runs_when_needed(store):
    hits = []
    reg = core_registry()
    reg.add_action(Action("send", 10, ("smtp",), lambda ctx: False, lambda ctx, d, r: None))
    reg.add_probe("smtp", lambda ctx: (hits.append(1), (True, ""))[1])
    run_cycle(_ctx(store, reg))
    assert hits == []  # keine Arbeit → keine Probe, kein rotes Rauschen


def test_broken_plugin_action_does_not_kill_cycle(store):
    reg = core_registry()

    def boom(ctx, d, r):
        raise RuntimeError("kaputt")

    reg.add_action(Action("boom", 5, (), lambda ctx: True, boom))
    results = run_cycle(_ctx(store, reg))
    b = [r for r in results if r.action == "boom"][0]
    assert b.status == "red" and "kaputt" in b.reason


def test_cli_plugins_discovered(monkeypatch):
    from typer.testing import CliRunner

    from sellspecht.cli import app
    r = CliRunner().invoke(app, ["--help"])
    assert r.exit_code == 0 and "doctor" in r.output
