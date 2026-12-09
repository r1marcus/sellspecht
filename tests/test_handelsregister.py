# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from sellspecht.handelsregister.plausibility import check_register, legal_form_from_name, normalize_register_number
from sellspecht.handelsregister.source import RegisterRecord, RegisterSourceError, Throttle


@pytest.mark.parametrize("raw,expected", [
    ("HRB 123456", "HRB 123456"), ("HRB123456", "HRB 123456"), ("hrb 12345 B", "HRB 12345 B"),
    ("HRA 7001", "HRA 7001"), ("GnR 312", "GnR 312"), ("VR 4711", "VR 4711"), ("PR 12", "PR 12"),
    ("GsR 5", "GsR 5"), ("HRB 1234567", None), ("XYZ 12", None), ("HRB", None),
])
def test_normalize_register_number(raw, expected):
    assert normalize_register_number(raw) == expected


@pytest.mark.parametrize("name,form", [
    ("Muster GmbH & Co. KG", "GmbH & Co. KG"), ("Muster gGmbH", "GmbH"), ("Muster GmbH", "GmbH"),
    ("Muster UG (haftungsbeschränkt)", "UG (haftungsbeschränkt)"), ("Muster AG", "AG"),
    ("Muster KGaA", "KGaA"), ("Muster KG", "KG"), ("Muster e.K.", "e.K."), ("Muster eG", "eG"),
    ("Muster e.V.", "e.V."), ("Muster Partnerschaft mbB", "PartG"), ("Muster PartG mbB", "PartG"),
    ("Muster eGbR", "eGbR"), ("Muster GbR", "GbR"), ("Muster Maschinenbau", None),
])
def test_legal_form_from_name(name, form):
    assert legal_form_from_name(name) == form


def _company(**kw):
    base = {"name": "Muster Maschinenbau GmbH", "legal_form": "GmbH", "register_court": "Ulm",
            "register_number": "HRB 123456"}
    base.update(kw)
    return base


def test_plausible_gmbh():
    res = check_register(_company())
    assert res.status == "plausible" and res.notes == []


def test_number_normalized_in_updates():
    res = check_register(_company(register_number="HRB123456"))
    assert res.updates["register_number"] == "HRB 123456"


def test_wrong_register_type_for_legal_form():
    res = check_register(_company(register_number="HRA 1234"))
    assert res.status == "implausible" and any("HRB" in n for n in res.notes)


def test_kg_belongs_to_hra():
    res = check_register(_company(name="Muster GmbH & Co. KG", legal_form="GmbH & Co. KG",
                                  register_number="HRA 701234"))
    assert res.status == "plausible"


def test_name_and_impressum_legal_form_disagree():
    res = check_register(_company(name="Muster AG", legal_form="GmbH"))
    assert res.status == "implausible" and any("AG" in n and "GmbH" in n for n in res.notes)


def test_missing_court_and_bad_court():
    assert check_register(_company(register_court=None)).status == "implausible"
    res = check_register(_company(register_court="12345"))
    assert res.status == "implausible" and any("Registergericht" in n for n in res.notes)


def test_missing_register_for_gmbh_and_fill_legal_form_from_name():
    res = check_register(_company(register_number=None, register_court=None, legal_form=None))
    assert res.status == "missing" and res.updates["legal_form"] == "GmbH"
    assert any("Pflichtangabe" in n for n in res.notes)


def test_no_register_needed_for_gbr():
    res = check_register(_company(name="Muster GbR", legal_form="GbR", register_number=None, register_court=None))
    assert res.status == "plausible"


def test_malformed_number():
    res = check_register(_company(register_number="HRB 12345678"))
    assert res.status == "implausible" and any("Format" in n for n in res.notes)


# --- Schnittstelle für eine spätere Quelle -----------------------------------

class FakeSource:
    name = "fake"
    min_interval_seconds = 60.0

    def __init__(self, record=None, error=None):
        self.record, self.error, self.calls = record, error, []

    def lookup(self, court, number, name):
        self.calls.append((court, number, name))
        if self.error:
            raise RegisterSourceError(self.error)
        return self.record


