# SPDX-License-Identifier: AGPL-3.0-or-later
"""Datenzugriff der Stufe 3/4 (Nachrichten, Personenverlauf). Erstes Argument immer `store`."""

from datetime import datetime

from sqlalchemy import false, func, select, update

from sellspecht.db import schema as t
from sellspecht.db.store import Store, _row, now

# Personen in diesem Status bekommen nie wieder etwas (Stufe 5 setzt replied/bounced/unsubscribed).
STOP_STATUSES = ("replied", "bounced", "unsubscribed", "do_not_contact")
STOP_EVENTS = ("reply", "bounce", "unsubscribe")
_MESSAGE_FIELDS = {c.name for c in t.messages.c} - {"message_id", "workspace_id", "created_at"}
_PERSON_FIELDS = {c.name for c in t.people.c} - {"person_id", "workspace_id", "created_at"}


def _m(store: Store):
    return t.messages.c.workspace_id == store.ws


def update_message(store: Store, message_id: str, **fields) -> None:
    Store._check_fields(fields, _MESSAGE_FIELDS)
    fields.setdefault("updated_at", now())
    with store.engine.begin() as c:
        c.execute(update(t.messages).where(_m(store), t.messages.c.message_id == message_id).values(**fields))


def transition(store: Store, message_id: str, from_status: str, to_status: str, **fields) -> bool:
    """Atomarer Statuswechsel: gilt nur, wenn die Nachricht noch im erwarteten Status ist."""
    if to_status not in t.MESSAGE_STATUSES:
        raise ValueError(to_status)
    Store._check_fields(fields, _MESSAGE_FIELDS)
    with store.engine.begin() as c:
        res = c.execute(update(t.messages).where(
            _m(store), t.messages.c.message_id == message_id, t.messages.c.status == from_status
        ).values(status=to_status, updated_at=now(), **fields))
        return res.rowcount == 1


def mark_maybe_sent(store: Store, message_id: str) -> bool:
    """sending + maybe_sent False → maybe_sent True, atomar. Nur dann darf der Kanal aufgerufen werden."""
    with store.engine.begin() as c:
        res = c.execute(update(t.messages).where(
            _m(store), t.messages.c.message_id == message_id, t.messages.c.status == "sending",
            t.messages.c.maybe_sent == false()).values(maybe_sent=True, updated_at=now()))
        return res.rowcount == 1


def messages_with_status(store: Store, status: str, limit: int = 1000, channel: str | None = None,
                         batch_id: str | None = None) -> list[dict]:
    q = select(t.messages).where(_m(store), t.messages.c.status == status)
    if channel:
        q = q.where(t.messages.c.channel == channel)
    if batch_id:
        q = q.where(t.messages.c.batch_id == batch_id)
    order = t.messages.c.approved_at if status == "approved" else t.messages.c.created_at
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(q.order_by(order, t.messages.c.created_at).limit(limit))]


def has_status(store: Store, status: str) -> bool:
    with store.engine.connect() as c:
        return c.execute(select(t.messages.c.message_id).where(
            _m(store), t.messages.c.status == status).limit(1)).first() is not None


def messages_for_people(store: Store, person_ids: list[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {pid: [] for pid in person_ids}
    if not person_ids:
        return out
    with store.engine.connect() as c:
        for i in range(0, len(person_ids), 500):
            chunk = person_ids[i:i + 500]
            for r in c.execute(select(t.messages).where(_m(store), t.messages.c.person_id.in_(chunk))):
                row = _row(r)
                out[row["person_id"]].append(row)
    return out


def get_person(store: Store, person_id: str) -> dict:
    with store.engine.connect() as c:
        return _row(c.execute(select(t.people).where(t.people.c.workspace_id == store.ws,
                                                     t.people.c.person_id == person_id)).one())


def update_person(store: Store, person_id: str, **fields) -> None:
    Store._check_fields(fields, _PERSON_FIELDS)
    fields["updated_at"] = now()
    with store.engine.begin() as c:
        c.execute(update(t.people).where(t.people.c.workspace_id == store.ws,
                                         t.people.c.person_id == person_id).values(**fields))


def outreach_candidates(store: Store, min_score: int) -> list[dict]:
    """Personen mit ausreichendem Score, die nicht gestoppt sind."""
    q = (select(t.people).where(t.people.c.workspace_id == store.ws, t.people.c.person_score >= min_score,
                                t.people.c.status.notin_(STOP_STATUSES))
         .order_by(t.people.c.person_score.desc(), t.people.c.created_at))
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(q)]


def people_with_linkedin_status(store: Store, status: str) -> list[dict]:
    with store.engine.connect() as c:
        return [_row(r) for r in c.execute(select(t.people).where(
            t.people.c.workspace_id == store.ws, t.people.c.linkedin_status == status,
            t.people.c.linkedin_url.isnot(None)))]


def person_stopped(store: Store, person: dict) -> str | None:
    """Grund, warum diese Person nichts mehr bekommen darf – oder None."""
    if person.get("status") in STOP_STATUSES:
        return f"Person im Status {person['status']}"
    with store.engine.connect() as c:
        kind = c.execute(select(t.events.c.kind).where(
            t.events.c.workspace_id == store.ws, t.events.c.person_id == person["person_id"],
            t.events.c.kind.in_(STOP_EVENTS)).limit(1)).scalar()
    return f"Ereignis {kind} vorhanden" if kind else None


def count_sent_since(store: Store, channel: str, since: datetime, steps: tuple[str, ...] | None = None,
                     exclude_steps: tuple[str, ...] = ()) -> int:
    """Zählt auch Versuche mit maybe_sent (failed), damit ein Fehler das Limit nicht aushebelt."""
    q = select(func.count()).select_from(t.messages).where(
        _m(store), t.messages.c.channel == channel, t.messages.c.maybe_sent.is_(True),
        func.coalesce(t.messages.c.sent_at, t.messages.c.updated_at) >= since)
    if steps:
        q = q.where(t.messages.c.step.in_(steps))
    if exclude_steps:
        q = q.where(t.messages.c.step.notin_(exclude_steps))
    with store.engine.connect() as c:
        return int(c.execute(q).scalar() or 0)


def expire_stuck_sending(store: Store, older_than: datetime) -> int:
    """Nachrichten, die zu lange in `sending` hängen → failed. Nie erneut senden."""
    with store.engine.begin() as c:
        res = c.execute(update(t.messages).where(
            _m(store), t.messages.c.status == "sending", t.messages.c.updated_at < older_than
        ).values(status="failed", error="hing in 'sending' – Gesendet-Ordner bzw. LinkedIn-Verlauf prüfen",
                 updated_at=now()))
        return res.rowcount or 0
