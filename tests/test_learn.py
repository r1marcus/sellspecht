# SPDX-License-Identifier: AGPL-3.0-or-later
import uuid
from datetime import UTC, datetime

import yaml
from sqlalchemy import insert
from typer.testing import CliRunner

from sellspecht.db import schema as t
from sellspecht.learn.lift import LearnResult, learn, lift_table, render_yaml, Case
from test_daemon import PROFILE


def contacted(store, i, signal, row, success, label=None):
    cid, _ = store.upsert_company(f"F{i}", f"f{i}.de", source="t")
    if signal:
        store.add_observation(cid, "stelle_service", "x", 0.9, None, "t", None)
    store.save_score(cid, 50, 50, 50.0, {"fit": {"branche": {"row": row, "label": row, "points": 1}}}, "v")
    pid = store.add_person(cid, "P", "t")
    mid = store.create_message(pid, "email", "first", "x")
    store.set_message_status(mid, "sent")
    if success:
        with store.engine.begin() as c:
            c.execute(insert(t.events).values(
                event_id=str(uuid.uuid4()), workspace_id=store.ws, company_id=cid, person_id=pid, channel="email",
                kind="reply", sentiment="positive", occurred_at=datetime.now(UTC)))
    if label is not None:
        with store.engine.begin() as c:
            c.execute(insert(t.labels).values(label_id=str(uuid.uuid4()), workspace_id=store.ws, company_id=cid,
                                              label=label, source="t"))
    return cid


def seed(store):
    """mit Signal: 15 Firmen, 10 Erfolge; ohne: 25 Firmen, 2 Erfolge."""
    for i in range(15):
        contacted(store, i, True, "maschinenbau", i < 10)
    for i in range(15, 40):
        contacted(store, i, False, "sonstige", i < 17)


def test_too_little_data_is_honest(store):
    for i in range(6):
        contacted(store, i, i % 2 == 0, "sonstige", i == 0)
    r = learn(store, PROFILE, min_events=20)
    assert r.status == "zu_wenig_daten" and r.proposals == []
    assert any("zu wenig Daten" in m for m in r.messages)
    assert "zu wenig Daten" in render_yaml(r, "v1")


def test_lift_proposals(store):
    seed(store)
    r = learn(store, PROFILE, min_events=10)
    assert r.status == "ok"
    p = {x.path: x for x in r.proposals}
    sig = p["signals.stelle_service.weight"]
    assert sig.proposed > sig.current == 0.8 and sig.proposed <= 1.0
    assert (sig.n_with, sig.s_with, sig.n_without, sig.s_without) == (15, 10, 25, 2)
    assert sig.lift > 1.5
    row = p["fit.components.branche.rows.maschinenbau.points"]
    assert row.proposed > row.current
    down = p["fit.components.branche.rows.sonstige.points"]
    assert down.proposed < down.current


def test_laplace_and_min_group():
    cases = [Case(str(i), {"a"}, True) for i in range(3)] + [Case(str(i + 9), set(), False) for i in range(20)]
    assert lift_table(cases) == {}  # nur 3 Firmen mit Merkmal
    cases = [Case(str(i), {"a"}, True) for i in range(5)] + [Case(str(i + 9), set(), False) for i in range(5)]
    lift = lift_table(cases)["a"]["lift"]
    assert abs(lift - (6 / 7) / (1 / 7)) < 1e-9  # geglättet, nicht unendlich


def test_yaml_output_has_reason_and_sample(store):
    seed(store)
    text = render_yaml(learn(store, PROFILE, 10), PROFILE.version)
    assert text.startswith("# VORSCHLAG")
    doc = yaml.safe_load(text)
    ch = doc["aenderungen"][0]
    assert {"pfad", "von", "nach", "begruendung", "stichprobe", "lift"} <= set(ch)


def test_labels_used_and_conflict_dropped(store):
    seed(store)
    # Labels widersprechen den Ereignissen beim Signal: Firmen mit Signal schlecht, ohne gut
    with store.engine.begin() as c:
        c.execute(t.labels.insert().values(label_id="x", workspace_id="other", company_id=None, label=1, source="t"))
    for cid_row in store.list_companies():
        has = bool(store.observations_for(cid_row["company_id"]))
        with store.engine.begin() as c:
            c.execute(insert(t.labels).values(label_id=str(uuid.uuid4()), workspace_id=store.ws,
                                              company_id=cid_row["company_id"], label=20 if has else 90, source="t"))
    r = learn(store, PROFILE, 10)
    assert "signals.stelle_service.weight" not in {p.path for p in r.proposals}
    assert any("widersprechen" in m for m in r.messages)


def test_cli_never_changes_profile(store, tmp_path, monkeypatch):
    from sellspecht.cli import app
    db = tmp_path / "a.db"
    prof = tmp_path / "p.yaml"
    prof.write_text(open("profiles/beispiel.yaml", encoding="utf-8").read(), encoding="utf-8")
    before = prof.read_text(encoding="utf-8")
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{db}")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(prof))
    out = tmp_path / "v.yaml"
    res = CliRunner().invoke(app, ["learn", "--out", str(out)])
    assert res.exit_code == 0 and "zu wenig Daten" in out.read_text(encoding="utf-8")
    assert prof.read_text(encoding="utf-8") == before
    res = CliRunner().invoke(app, ["learn", "--out", str(prof)])
    assert res.exit_code == 1 and prof.read_text(encoding="utf-8") == before
