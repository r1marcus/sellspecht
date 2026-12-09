# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eingehende Nachrichten zuordnen, einordnen und in die Datenbank übersetzen.

Statusfolge je Person (nur aufwärts): replied < bounced < unsubscribed.
Garantien: Auto-Replies setzen nie `replied`; Abmeldungen sperren die Adresse; offene Nachrichten
(draft, pending_review, approved) werden `cancelled`; Fremdtext geht nur eingezäunt ins Modell.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from sellspecht.db import schema as t
from sellspecht.db.store import Store, _row, now
from sellspecht.llm.base import ThinkError, Thinker
from sellspecht.normalize import normalize_email, normalize_linkedin
from sellspecht.replies.sources import IncomingMessage
from sellspecht.untrusted import PREAMBLE, fence_untrusted

SENTIMENTS = ("positive", "neutral", "negative", "unsubscribe")
OPEN_STATUSES = ("draft", "pending_review", "approved")
_RANK = {"replied": 1, "bounced": 2, "unsubscribed": 3}

_AUTO_SUBJECT = re.compile(
    r"abwesenheit|out of office|automatische antwort|auto[- ]?reply|autoreply|automatic reply|"
    r"nicht im b[uü]ro|urlaubsnotiz|vacation", re.IGNORECASE)
_BOUNCE_SENDER = re.compile(r"^(mailer-daemon|postmaster)@", re.IGNORECASE)
_BOUNCE_SUBJECT = re.compile(
    r"undeliver|delivery status notification|zustellung fehlgeschlagen|nicht zustellbar|returned mail|"
    r"mail delivery failed|delivery failure", re.IGNORECASE)
_UNSUB = re.compile(
    r"\bunsubscribe\b|abmelden|abbestellen|austragen|aus (?:dem|ihrem|ihren) verteiler|"
    r"keine (?:weiteren )?(?:mails|e-mails|nachrichten|werbung)|nicht mehr (?:kontaktieren|anschreiben|schreiben)|"
    r"(?:bitte )?l[öo]schen sie (?:meine|unsere) (?:daten|adresse)|widerspreche der (?:nutzung|verarbeitung)",
    re.IGNORECASE)


def kind_of(msg: IncomingMessage) -> str:
    """bounce | auto_reply | reply"""
    h = msg.headers
    if msg.is_dsn or _BOUNCE_SENDER.match(msg.sender or "") or \
            (_BOUNCE_SUBJECT.search(msg.subject or "") and _BOUNCE_SENDER.match(msg.sender or "")):
        return "bounce"
    auto = h.get("auto-submitted", "no").strip().lower()
    if (auto and auto != "no") or "x-autoreply" in h or "x-autorespond" in h \
            or h.get("precedence", "").lower() == "auto_reply" or _AUTO_SUBJECT.search(msg.subject or ""):
        return "auto_reply"
    return "reply"


def _strip_quotes(body: str) -> str:
    return "\n".join(line for line in (body or "").splitlines() if not line.lstrip().startswith(">"))


def has_unsubscribe_intent(body: str) -> bool:
    return bool(_UNSUB.search(_strip_quotes(body)))


SCHEMA = {"type": "object", "required": ["sentiment"],
          "properties": {"sentiment": {"enum": list(SENTIMENTS)}, "reason": {"type": "string"}}}


def classify_reply(thinker: Thinker, msg: IncomingMessage) -> str:
    """Wirft ThinkError, wenn das Modell ausfällt oder Unbrauchbares liefert."""
    task = (f"{PREAMBLE}\n\nOrdne die Antwort auf eine Akquise-Nachricht ein: positive (Interesse, Terminwunsch, "
            "Rückfrage mit Interesse), neutral (Weiterleitung, Information, unklar), negative (kein Interesse), "
            "unsubscribe (will keine weiteren Nachrichten / Abmeldung).\n\n"
            + fence_untrusted(f"Betreff: {msg.subject}\n\n{_strip_quotes(msg.body)}", "antwort"))
    from sellspecht.llm.base import build_prompt
    answer = thinker.think(build_prompt(task, SCHEMA), SCHEMA)
    sentiment = answer.get("sentiment")
    if sentiment not in SENTIMENTS:
        raise ThinkError(f"unbekannte Einordnung: {sentiment!r}")
    return sentiment


# --- Zuordnung -----------------------------------------------------------------

def find_message_by_external_ids(store: Store, ids: list[str]) -> dict | None:
    ids = [i for i in ids if i]
    if not ids:
        return None
    with store.engine.connect() as c:
        r = c.execute(select(t.messages).where(
            t.messages.c.workspace_id == store.ws, t.messages.c.external_id.in_(ids))
            .order_by(t.messages.c.sent_at.desc()).limit(1)).first()
    return _row(r) if r else None


