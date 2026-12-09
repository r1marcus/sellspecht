# SPDX-License-Identifier: AGPL-3.0-or-later
"""Quellen für eingehende Antworten. Kanäle hinter einem Protokoll; im Test Fakes.

LinkedIn-Inbox: Der Browser gehört Stufe 3. Wer die Inbox lesen kann, implementiert `ReplySource`
mit `channel="linkedin"` und füllt `IncomingMessage.sender` mit der Profil-URL; `check_replies` nimmt
sie über `ctx.reply_sources` auf. Hier gibt es dafür bewusst keine Implementierung.
"""

import email
import email.policy
import imaplib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parseaddr, parsedate_to_datetime
from typing import Protocol

from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass
class IncomingMessage:
    message_id: str | None
    sender: str  # E-Mail-Adresse (channel email) bzw. Profil-URL (channel linkedin)
    subject: str = ""
    body: str = ""
    in_reply_to: str | None = None
    references: list[str] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)  # Schlüssel klein geschrieben
    received_at: datetime | None = None
    channel: str = "email"
    is_dsn: bool = False  # Zustellbericht (multipart/report; report-type=delivery-status)
    failed_recipient: str | None = None  # aus dem DSN
    original_message_id: str | None = None  # Message-ID der abgewiesenen Mail, falls im DSN enthalten


class ReplySource(Protocol):
    channel: str

    def probe(self) -> tuple[bool, str]: ...

    def fetch_new(self, since: datetime | None) -> list[IncomingMessage]: ...


class FakeReplySource:
    def __init__(self, messages: list[IncomingMessage] | None = None, channel: str = "email",
                 ok: bool = True, error: Exception | None = None):
        self.messages, self.channel, self.ok, self.error = list(messages or []), channel, ok, error
        self.since_calls: list[datetime | None] = []

    def probe(self) -> tuple[bool, str]:
        return (True, "fake") if self.ok else (False, "fake nicht erreichbar")

    def fetch_new(self, since):
        self.since_calls.append(since)
        if self.error:
            raise self.error
        return list(self.messages)


class ImapSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SELLSPECHT_IMAP_", env_file=".env", extra="ignore")

    host: str | None = None
    port: int = 993
    user: str | None = None
    password: str | None = None
    folder: str = "INBOX"
    ssl: bool = True

    @property
    def configured(self) -> bool:
        return bool(self.host and self.user and self.password)


_MSGID = re.compile(r"<[^<>\s]+>")


def _ids(value: str | None) -> list[str]:
    return _MSGID.findall(value or "")


def _text_of(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, UnicodeError):
        return ""
    if part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    return text


def parse_message(raw: bytes) -> IncomingMessage:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    headers = {k.lower(): str(v) for k, v in msg.items()}
    ids = _ids(headers.get("message-id"))
    received = None
    try:
        received = parsedate_to_datetime(headers["date"])
        if received.tzinfo is None:
            received = received.replace(tzinfo=UTC)
    except (KeyError, TypeError, ValueError):
        pass
    is_dsn = msg.get_content_type() == "multipart/report" and \
        (msg.get_param("report-type") or "").lower() == "delivery-status"
    failed, original = None, None
    if is_dsn:
        for part in msg.walk():
            if part.get_content_type() == "message/delivery-status":
                for block in part.get_payload():
                    rcpt = block.get("Final-Recipient") or block.get("Original-Recipient")
                    if rcpt and not failed:
                        failed = str(rcpt).split(";")[-1].strip().lower()
            elif part.get_content_type() in ("message/rfc822", "text/rfc822-headers"):
                inner = part.get_payload()
                inner = inner[0] if isinstance(inner, list) and inner else None
                if inner is not None and inner.get("Message-ID"):
                    original = (_ids(str(inner["Message-ID"])) or [None])[0]
    return IncomingMessage(
        message_id=ids[0] if ids else None,
        sender=(parseaddr(headers.get("from", ""))[1] or "").lower(),
        subject=headers.get("subject", ""), body=_text_of(msg),
        in_reply_to=(_ids(headers.get("in-reply-to")) or [None])[0],
        references=_ids(headers.get("references")), headers=headers, received_at=received,
        is_dsn=is_dsn, failed_recipient=failed, original_message_id=original)


class ImapReplySource:
    channel = "email"

    def __init__(self, settings: ImapSettings | None = None):
        self.s = settings or ImapSettings()

    def _connect(self):
        cls = imaplib.IMAP4_SSL if self.s.ssl else imaplib.IMAP4
        conn = cls(self.s.host, self.s.port)
        conn.login(self.s.user, self.s.password)
        return conn

    def probe(self) -> tuple[bool, str]:
        if not self.s.configured:
            return False, "IMAP nicht eingerichtet (SELLSPECHT_IMAP_HOST/USER/PASSWORD)"
        try:
            conn = self._connect()
            try:
                typ, _ = conn.select(self.s.folder, readonly=True)
            finally:
                conn.logout()
        except Exception as e:  # noqa: BLE001
            return False, f"IMAP: {type(e).__name__}: {e}"
        return (typ == "OK", f"IMAP {self.s.host}" if typ == "OK" else f"IMAP-Ordner {self.s.folder} fehlt")

    def fetch_new(self, since: datetime | None) -> list[IncomingMessage]:
        conn = self._connect()
        out: list[IncomingMessage] = []
        try:
            typ, _ = conn.select(self.s.folder, readonly=True)  # readonly: nichts als gelesen markieren
            if typ != "OK":
                raise RuntimeError(f"IMAP-Ordner {self.s.folder} nicht lesbar")
            criteria = ["SINCE", since.strftime("%d-%b-%Y")] if since else ["ALL"]
            typ, data = conn.search(None, *criteria)
            if typ != "OK":
                raise RuntimeError("IMAP-Suche fehlgeschlagen")
            for num in (data[0] or b"").split():
                typ, parts = conn.fetch(num, "(BODY.PEEK[])")
                if typ != "OK":
                    continue
                for part in parts:
                    if isinstance(part, tuple):
                        out.append(parse_message(part[1]))
        finally:
            try:
                conn.logout()
            except Exception:  # noqa: BLE001
                pass
        return out
