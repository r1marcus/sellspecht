# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bewertete Firmen exportieren – als CSV (Excel-tauglich) oder JSON."""

import csv
import json
from pathlib import Path
from typing import Literal

from sellspecht.db.store import Store

COLUMNS = ["name", "website", "city", "postal_code", "country", "fit", "intent", "priority", "status",
           "geschaeftsfuehrer", "ansprechpartner", "top_signale", "begruendung"]


def _reason(breakdown: dict) -> str:
    fit = breakdown.get("fit", {})
    parts = [f"{v['label']} ({v['points']})" for k, v in fit.items()
             if isinstance(v, dict) and "points" in v and k not in ("deductions",)]
    parts += [f"{d['label']} ({d['points']})" for d in fit.get("deductions", [])]
    if breakdown.get("note"):
        parts.append(breakdown["note"])
    return ", ".join(parts)


def rows(store: Store, min_priority: float = 0) -> list[dict]:
    out = []
    for company in store.list_companies(status="scored"):
        score = store.latest_score(company["company_id"])
        if not score or score["priority"] < min_priority:
            continue
        bd = score["breakdown"]
        signals = [f"{c['code']} {c.get('evidence_url') or ''}".strip() for c in bd.get("intent_contributions", [])[:3]]
        people = store.people_for(company["company_id"])
        directors = [p["full_name"] for p in people if p.get("role") == "Geschäftsführer"]
        out.append({"name": company["name"], "website": company["website"] or "", "city": company["city"] or "",
                    "postal_code": company["postal_code"] or "", "country": company["country"] or "",
                    "fit": score["fit"], "intent": score["intent"], "priority": score["priority"],
                    "status": company["status"], "geschaeftsfuehrer": "; ".join(directors),
                    "ansprechpartner": _contacts(people),
                    "top_signale": " | ".join(signals), "begruendung": _reason(bd)})
    out.sort(key=lambda r: -r["priority"])
    return out


def _contacts(people: list[dict], n: int = 3) -> str:
    """Beste Ansprechpartner: Anrede Name (Rolle) E-Mail [Status] LinkedIn."""
    ranked = sorted(people, key=lambda p: -(p.get("person_score") or 0))[:n]
    out = []
    for p in ranked:
        parts = [" ".join(x for x in (p.get("salutation"), p["full_name"]) if x)]
        if p.get("role"):
            parts.append(f"({p['role']})")
        if p.get("email"):
            status = p.get("email_status")
            parts.append(p["email"] + ("" if status in ("found", "verified") else f" [{status}]"))
        if p.get("linkedin_url"):
            parts.append(p["linkedin_url"])
        out.append(" ".join(parts))
    return " | ".join(out)


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value):
    """Schutz vor Formel-Injection in Excel: Firmennamen stammen aus fremden Websites."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def export(store: Store, path: str | Path, fmt: Literal["csv", "json"] = "csv", min_priority: float = 0) -> int:
    data = rows(store, min_priority)
    path = Path(path)
    if fmt == "json":
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS, delimiter=";")
            writer.writeheader()
            writer.writerows({k: _safe_cell(v) for k, v in row.items()} for row in data)
    return len(data)
