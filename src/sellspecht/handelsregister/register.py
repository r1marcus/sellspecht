# SPDX-License-Identifier: AGPL-3.0-or-later
"""Daemon-Aktion `register_check` (Rang 65) und CLI `sellspecht register-check`."""

import time

import typer
from sqlalchemy import select

from sellspecht.db import schema as t
from sellspecht.db.store import Store, _row, now
from sellspecht.handelsregister.plausibility import check_register
from sellspecht.plugins import Action
from sellspecht.runs import PhaseResult

RANK = 65
BATCH = 50


def companies_to_check(store: Store, limit: int) -> list[dict]:
    q = (select(t.companies).where(t.companies.c.workspace_id == store.ws, t.companies.c.enriched_at.isnot(None),
                                   t.companies.c.register_checked_at.is_(None))
         .order_by(t.companies.c.created_at).limit(limit))
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(q)]


def check_company(store: Store, company: dict, source=None) -> PhaseResult:
    res = check_register(company, source=source)
    store.update_company(company["company_id"], register_status=res.status,
                         register_notes="; ".join(res.notes) or None, register_checked_at=now(), **res.updates)
    return PhaseResult("work", "register_check", "ok", f"{company['name']}: {res.status}",
                       {"status": res.status, "notes": len(res.notes)})


def _has_work(ctx) -> bool:
    return bool(companies_to_check(ctx.store, 1))


def _run(ctx, deadline: float, record) -> None:
    for company in companies_to_check(ctx.store, BATCH):
        if time.monotonic() > deadline:
            record(PhaseResult("work", "register_check", "skipped", "Zeitgrenze des Zyklus erreicht"))
            return
        try:
            record(check_company(ctx.store, company))
        except Exception as e:  # noqa: BLE001 – eine Firma darf den Zyklus nie abbrechen
            record(PhaseResult("work", "register_check", "red", f"{company['name']}: unerwarteter Fehler: {e!r}"))


def register_actions(reg) -> None:
    reg.add_action(Action("register_check", RANK, (), _has_work, _run))


def register_cli(app: typer.Typer) -> None:
    @app.command("register-check")
    def register_check_cmd() -> None:
        """Registerangaben aller angereicherten Firmen prüfen und Auffälligkeiten zeigen (ohne Portalabruf)."""
        from collections import Counter

        from sellspecht.cli import _store
        from sellspecht.config import Settings

        store = _store(Settings())
        store.init_schema()
        while batch := companies_to_check(store, BATCH):
            for company in batch:
                check_company(store, company)
        companies = [c for c in store.list_companies() if c.get("register_status")]
        counts = Counter(c["register_status"] for c in companies)
        typer.echo("Registerangaben: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "keine geprüft"))
        for c in companies:
            if c["register_status"] == "implausible":
                typer.echo(f"  ✗ {c['name']} ({c.get('domain') or '–'}): {c.get('register_notes')}")