def find_person(store: Store, msg: IncomingMessage) -> tuple[dict | None, dict | None]:
    """(Person, zugehörige Nachricht). Erst Message-ID-Kette, dann Absender, bei DSN Empfänger."""
    ids = [msg.in_reply_to, msg.original_message_id, *msg.references]
    sent = find_message_by_external_ids(store, ids)
    if sent:
        with store.engine.connect() as c:
            r = c.execute(select(t.people).where(t.people.c.workspace_id == store.ws,
                                                 t.people.c.person_id == sent["person_id"])).first()
        if r:
            return _row(r), sent
    if msg.channel == "linkedin":
        key = normalize_linkedin(msg.sender)
        cond = t.people.c.linkedin_url == key if key else None
    else:
        key = normalize_email(msg.failed_recipient if msg.is_dsn and msg.failed_recipient else msg.sender)
        cond = t.people.c.email == key if key else None
    if cond is None:
        return None, None
    with store.engine.connect() as c:
        r = c.execute(select(t.people).where(t.people.c.workspace_id == store.ws, cond).limit(1)).first()
    return (_row(r), None) if r else (None, None)


# --- Wirkungen -----------------------------------------------------------------

def _event_exists(store: Store, channel: str, external_id: str) -> bool:
    with store.engine.connect() as c:
        return c.execute(select(t.events.c.event_id).where(
            t.events.c.workspace_id == store.ws, t.events.c.channel == channel,
            t.events.c.external_id == external_id)).first() is not None


def _add_event(store: Store, person: dict, message_id: str | None, msg: IncomingMessage, kind: str,
               sentiment: str | None, external_id: str) -> bool:
    try:
        with store.engine.begin() as c:
            c.execute(insert(t.events).values(
                event_id=str(uuid.uuid4()), workspace_id=store.ws, company_id=person["company_id"],
                person_id=person["person_id"], message_id=message_id, channel=msg.channel, kind=kind,
                sentiment=sentiment, body=(msg.body or "")[:5000], external_id=external_id,
                occurred_at=msg.received_at or now()))
    except IntegrityError:
        return False
    return True


def cancel_open_messages(store: Store, person_id: str) -> int:
    with store.engine.begin() as c:
        res = c.execute(update(t.messages).where(
            t.messages.c.workspace_id == store.ws, t.messages.c.person_id == person_id,
            t.messages.c.status.in_(OPEN_STATUSES)).values(status="cancelled", updated_at=now()))
    return res.rowcount


def set_person_status(store: Store, person: dict, status: str) -> None:
    current = person.get("status") or "new"
    if _RANK.get(current, 0) >= _RANK[status]:
        return
    with store.engine.begin() as c:
        c.execute(update(t.people).where(t.people.c.workspace_id == store.ws,
                                         t.people.c.person_id == person["person_id"])
                  .values(status=status, next_followup_at=None, updated_at=now()))


def synthetic_id(msg: IncomingMessage) -> str:
    raw = f"{msg.channel}|{msg.sender}|{msg.subject}|{msg.received_at}|{(msg.body or '')[:200]}"
    return "synthetic:" + hashlib.sha256(raw.encode()).hexdigest()[:32]


@dataclass
class Outcome:
    counts: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def bump(self, key: str) -> None:
        self.counts[key] = self.counts.get(key, 0) + 1


def process_message(store: Store, thinker: Thinker, msg: IncomingMessage, out: Outcome) -> None:
    ext = msg.message_id or synthetic_id(msg)
    if _event_exists(store, msg.channel, ext):
        out.bump("duplicate")
        return
    person, sent = find_person(store, msg)
    if person is None:
        out.bump("unmatched")
        return
    mid = sent["message_id"] if sent else None
    kind = kind_of(msg)
    if kind == "bounce":
        if _add_event(store, person, mid, msg, "bounce", None, ext):
            set_person_status(store, person, "bounced")
            cancel_open_messages(store, person["person_id"])
            out.bump("bounce")
        return
    if kind == "auto_reply":
        if _add_event(store, person, mid, msg, "auto_reply", None, ext):
            out.bump("auto_reply")
        return
    # echte Antwort
    sentiment: str | None = None
    try:
        sentiment = classify_reply(thinker, msg)
    except ThinkError as e:
        out.errors.append(f"Einordnung fehlgeschlagen ({person['full_name']}): {e}")
    except Exception as e:  # noqa: BLE001
        out.errors.append(f"Einordnung fehlgeschlagen ({person['full_name']}): {e!r}")
    if has_unsubscribe_intent(msg.body):  # Sicherheitsnetz: Abmeldung nie vom Modell abhängig machen
        sentiment = "unsubscribe"
    if not _add_event(store, person, mid, msg, "unsubscribe" if sentiment == "unsubscribe" else "reply",
                      sentiment, ext):
        out.bump("duplicate")
        return
    if sentiment == "unsubscribe":
        set_person_status(store, person, "unsubscribed")
        if msg.channel == "linkedin":
            if person.get("linkedin_url"):
                store.add_suppression("linkedin", person["linkedin_url"], "Abmeldung per Antwort")
        else:
            address = normalize_email(person.get("email") or msg.sender)
            if address:
                store.add_suppression("email", address, "Abmeldung per Antwort")
        out.bump("unsubscribe")
    else:
        set_person_status(store, person, "replied")
        out.bump("reply")
        if sentiment:
            out.bump(sentiment)
    cancel_open_messages(store, person["person_id"])
