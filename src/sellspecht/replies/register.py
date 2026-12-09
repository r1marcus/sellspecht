# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aktion check_replies (Rang 15) und Probe "replies"."""

import time
from datetime import timedelta

from sqlalchemy import select

from sellspecht.db import schema as t
from sellspecht.db.store import now
from sellspecht.plugins import Action
from sellspecht.replies.process import Outcome, process_message
from sellspecht.replies.sources import ImapReplySource
from sellspecht.runs import PhaseResult

MIN_INTERVAL = timedelta(minutes=5)
OVERLAP = timedelta(days=1)  # IMAP SINCE kennt nur Tage; Dubletten fängt events.external_id ab


def sources_for(ctx) -> list:
    """Quellen aus ctx.reply_sources (Tests, Stufe 3 für LinkedIn) oder IMAP aus der Umgebung."""
    explicit = getattr(ctx, "reply_sources", None)
    return list(explicit) if explicit is not None else [ImapReplySource()]


def _probe(ctx) -> tuple[bool, str]:
    reasons = []
    for src in sources_for(ctx):
        ok, reason = src.probe()
        if ok:
            return True, reason
        reasons.append(reason)
    return False, "; ".join(reasons) or "keine Antwort-Quelle eingerichtet"


def _has_work(ctx) -> bool:
    store = ctx.store
    last = store.get_setting("replies_last_attempt")
    if last and now() - _parse(last) < MIN_INTERVAL:
        return False
    with store.engine.connect() as c:
        return c.execute(select(t.messages.c.message_id).where(
            t.messages.c.workspace_id == store.ws, t.messages.c.status == "sent").limit(1)).first() is not None


def _parse(value: str):
    from datetime import datetime
    d = datetime.fromisoformat(value)
    return d if d.tzinfo else d.replace(tzinfo=now().tzinfo)


def _run(ctx, deadline: float, record) -> None:
    store = ctx.store
    store.set_setting("replies_last_attempt", now().isoformat())
    started = now()
    last_ok = store.get_setting("replies_last_ok")
    since = _parse(last_ok) - OVERLAP if last_ok else None
    out = Outcome()
    failed = False
    for src in sources_for(ctx):
        if time.monotonic() > deadline:
            record(PhaseResult("work", "check_replies", "skipped", "Zeitgrenze des Zyklus erreicht"))
            return
        ok, reason = src.probe()
        if not ok:
            continue
        try:
            messages = src.fetch_new(since)
        except Exception as e:  # noqa: BLE001
            failed = True
            out.errors.append(f"{src.channel}: Abruf fehlgeschlagen: {e!r}")
            continue
        for msg in messages:
            try:
                process_message(store, ctx.thinker, msg, out)
            except Exception as e:  # noqa: BLE001 – eine Nachricht darf den Lauf nie abbrechen
                failed = True
                out.errors.append(f"Verarbeitung fehlgeschlagen: {e!r}")
    if not failed:
        store.set_setting("replies_last_ok", started.isoformat())
    if out.errors:
        record(PhaseResult("work", "check_replies", "red", "; ".join(out.errors[:3]), out.counts))
    else:
        record(PhaseResult("work", "check_replies", "ok", f"{sum(out.counts.values())} Nachrichten", out.counts))


def register_actions(reg) -> None:
    reg.add_probe("replies", _probe)
    reg.add_action(Action("check_replies", 5, ("replies",), _has_work, _run))


def register_cli(app) -> None:
    pass
