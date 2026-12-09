# SPDX-License-Identifier: AGPL-3.0-or-later
"""Menschliche Urteile (Tabelle `labels`) aus einer CSV übernehmen. Zuordnung über die Domain.

Die Quelle ist frei wählbar (`blind`, `crm`, …). Woher die CSV stammt, ist Sache des Nutzers –
im Kern gibt es bewusst keinen Anschluss an ein bestimmtes CRM.
"""

import csv
import uuid
from pathlib import Path

from sqlalchemy import insert, select, update

from sellspecht.db import schema as t
from sellspecht.db.store import Store, _row, now
from sellspecht.normalize import normalize_domain

WORDS = {"ja": 100, "eher ja": 67, "eher nein": 33, "nein": 0, "yes": 100, "no": 0}
_DOMAIN_COLS = ("domain", "website", "url", "webseite")
_LABEL_COLS = ("urteil", "label", "bewertung")
_NOTE_COLS = ("notiz", "note", "kommentar")


def parse_judgement(raw: str | None) -> int | None:
    """0–100 oder ja / eher ja / eher nein / nein. Leer → None. Sonst ValueError."""
    value = " ".join((raw or "").strip().lower().split())
    if not value:
        return None
    if value in WORDS:
        return WORDS[value]
    try:
        number = float(value.replace(",", "."))
    except ValueError:
        raise ValueError(f"Urteil nicht lesbar: {raw!r} (0–100 oder ja/eher ja/eher nein/nein)") from None
    if not 0 <= number <= 100:
        raise ValueError(f"Urteil außerhalb 0–100: {raw!r}")
    return round(number)


def upsert_label(store: Store, domain: str, label: int, source: str, note: str | None = None) -> str:
    """Ein Urteil je (Quelle, Domain); erneuter Import ersetzt es."""
    dom = normalize_domain(domain)
    if not dom:
        raise ValueError(f"keine gültige Domain: {domain!r}")
    with store.engine.begin() as c:
        cid = c.execute(select(t.companies.c.company_id).where(
            t.companies.c.workspace_id == store.ws, t.companies.c.domain == dom)).scalar()
        existing = c.execute(select(t.labels.c.label_id).where(
            t.labels.c.workspace_id == store.ws, t.labels.c.source == source, t.labels.c.domain == dom)).scalar()
        if existing:
            c.execute(update(t.labels).where(t.labels.c.label_id == existing).values(
                label=label, note=note, company_id=cid, updated_at=now()))
            return existing
        lid = str(uuid.uuid4())
        c.execute(insert(t.labels).values(label_id=lid, workspace_id=store.ws, company_id=cid, domain=dom,
                                          label=label, source=source, note=note))
        return lid


def labels_for(store: Store, source: str | None = None) -> list[dict]:
    q = select(t.labels).where(t.labels.c.workspace_id == store.ws)
    if source:
        q = q.where(t.labels.c.source == source)
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(q)]


def _pick(fieldnames: list[str], wanted: tuple[str, ...]) -> str | None:
    lower = {f.strip().lower(): f for f in fieldnames if f}
    return next((lower[w] for w in wanted if w in lower), None)


def read_csv(path: str | Path) -> tuple[list[dict], list[str]]:
    text = Path(path).read_text(encoding="utf-8-sig")
    first = text.splitlines()[0] if text else ""
    delimiter = max((";", ",", "\t"), key=first.count)
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    return list(reader), list(reader.fieldnames or [])


def import_labels(store: Store, path: str | Path, source: str) -> dict[str, int]:
    rows, fields = read_csv(path)
    dcol, lcol, ncol = _pick(fields, _DOMAIN_COLS), _pick(fields, _LABEL_COLS), _pick(fields, _NOTE_COLS)
    if not dcol or not lcol:
        raise ValueError(f"CSV braucht die Spalten domain (oder website) und urteil – gefunden: {fields}")
    counts = {"imported": 0, "unknown_domain": 0, "empty": 0, "invalid": 0}
    for row in rows:
        try:
            label = parse_judgement(row.get(lcol))
        except ValueError:
            counts["invalid"] += 1
            continue
        if label is None:
            counts["empty"] += 1
            continue
        domain = normalize_domain(row.get(dcol) or "")
        if not domain:
            counts["invalid"] += 1
            continue
        note = (row.get(ncol) or "").strip() or None if ncol else None
        upsert_label(store, domain, label, source, note)
        counts["imported"] += 1
        if not store_has_domain(store, domain):  # Urteil bleibt gespeichert, zählt erst nach Import der Firma
            counts["unknown_domain"] += 1
    return counts


def store_has_domain(store: Store, domain: str) -> bool:
    with store.engine.connect() as c:
        return c.execute(select(t.companies.c.company_id).where(
            t.companies.c.workspace_id == store.ws, t.companies.c.domain == domain)).first() is not None
