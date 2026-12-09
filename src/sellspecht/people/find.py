# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aktion find_people: Entscheider einer Firma finden (Impressum, Team-Seiten, Websuche), belegt und bewertet."""

from sellspecht.db.store import Store, now
from sellspecht.http import fetch
from sellspecht.llm.base import ThinkError
from sellspecht.people import repo
from sellspecht.people.extract import Candidate, Source, extract_people
from sellspecht.people.score import match_persona
from sellspecht.people.sources import collect_search, collect_site
from sellspecht.profile.model import Profile
from sellspecht.runs import PhaseResult

PARTIAL_ACCEPT_AFTER = 3  # wie signals/base.py: nach drei Versuchen Teilergebnis übernehmen, aber rot melden


def _store_candidates(store: Store, profile: Profile, company_id: str, cands: list[Candidate],
                      counts: dict) -> None:
    for cand in cands:
        persona, excluded = match_persona(profile, cand.role)
        if excluded or persona is None:
            counts["skipped_role"] += 1  # Azubi & Co. oder keine Zielrolle: nicht anlegen
            continue
        pid, status = repo.upsert_person(store, company_id, cand.name, cand.role, cand.salutation,
                                         cand.linkedin_url, cand.kind if cand.kind != "linkedin" else "linkedin")
        if status == "suppressed":
            counts["suppressed"] += 1
            continue
        counts["new" if status == "new" else "known"] += 1
        repo.add_evidence(store, company_id, pid, cand.kind, cand.url, cand.quote)
        for email in cand.emails:
            repo.add_evidence(store, company_id, pid, "email", cand.url, email)


def find_people(store: Store, thinker, search, profile: Profile, company_id: str, fetcher=fetch) -> PhaseResult:
    company = store.get_company(company_id)
    name = company["name"]
    if company.get("domain") and store.is_suppressed(domain=company["domain"]):
        store.update_company(company_id, people_checked_at=now())
        return PhaseResult("work", "find_people", "skipped", f"{name}: Domain gesperrt", {"suppressed": 1})
    counts = {"new": 0, "known": 0, "suppressed": 0, "skipped_role": 0}
    errors: list[str] = []
    succeeded = 0

    # b) Team-, Kontakt- und Impressum-Seiten
    site = collect_site(company, fetcher)
    if site.reachable:
        succeeded += 1
        for email, url in site.emails:
            repo.add_evidence(store, company_id, None, "email", url, email)
        try:
            _store_candidates(store, profile, company_id,
                              extract_people(thinker, company, site.sources, "webseiten"), counts)
        except ThinkError as e:
            errors.append(f"Sprachmodell (Webseiten): {e}")
    else:
        errors.append(site.error)

    # c) Websuche
    try:
        hits: list[Source] = collect_search(company, profile, search)
    except Exception as e:  # noqa: BLE001 – Suchausfall ist rot, nie stilles „keine Treffer“
        errors.append(f"Suche: {e}")
    else:
        succeeded += 1
        try:
            _store_candidates(store, profile, company_id, extract_people(thinker, company, hits, "suchtreffer"),
                              counts)
        except ThinkError as e:
            errors.append(f"Sprachmodell (Suche): {e}")

    # a) Impressum-Geschäftsführer (von enrich angelegt) und alles Neue bewerten
    counts["people"] = repo.rescore_company(store, profile, company_id)

    if errors:
        attempts = (company.get("failure_count") or 0) + 1
        reason = f"{name}: " + "; ".join(errors)
        if succeeded and attempts >= PARTIAL_ACCEPT_AFTER:
            store.update_company(company_id, people_checked_at=now(), last_failure=reason[:1000],
                                 last_failure_step="find_people")
            return PhaseResult("work", "find_people", "red", reason + " – Teilergebnis übernommen", counts)
        store.mark_failure(company_id, "find_people", reason, retry_hours=6)
        return PhaseResult("work", "find_people", "red", reason, counts)
    store.update_company(company_id, people_checked_at=now(), **store.clear_failure(company_id))
    return PhaseResult("work", "find_people", "ok", name, counts)
