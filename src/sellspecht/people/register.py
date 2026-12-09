# SPDX-License-Identifier: AGPL-3.0-or-later
"""Einhängepunkt der Stufe 2 in Daemon und Kommandozeile (siehe sellspecht/plugins.py)."""

import time

from sellspecht.people import repo
from sellspecht.people.email import get_mx_checker, verify_person
from sellspecht.people.find import find_people
from sellspecht.plugins import Action
from sellspecht.runs import PhaseResult

FIND_BATCH = 5  # je Firma mehrere Seiten, Suchen und Modellaufrufe: kleiner Stapel
VERIFY_BATCH = 20


def _find_has_work(ctx) -> bool:
    return bool(repo.companies_needing_people(ctx.store, ctx.profile, 1))


def _find_run(ctx, deadline: float, record) -> None:
    for company in repo.companies_needing_people(ctx.store, ctx.profile, FIND_BATCH):
        if time.monotonic() > deadline:
            record(PhaseResult("work", "find_people", "skipped", "Zeitgrenze des Zyklus erreicht"))
            return
        cid = company["company_id"]
        try:
            result = find_people(ctx.store, ctx.thinker, ctx.search, ctx.profile, cid, fetcher=ctx.fetcher)
        except Exception as e:  # noqa: BLE001 – eine Firma darf den Zyklus nie abbrechen
            ctx.store.mark_failure(cid, "find_people", f"unerwarteter Fehler: {e!r}", retry_hours=6)
            result = PhaseResult("work", "find_people", "red", f"{company['name']}: unerwarteter Fehler: {e!r}")
        record(result)


def _verify_has_work(ctx) -> bool:
    return bool(repo.people_needing_email(ctx.store, ctx.profile, 1))


def _verify_run(ctx, deadline: float, record) -> None:
    mx = get_mx_checker()
    for person in repo.people_needing_email(ctx.store, ctx.profile, VERIFY_BATCH):
        if time.monotonic() > deadline:
            record(PhaseResult("work", "verify_email", "skipped", "Zeitgrenze des Zyklus erreicht"))
            return
        try:
            result = verify_person(ctx.store, ctx.profile, person["person_id"], mx)
        except Exception as e:  # noqa: BLE001
            repo.set_email_retry(ctx.store, person["person_id"])
            result = PhaseResult("work", "verify_email", "red", f"{person['full_name']}: unerwarteter Fehler: {e!r}")
        record(result)


def register_actions(reg) -> None:
    reg.add_action(Action("find_people", 40, ("llm", "search"), _find_has_work, _find_run))
    reg.add_action(Action("verify_email", 45, (), _verify_has_work, _verify_run))


def register_cli(app) -> None:
    import typer

    @app.command("people")
    def people_cmd(domain: str = typer.Argument(..., help="Domain der Firma, z. B. beispiel.de")) -> None:
        """Gefundene Ansprechpartner einer Firma, sortiert nach Personen-Score."""
        from sellspecht.cli import _store
        from sellspecht.config import Settings

        store = _store(Settings())
        store.init_schema()
        company = repo.company_by_domain(store, domain)
        if not company:
            typer.echo(f"✗ Firma mit Domain {domain} nicht gefunden")
            raise typer.Exit(1)
        people = sorted(store.people_for(company["company_id"]),
                        key=lambda p: (-(p["person_score"] or 0), p["full_name"]))
        typer.echo(f"{company['name']} ({company['domain']}) – {len(people)} Personen")
        for p in people:
            anrede = f"{p['salutation']} " if p.get("salutation") else ""
            email = f"{p['email']} [{p['email_status']}]" if p.get("email") else f"– [{p['email_status']}]"
            typer.echo(f"  {p['person_score'] if p['person_score'] is not None else '–':>3}  {anrede}{p['full_name']}"
                       f" · {p.get('role') or '–'} · {p.get('persona') or 'keine Persona'}"
                       f" · {p.get('decision_level') or '–'} · {email} · {p.get('linkedin_url') or '–'}"
                       f" · Quelle {p['source']}")
