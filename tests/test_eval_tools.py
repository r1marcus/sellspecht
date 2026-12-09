# SPDX-License-Identifier: AGPL-3.0-or-later
import csv
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sellspecht.evaluation.labels import import_labels, labels_for, parse_judgement
from sellspecht.evaluation.report import evaluate, format_report
from sellspecht.evaluation.sample import SAMPLE_COLUMNS, draw_sample, write_sample

PROFILE_PATH = Path(__file__).parent.parent / "profiles" / "beispiel.yaml"


def _breakdown(branche: str, points: int, signals=()):
    return {"fit": {"branche": {"row": branche, "label": branche.title(), "points": points, "evidence": "x"},
                    "deductions": [], "total": points},
            "intent_contributions": [{"code": s, "contribution": 0.3} for s in signals],
            "note": "", "disqualified": False}


def _scored(store, name, domain, priority, branche="maschinenbau", points=30, signals=(), status="scored"):
    cid, _ = store.upsert_company(name, domain, source="t")
    store.update_company(cid, status=status, description=f"{name} beschreibung", city="Ulm")
    store.save_score(cid, fit=int(priority), intent=0, priority=priority,
                     breakdown=_breakdown(branche, points, signals), profile_version="t")
    return cid


@pytest.mark.parametrize("raw,expected", [
    ("100", 100), ("0", 0), ("73", 73), ("ja", 100), ("Eher ja", 67), ("eher nein", 33), ("NEIN", 0),
    (" ", None), ("", None),
])
def test_parse_judgement(raw, expected):
    assert parse_judgement(raw) == expected


@pytest.mark.parametrize("raw", ["101", "-1", "vielleicht"])
def test_parse_judgement_rejects(raw):
    with pytest.raises(ValueError):
        parse_judgement(raw)


def test_sample_is_stratified_without_scores(store, tmp_path):
    for i in range(30):
        _scored(store, f"Firma {i}", f"f{i}.de", priority=float(i * 3))
    rows = draw_sample(store, n=9, seed=1)
    assert len(rows) == 9
    prio = {f"f{i}.de": i * 3 for i in range(30)}
    bands = [sum(1 for r in rows if lo <= prio[r["domain"]] < hi) for lo, hi in ((0, 30), (30, 60), (60, 1000))]
    assert bands == [3, 3, 3]
    out = tmp_path / "blind.csv"
    write_sample(rows, out)
    with out.open(encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter=";")
        assert reader.fieldnames == SAMPLE_COLUMNS
        data = list(reader)
    assert all(r["urteil"] == "" for r in data)
    assert not any(k in SAMPLE_COLUMNS for k in ("fit", "intent", "priority", "begruendung"))


