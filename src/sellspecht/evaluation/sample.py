# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stichprobe für eine Blindbewertung: geschichtet über Prioritätsbänder, ohne Score-Spalten."""

import csv
import random
from pathlib import Path

from sellspecht.db.store import Store
from sellspecht.export import _safe_cell

SAMPLE_COLUMNS = ["domain", "name", "website", "ort", "beschreibung", "urteil", "notiz"]
BANDS = 3  # oberes, mittleres, unteres Drittel nach Priorität


def scored_companies(store: Store) -> list[tuple[dict, dict]]:
    """(Firma, letzter Score) für alle bewerteten Firmen – auch ausgeschlossene (Priorität 0)."""
    out = []
    for company in store.list_companies():
        if company["status"] not in ("scored", "disqualified") or not company.get("domain"):
            continue
        score = store.latest_score(company["company_id"])
        if score:
            out.append((company, score))
    return out


def _allocate(n: int, sizes: list[int]) -> list[int]:
    take = [0] * len(sizes)
    remaining = min(n, sum(sizes))
    while remaining:
        for i in range(len(sizes)):
            if remaining and take[i] < sizes[i]:
                take[i] += 1
                remaining -= 1
    return take


def draw_sample(store: Store, n: int = 30, seed: int | None = None) -> list[dict]:
    rng = random.Random(seed)
    items = sorted(scored_companies(store), key=lambda cs: (-cs[1]["priority"], cs[0]["domain"]))
    cuts = [round(i * len(items) / BANDS) for i in range(BANDS + 1)]
    bands = [items[a:b] for a, b in zip(cuts, cuts[1:])]
    picked = []
    for band, k in zip(bands, _allocate(n, [len(b) for b in bands])):
        picked += rng.sample(band, k)
    rng.shuffle(picked)  # Reihenfolge verrät kein Band
    return [{"domain": c["domain"], "name": c["name"], "website": c.get("website") or "",
             "ort": c.get("city") or "", "beschreibung": (c.get("description") or "")[:300],
             "urteil": "", "notiz": ""} for c, _ in picked]


def write_sample(rows: list[dict], path: str | Path) -> None:
    """Schreibt die CSV (; für Excel). Überschreibt nie eine bestehende Datei."""
    with Path(path).open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SAMPLE_COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows({k: _safe_cell(v) for k, v in row.items()} for row in rows)
