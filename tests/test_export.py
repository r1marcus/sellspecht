# SPDX-License-Identifier: AGPL-3.0-or-later
import csv
import json

from sellspecht.export import export


def _seed(store):
    store.register_signal_codes({"stelle_service": "Service-Stelle"})
    rows = [("Müller Maschinenbau", "mueller.de", 90, 60.0, "scored"), ("B AG", "b.de", 70, 80.0, "scored"),
            ("C KG", "c.de", 50, 30.0, "scored"), ("Weg GmbH", "weg.de", 0, 0.0, "disqualified")]
    for name, web, fit, prio, status in rows:
        cid, _ = store.upsert_company(name, web, source="t", city="VS")
        bd = {"fit": {"branche": {"label": "Maschinenbau", "points": 30}, "deductions": [], "total": fit},
              "intent_contributions": [{"code": "stelle_service", "evidence_url": "https://x/j", "contribution": 0.4}]}
        store.save_score(cid, fit, 40, prio, bd, "v1")
        store.update_company(cid, status=status)
        if name.startswith("Müller"):
            store.add_person(cid, full_name="Max Muster", role="Geschäftsführer", source="impressum")


def test_csv_order_and_umlaut(store, tmp_path):
    _seed(store)
    p = tmp_path / "out.csv"
    assert export(store, p, "csv") == 3
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(p.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))
    assert [r["name"] for r in rows] == ["B AG", "Müller Maschinenbau", "C KG"]
    m = rows[1]
    assert m["geschaeftsfuehrer"] == "Max Muster" and "stelle_service" in m["top_signale"]
    assert "Maschinenbau (30)" in m["begruendung"]


def test_json_min_priority(store, tmp_path):
    _seed(store)
    p = tmp_path / "out.json"
    assert export(store, p, "json", min_priority=50) == 2
    assert {d["name"] for d in json.loads(p.read_text())} == {"B AG", "Müller Maschinenbau"}