def test_sample_smaller_than_n_and_never_overwrites(store, tmp_path):
    _scored(store, "A", "a.de", 50)
    assert len(draw_sample(store, n=30, seed=1)) == 1
    out = tmp_path / "blind.csv"
    out.write_text("vorhanden", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_sample([], out)
    assert out.read_text(encoding="utf-8") == "vorhanden"


def test_sample_escapes_formulas(store, tmp_path):
    _scored(store, "=HYPERLINK(1)", "evil.de", 50)
    out = tmp_path / "s.csv"
    write_sample(draw_sample(store, n=5, seed=1), out)
    assert "'=HYPERLINK" in out.read_text(encoding="utf-8-sig")


def test_import_labels_by_domain_and_reimport_replaces(store, tmp_path):
    _scored(store, "A", "a.de", 80)
    p = tmp_path / "u.csv"
    p.write_text("domain;name;urteil\nhttps://www.a.de/;A;eher ja\nunbekannt.de;X;nein\nb.de;B;\n",
                 encoding="utf-8")
    res = import_labels(store, p, source="blind")
    assert res == {"imported": 2, "unknown_domain": 1, "empty": 1, "invalid": 0}
    labels = labels_for(store, "blind")
    a = next(lbl for lbl in labels if lbl["domain"] == "a.de")
    assert a["label"] == 67 and a["company_id"]
    p.write_text("website,urteil\na.de,20\n", encoding="utf-8")
    import_labels(store, p, source="blind")
    a = [lbl for lbl in labels_for(store, "blind") if lbl["domain"] == "a.de"]
    assert len(a) == 1 and a[0]["label"] == 20
    assert labels_for(store, "crm") == []


def test_import_labels_counts_invalid_and_requires_columns(store, tmp_path):
    p = tmp_path / "u.csv"
    p.write_text("domain;urteil\na.de;vielleicht\n", encoding="utf-8")
    assert import_labels(store, p, source="x")["invalid"] == 1
    p.write_text("foo;bar\n1;2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="domain"):
        import_labels(store, p, source="x")


def _labelled_set(store):
    # Score und Urteil stimmen gut überein – bis auf zwei Ausreißer in Branche "lohnfertigung"
    data = [("a", 90, 100), ("b", 80, 100), ("c", 70, 67), ("d", 60, 67), ("e", 50, 33), ("f", 40, 33),
            ("g", 30, 0), ("h", 20, 0), ("i", 10, 0)]
    for name, prio, label in data:
        _scored(store, name.upper(), f"{name}.de", prio)
        store_label(store, f"{name}.de", label)
    for name, prio, label in (("x", 85, 0), ("y", 75, 0), ("z", 65, 0)):
        _scored(store, name.upper(), f"{name}.de", prio, branche="lohnfertigung", points=15,
                signals=("wachstum",))
        store_label(store, f"{name}.de", label)


def store_label(store, domain, label, source="blind"):
    from sellspecht.evaluation.labels import upsert_label
    upsert_label(store, domain, label, source)


def test_evaluate_metrics_deviations_and_hints(store):
    _labelled_set(store)
    rep = evaluate(store, source="blind")
    assert rep.n == 12
    assert rep.spearman is not None and 0 < rep.spearman < 1
    assert rep.precision[10] == pytest.approx(0.4)  # top 10: a,b,c,d + 3 Ausreißer + e,f,g → 4 gut
    assert rep.precision[20] is None
    assert len(rep.terciles) == 3 and rep.terciles[0] >= rep.terciles[2]
    top = rep.deviations[0]
    assert top["domain"] in ("x.de", "y.de") and "Lohnfertigung" in top["reason"]
    assert any("branche/lohnfertigung" in h for h in rep.hints)
    assert any("wachstum" in h for h in rep.hints)
    text = format_report(rep)
    assert "Spearman" in text and "Precision@10" in text and "nur Hinweise" in text


def test_evaluate_without_labels(store):
    rep = evaluate(store, source="blind")
    assert rep.n == 0
    assert "Keine Urteile" in format_report(rep)


def test_cli_sample_labels_eval_roundtrip(tmp_path, monkeypatch):
    from sellspecht.cli import app
    from sellspecht.db.store import Store, make_engine

    db = tmp_path / "a.db"
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{db}")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(PROFILE_PATH))
    store = Store(make_engine(f"sqlite:///{db}"), "default")
    store.init_schema()
    for i in range(6):
        _scored(store, f"F{i}", f"f{i}.de", float(i * 10))
    out = tmp_path / "blind.csv"
    r = CliRunner().invoke(app, ["sample", "--n", "6", "--out", str(out), "--seed", "3"])
    assert r.exit_code == 0, r.output
    rows = list(csv.DictReader(out.open(encoding="utf-8-sig"), delimiter=";"))
    for row in rows:
        row["urteil"] = str(int(row["domain"][1]) * 20)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SAMPLE_COLUMNS, delimiter=";")
        w.writeheader()
        w.writerows(rows)
    r = CliRunner().invoke(app, ["labels", "import", str(out), "--source", "blind"])
    assert r.exit_code == 0 and "6 Urteile" in r.output, r.output
    r = CliRunner().invoke(app, ["eval", "--source", "blind"])
    assert r.exit_code == 0, r.output
    assert "Spearman: +1.00" in r.output
    r = CliRunner().invoke(app, ["sample", "--out", str(out)])
    assert r.exit_code == 1 and "existiert" in r.output
