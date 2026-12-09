# SPDX-License-Identifier: AGPL-3.0-or-later
"""Daemon-Anbindung und Kommandozeile – Fakes statt Kanälen, kein Netz."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from sellspecht.cli import app
from sellspecht.daemon import Context, core_registry, run_cycle
from sellspecht.db.store import Store, make_engine
from sellspecht.llm.fake import FakeThinker
from sellspecht.outreach import repo
from sellspecht.outreach.channels import FakeChannel
from sellspecht.outreach.register import register_actions
from sellspecht.profile.loader import load_profile
from outreach_util import make_message, make_person, spec

EXAMPLE = Path(__file__).parent.parent / "profiles" / "beispiel.yaml"
ALWAYS = {"weekdays": [0, 1, 2, 3, 4, 5, 6], "start": "00:00", "end": "23:59"}
ANSWER = {"subject": "Servicetechniker bei Huber Maschinen",
          "body": "bei Huber Maschinen suchen Sie gerade Servicetechniker. Hätten Sie Zeit für ein kurzes Gespräch?"}


def _offline(url, **kw):
    from sellspecht.http import FetchError

    raise FetchError("offline (Test)")


class NoSearch:
    def ping(self):
        return True, "ok"


def _ctx(store, thinker, **outreach):
    profile = load_profile(EXAMPLE)
    profile = profile.model_copy(update={"outreach": spec(send_window=ALWAYS, **outreach)})
    store.register_signal_codes({c: s.description for c, s in profile.signals.items()})
    reg = core_registry()
    register_actions(reg)
    for name in ("discover", "enrich", "signals", "score"):  # nur Stufe 3/4, kein Netz
        reg.actions.pop(name)
    ctx = Context(store=store, profile=profile, thinker=thinker, search=NoSearch(), registry=reg,
                  fetcher=_offline)
    ctx.channels = {"email": FakeChannel("email"), "linkedin": FakeChannel("linkedin")}
    return ctx


def test_ladder_ranks():
    reg = core_registry()
    register_actions(reg)
    ranks = {a.name: a.rank for a in reg.ladder()}
    assert ranks["send"] == 10 and ranks["qc"] == 20 and ranks["write"] == 25 and ranks["linkedin_sync"] == 30
    assert {"outreach_channels", "linkedin"} <= set(reg.probes)


def test_plugin_is_discovered():
    from sellspecht.plugins import Registry, load_actions

    assert {"send", "qc", "write"} <= set(load_actions(Registry()).actions)


def test_no_outreach_section_means_no_work(store):
    profile = load_profile(EXAMPLE).model_copy(update={"outreach": spec(channels=[])})
    reg = core_registry()
    register_actions(reg)
    ctx = Context(store=store, profile=profile, thinker=FakeThinker(default={}), search=NoSearch(), registry=reg)
    make_person(store)
    assert not any(reg.actions[n].has_work(ctx) for n in ("send", "write", "linkedin_sync"))


def test_cycle_write_qc_then_human_then_send(store):
    cid, pid = make_person(store)
    store.add_observation(cid, "stelle_service", "Sucht Servicetechniker", 0.9, "https://huber-maschinen.de/jobs",
                          "jobs", None)
    ctx = _ctx(store, FakeThinker([ANSWER]), channels=["email"])
    run_cycle(ctx)  # write (25) legt Entwurf an
    run_cycle(ctx)  # qc (20) prüft → pending_review, E-Mail nie durch QC freigegeben
    (m,) = repo.messages_for_people(store, [pid])[pid]
    assert m["status"] == "pending_review" and m["qc_status"] == "passed", m["qc_notes"]
    run_cycle(ctx)
    assert ctx.channels["email"].sent == []  # ohne Mensch kein Versand

    from sellspecht.outreach.approval import approve
    approve(store, m["message_id"], "human")
    results = run_cycle(ctx)
    assert len(ctx.channels["email"].sent) == 1
    assert any(r.action == "send" and r.status == "ok" for r in results)
    assert store.get_message(m["message_id"])["external_id"] == "<fake-1@email>"


def test_send_skipped_when_channel_probe_fails(store):
    _, pid = make_person(store)
    mid = make_message(store, pid, status="pending_review")
    from sellspecht.outreach.approval import approve
    approve(store, mid, "human")
    ctx = _ctx(store, FakeThinker(default={}), channels=["email"])
    ctx.channels = {"email": FakeChannel("email", ok=False, reason="SMTP nicht eingerichtet")}
    results = run_cycle(ctx)
    send = [r for r in results if r.action == "send"]
    assert send and send[0].status == "skipped" and "SMTP nicht eingerichtet" in send[0].reason
    assert store.get_message(mid)["status"] == "approved"


# --- CLI ---------------------------------------------------------------------


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{tmp_path}/a.db")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(EXAMPLE))
    monkeypatch.setenv("SELLSPECHT_LINKEDIN_PROFILE_DIR", str(tmp_path / "li"))
    for k in ("HOST", "FROM", "USER", "PASSWORD"):
        monkeypatch.delenv(f"SELLSPECHT_SMTP_{k}", raising=False)
    monkeypatch.chdir(tmp_path)  # keine fremde .env
    store = Store(make_engine(f"sqlite:///{tmp_path}/a.db"), "default")
    store.init_schema()
    return store


def test_review_approves_rejects_and_skips(cli_env):
    store = cli_env
    _, a = make_person(store, name="Max Huber")
    _, b = make_person(store, name="Eva Weber", salutation="Frau", email="e@w.de", linkedin=None,
                       company="Weber", domain="weber.de")
    _, c = make_person(store, name="Ida Kern", email="i@k.de", linkedin=None, company="Kern", domain="kern.de")
    ma, mb, mc = (make_message(store, p) for p in (a, b, c))
    r = CliRunner().invoke(app, ["review"], input="a\nr\ns\n")
    assert r.exit_code == 0, r.output
    assert store.get_message(ma)["status"] == "approved" and store.get_message(ma)["approved_by"] == "human"
    assert store.get_message(mb)["status"] == "rejected"
    assert store.get_message(mc)["status"] == "pending_review"


def test_review_edit_reruns_qc(cli_env, monkeypatch):
    store = cli_env
    _, a = make_person(store)
    ma = make_message(store, a, qc_status="failed")
    monkeypatch.setattr("sellspecht.outreach.cli.edit_text",
                        lambda text: text.replace("Servicetechniker", "Servicetechniker (laut Stellenanzeige)"))
    r = CliRunner().invoke(app, ["review"], input="e\ns\n")
    assert r.exit_code == 0, r.output
    m = store.get_message(ma)
    assert "laut Stellenanzeige" in m["body"] and m["qc_status"] == "passed" and m["status"] == "pending_review"


def test_approve_all_email_needs_exact_confirmation(cli_env):
    store = cli_env
    _, a = make_person(store)
    _, b = make_person(store, name="Eva Weber", salutation="Frau", email="e@w.de", linkedin=None,
                       company="Weber", domain="weber.de")
    ma = make_message(store, a)
    mb = make_message(store, b, qc_status="failed")
    r = CliRunner().invoke(app, ["approve", "--all-email"], input="ja\n")
    assert r.exit_code == 1 and store.get_message(ma)["status"] == "pending_review"
    r = CliRunner().invoke(app, ["approve", "--all-email"], input="FREIGEBEN 1\n")
    assert r.exit_code == 0, r.output
    m = store.get_message(ma)
    assert m["status"] == "approved" and m["approved_by"] == "human" and m["batch_id"]
    assert store.get_message(mb)["status"] == "pending_review"  # QC-Mängel nie in der Charge


def test_approve_by_batch(cli_env):
    store = cli_env
    _, a = make_person(store)
    _, b = make_person(store, name="Eva Weber", salutation="Frau", email="e@w.de", linkedin=None,
                       company="Weber", domain="weber.de")
    ma = make_message(store, a, batch_id="b1")
    mb = make_message(store, b, batch_id="b2")
    listing = CliRunner().invoke(app, ["approve"])
    assert "b1: 1" in listing.output and "b2: 1" in listing.output
    r = CliRunner().invoke(app, ["approve", "--batch", "b1"], input="FREIGEBEN 1\n")
    assert r.exit_code == 0, r.output
    assert store.get_message(ma)["status"] == "approved" and store.get_message(mb)["status"] == "pending_review"


def test_send_dry_run_without_smtp(cli_env):
    store = cli_env
    _, a = make_person(store)
    ma = make_message(store, a)
    from sellspecht.outreach.approval import approve
    approve(store, ma, "human")
    r = CliRunner().invoke(app, ["send", "--dry-run"])
    assert store.get_message(ma)["status"] == "approved"
    assert "SMTP nicht eingerichtet" in r.output or "Versandfenster" in r.output
