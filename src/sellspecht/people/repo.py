# SPDX-License-Identifier: AGPL-3.0-or-later
"""Datenzugriff der Stufe 2 (Personen, Belege). Funktionen mit `store` als erstem Argument."""

import uuid
from datetime import timedelta

from sqlalchemy import insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from sellspecht.db import schema as t
from sellspecht.db.store import MAX_ATTEMPTS, Store, _row, now
from sellspecht.normalize import normalize_domain, normalize_email, normalize_linkedin
from sellspecht.people.names import name_key, split_name
from sellspecht.people.score import EVIDENCE_BONUS, match_persona, score_person
from sellspecht.profile.model import Profile

_UPDATABLE = {c.name for c in t.people.c} - {"person_id", "workspace_id", "created_at"}


# --- Auswahl der Arbeit ---------------------------------------------------------------------------------
def companies_needing_people(store: Store, profile: Profile, limit: int) -> list[dict]:
    """Bewertete Firmen mit Fit >= Schwelle, deren Personensuche fehlt oder veraltet ist."""
    if not profile.personas.roles:
        return []
    cutoff = now() - timedelta(days=profile.personas.recheck_days)
    q = (select(t.companies).where(
        t.companies.c.workspace_id == store.ws, t.companies.c.status == "scored",
        t.companies.c.failure_count < MAX_ATTEMPTS,
        or_(t.companies.c.people_checked_at.is_(None), t.companies.c.people_checked_at < cutoff),
        or_(t.companies.c.retry_after.is_(None), t.companies.c.retry_after <= now()))
        .order_by(t.companies.c.people_checked_at.is_(None).desc(), t.companies.c.created_at))
    out: list[dict] = []
    with store.engine.connect() as c:
        rows = [_row(r) for r in c.execute(q)]
    for company in rows:
        score = store.latest_score(company["company_id"])
        if not score or score["fit"] < profile.priority.min_fit_for_stock:
            continue
        if company.get("domain") and store.is_suppressed(domain=company["domain"]):
            continue
        out.append(company)
        if len(out) >= limit:
            break
    return out


def _retry_key(person_id: str) -> str:
    return f"vemail:{person_id}"


def set_email_retry(store: Store, person_id: str, hours: int = 6) -> None:
    store.set_setting(_retry_key(person_id), (now() + timedelta(hours=hours)).isoformat())


def people_needing_email(store: Store, profile: Profile, limit: int) -> list[dict]:
    q = (select(t.people).where(
        t.people.c.workspace_id == store.ws, t.people.c.person_score >= profile.personas.min_email_score,
        t.people.c.email_checked_at.is_(None)).order_by(t.people.c.person_score.desc(), t.people.c.created_at))
    out: list[dict] = []
    with store.engine.connect() as c:
        rows = [_row(r) for r in c.execute(q)]
    from datetime import datetime
    for p in rows:
        until = store.get_setting(_retry_key(p["person_id"]))
        if until and datetime.fromisoformat(until) > now():
            continue
        out.append(p)
        if len(out) >= limit:
            break
    return out


# --- Personen -----------------------------------------------------------------------------------------
def update_person(store: Store, person_id: str, **fields) -> None:
    Store._check_fields(fields, _UPDATABLE)
    if "email" in fields:
        fields["email"] = normalize_email(fields["email"])
    if "linkedin_url" in fields:
        fields["linkedin_url"] = normalize_linkedin(fields["linkedin_url"])
    fields["updated_at"] = now()
    with store.engine.begin() as c:
        c.execute(update(t.people).where(t.people.c.workspace_id == store.ws,
                                         t.people.c.person_id == person_id).values(**fields))


def get_person(store: Store, person_id: str) -> dict:
    with store.engine.connect() as c:
        return _row(c.execute(select(t.people).where(t.people.c.workspace_id == store.ws,
                                                     t.people.c.person_id == person_id)).one())


def _try_update(store: Store, person_id: str, **fields) -> bool:
    try:
        update_person(store, person_id, **fields)
        return True
    except IntegrityError:  # Unique-Index (LinkedIn/E-Mail gehört schon jemandem): Feld weglassen
        return False


def upsert_person(store: Store, company_id: str, full_name: str, role: str | None, salutation: str | None,
                  linkedin_url: str | None, source: str) -> tuple[str | None, str]:
    """(person_id, 'new' | 'existing' | 'suppressed'). Gesperrte Personen werden nie angelegt."""
    linkedin = normalize_linkedin(linkedin_url)
    if linkedin and store.is_suppressed(linkedin=linkedin):
        return None, "suppressed"
    company = store.get_company(company_id)
    if company.get("domain") and store.is_suppressed(domain=company["domain"]):
        return None, "suppressed"
    key = name_key(full_name)
    existing = next((p for p in store.people_for(company_id)
                     if p["full_name"].strip() == full_name.strip() or (key and name_key(p["full_name"]) == key)),
                    None)
    if existing:
        gaps = {}
        if role and not existing.get("role"):
            gaps["role"] = role
        if salutation and not existing.get("salutation"):
            gaps["salutation"] = salutation
        if gaps:
            update_person(store, existing["person_id"], **gaps)
        if linkedin and not existing.get("linkedin_url"):
            _try_update(store, existing["person_id"], linkedin_url=linkedin)
        return existing["person_id"], "existing"
    first, last = split_name(full_name)
    fields = {"first_name": first, "last_name": last, "role": role, "salutation": salutation}
    try:
        pid = store.add_person(company_id, full_name, source, linkedin_url=linkedin, **fields)
    except IntegrityError:
        pid = store.add_person(company_id, full_name, source, **fields)  # LinkedIn-URL gehört schon einer anderen
    return pid, "new"


def rescore_company(store: Store, profile: Profile, company_id: str) -> int:
    """Personen-Score und Persona für alle Personen der Firma neu berechnen. Liefert die Zahl der Personen."""
    evidence: dict[str, set[str]] = {}
    for ev in evidence_for(store, company_id):
        if ev["person_id"] and ev["kind"] in EVIDENCE_BONUS:
            evidence.setdefault(ev["person_id"], set()).add(ev["kind"])
    people = store.people_for(company_id)
    for p in people:
        kinds = set(evidence.get(p["person_id"], set()))
        if p["source"] in EVIDENCE_BONUS:
            kinds.add(p["source"])
        persona, _excluded = match_persona(profile, p.get("role"))
        update_person(store, p["person_id"], person_score=score_person(persona, kinds),
                      persona=persona.id if persona else None,
                      decision_level=persona.decision_level if persona else None)
    return len(people)


# --- Belege ---------------------------------------------------------------------------------------------
def add_evidence(store: Store, company_id: str, person_id: str | None, kind: str, url: str | None,
                 quote: str) -> bool:
    quote = quote.strip()[:500]
    for ev in evidence_for(store, company_id):
        if ev["kind"] == kind and ev["quote"] == quote and ev["person_id"] == person_id:
            return False
    try:
        with store.engine.begin() as c:
            c.execute(insert(t.people_evidence).values(
                evidence_id=str(uuid.uuid4()), workspace_id=store.ws, company_id=company_id, person_id=person_id,
                kind=kind, url=url, quote=quote))
    except IntegrityError:
        return False
    return True


def evidence_for(store: Store, company_id: str) -> list[dict]:
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(select(t.people_evidence).where(
            t.people_evidence.c.workspace_id == store.ws, t.people_evidence.c.company_id == company_id))]


def company_by_domain(store: Store, domain: str) -> dict | None:
    d = normalize_domain(domain)
    if not d:
        return None
    return next((c for c in store.list_companies() if c.get("domain") == d), None)