def test_source_confirms_and_detects_deleted():
    ok = FakeSource(RegisterRecord(name="Muster Maschinenbau GmbH", legal_form="GmbH", court="Ulm",
                                   number="HRB 123456", status="aktiv"))
    assert check_register(_company(), source=ok).status == "plausible"
    assert ok.calls == [("Ulm", "HRB 123456", "Muster Maschinenbau GmbH")]
    gone = FakeSource(RegisterRecord(name="Muster Maschinenbau GmbH", legal_form="GmbH", court="Ulm",
                                     number="HRB 123456", status="geloescht"))
    res = check_register(_company(), source=gone)
    assert res.status == "implausible" and any("gelöscht" in n for n in res.notes)


def test_source_not_found_or_error():
    res = check_register(_company(), source=FakeSource(None))
    assert res.status == "implausible" and any("nicht gefunden" in n for n in res.notes)
    res = check_register(_company(), source=FakeSource(error="Captcha verlangt"))
    assert res.status == "plausible" and any("Captcha" in n for n in res.notes)  # nie umgehen, nur vermerken


def test_source_skipped_when_local_check_fails():
    src = FakeSource(None)
    check_register(_company(register_number="kaputt"), source=src)
    assert src.calls == []


def test_throttle_waits_min_interval():
    clock = {"t": 100.0}
    slept = []

    def sleep(s):
        slept.append(s)
        clock["t"] += s

    th = Throttle(60.0, clock=lambda: clock["t"], sleep=sleep)
    th.wait()
    clock["t"] += 10
    th.wait()
    assert slept == [pytest.approx(50.0)]


# --- Anreicherung + Daemon-Aktion --------------------------------------------

def test_action_enriches_company_once(store):
    from sellspecht.daemon import core_registry
    from sellspecht.handelsregister.register import register_actions

    reg = core_registry()
    register_actions(reg)
    action = reg.actions["register_check"]
    assert action.rank == 65 and action.requires == ()

    class Ctx:
        pass

    ctx = Ctx()
    ctx.store = store
    cid, _ = store.upsert_company("Muster AG", "muster.de", source="t")
    assert not action.has_work(ctx)  # noch nicht angereichert
    from sellspecht.db.store import now
    store.update_company(cid, status="enriched", enriched_at=now(), legal_form=None,
                         register_court="Stuttgart", register_number="HRB123")
    assert action.has_work(ctx)
    results = []
    action.run(ctx, float("inf"), results.append)
    c = store.get_company(cid)
    assert c["register_status"] == "plausible" and c["legal_form"] == "AG"
    assert c["register_number"] == "HRB 123" and c["register_checked_at"] is not None
    assert results and results[0].status == "ok"
    assert not action.has_work(ctx)


def test_register_columns_migrate_onto_old_db(tmp_path):
    from sqlalchemy import create_engine, inspect, text

    from sellspecht.db.store import Store, make_engine

    url = f"sqlite:///{tmp_path}/alt.db"
    Store(make_engine(url), "w").init_schema()
    raw = create_engine(url)
    with raw.begin() as c:  # Stand vor Stufe 1b nachbauen
        for col in ("register_checked_at", "register_status", "register_notes"):
            c.execute(text(f"ALTER TABLE companies DROP COLUMN {col}"))
    assert "register_status" not in {c["name"] for c in inspect(raw).get_columns("companies")}
    Store(make_engine(url), "w").init_schema()
    cols = {c["name"] for c in inspect(raw).get_columns("companies")}
    assert {"register_checked_at", "register_status", "register_notes"} <= cols


def test_cli_register_check_lists_implausible(tmp_path, monkeypatch):
    from pathlib import Path

    from typer.testing import CliRunner

    from sellspecht.cli import app
    from sellspecht.db.store import Store, make_engine, now

    db = tmp_path / "a.db"
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{db}")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(Path(__file__).parent.parent / "profiles" / "beispiel.yaml"))
    store = Store(make_engine(f"sqlite:///{db}"), "default")
    store.init_schema()
    cid, _ = store.upsert_company("Falsch GmbH", "falsch.de", source="t")
    store.update_company(cid, enriched_at=now(), legal_form="GmbH", register_court="Ulm", register_number="HRA 1")
    r = CliRunner().invoke(app, ["register-check"])
    assert r.exit_code == 0, r.output
    assert "implausible 1" in r.output and "Falsch GmbH" in r.output and "HRB" in r.output
