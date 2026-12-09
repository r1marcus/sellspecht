# SPDX-License-Identifier: AGPL-3.0-or-later
"""Firmenlisten aus CSV übernehmen (Messe-Ausstellerlisten, eigene Exporte …)."""

import csv
from pathlib import Path

from sellspecht.db.store import Store
from sellspecht.runs import PhaseResult

ALIASES = {
    "name": ("name", "firma", "firmenname", "unternehmen", "company"),
    "website": ("website", "url", "domain", "homepage", "webseite", "internet"),
    "postal_code": ("plz", "postleitzahl", "zip", "postal_code"),
    "city": ("ort", "stadt", "city"),
    "country": ("land", "country"),
}


def _detect(header: list[str]) -> dict[str, str]:
    lowered = {h.strip().lower(): h for h in header}
    return {field: lowered[a] for field, aliases in ALIASES.items() for a in aliases if a in lowered}


def import_csv(store: Store, path: str | Path, mapping: dict[str, str] | None = None) -> PhaseResult:
    raw = Path(path).read_text(encoding="utf-8-sig")
    dialect = csv.Sniffer().sniff(raw.splitlines()[0], delimiters=";,\t")
    reader = csv.DictReader(raw.splitlines(), dialect=dialect)
    cols = mapping or _detect(reader.fieldnames or [])
    new = duplicate = skipped = 0
    for row in reader:
        get = lambda f: (row.get(cols[f]) or "").strip() if f in cols else ""  # noqa: E731
        name, website = get("name"), get("website")
        if not name and not website:
            skipped += 1
            continue
        extra = {k: get(k) for k in ("postal_code", "city") if get(k)}
        if get("country") and len(get("country")) == 2:
            extra["country"] = get("country").upper()
        _, created = store.upsert_company(name or website, website or None, source="csv", **extra)
        new, duplicate = (new + 1, duplicate) if created else (new, duplicate + 1)
    return PhaseResult("work", "import_csv", "ok", str(path), {"new": new, "duplicate": duplicate, "skipped": skipped})
