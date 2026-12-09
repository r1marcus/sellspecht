# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leseabfragen für das Dashboard (und den MCP-Server). Nur Lesen, immer auf den Workspace begrenzt."""

from collections import Counter

from sqlalchemy import select

from sellspecht.db import schema as t
from sellspecht.db.store import Store, _row


def status_counts(store: Store) -> dict[str, int]:
    return dict(sorted(Counter(c["status"] for c in store.list_companies()).items()))


def latest_scores(store: Store) -> dict[str, dict]:
    with store.engine.connect() as c:
        rows = c.execute(select(t.scores).where(t.scores.c.workspace_id == store.ws)
                         .order_by(t.scores.c.computed_at)).all()
    return {r._mapping["company_id"]: _row(r) for r in rows}  # spätere überschreiben frühere


def ranked_companies(store: Store, status: str | None = None, query: str | None = None,
                     min_priority: float | None = None, limit: int | None = None) -> list[dict]:
    scores = latest_scores(store)
    out = []
    q = (query or "").strip().lower()
    for c in store.list_companies(status=status or None):
        if q and q not in (c["name"] or "").lower() and q not in (c["domain"] or "").lower():
            continue
        s = scores.get(c["company_id"])
        row = {**c, "fit": s["fit"] if s else None, "intent": s["intent"] if s else None,
               "priority": s["priority"] if s else None}
        if min_priority is not None and (row["priority"] is None or row["priority"] < min_priority):
            continue
        out.append(row)
    out.sort(key=lambda r: (r["priority"] is None, -(r["priority"] or 0), r["name"] or ""))
    return out[:limit] if limit else out


def messages_for_person(store: Store, person_id: str) -> list[dict]:
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(select(t.messages).where(
            t.messages.c.workspace_id == store.ws, t.messages.c.person_id == person_id)
            .order_by(t.messages.c.created_at))]


def events_for_company(store: Store, company_id: str) -> list[dict]:
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(select(t.events).where(
            t.events.c.workspace_id == store.ws, t.events.c.company_id == company_id)
            .order_by(t.events.c.occurred_at.desc()))]


def company_detail(store: Store, company_id: str) -> dict:
    company = store.get_company(company_id)
    people = store.people_for(company_id)
    for p in people:
        p["messages"] = messages_for_person(store, p["person_id"])
    return {"company": company, "score": store.latest_score(company_id),
            "observations": store.observations_for(company_id), "people": people,
            "events": events_for_company(store, company_id)}


def pending_review(store: Store) -> list[dict]:
    with store.engine.connect() as c:
        rows = c.execute(
            select(t.messages, t.people.c.full_name, t.people.c.email, t.people.c.company_id,
                   t.companies.c.name.label("company_name"))
            .join(t.people, t.people.c.person_id == t.messages.c.person_id)
            .join(t.companies, t.companies.c.company_id == t.people.c.company_id)
            .where(t.messages.c.workspace_id == store.ws, t.messages.c.status == "pending_review")
            .order_by(t.messages.c.created_at)).all()
    return [_row(r) for r in rows]


def recent_events(store: Store, limit: int = 10) -> list[dict]:
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(select(t.events).where(t.events.c.workspace_id == store.ws)
                                           .order_by(t.events.c.occurred_at.desc()).limit(limit))]
