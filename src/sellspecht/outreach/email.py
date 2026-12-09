# SPDX-License-Identifier: AGPL-3.0-or-later
"""E-Mail über SMTP (smtplib). Einstellungen über SELLSPECHT_SMTP_* in der Umgebung bzw. .env."""

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from sellspecht.outreach.channels import ChannelError


class SmtpSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SELLSPECHT_SMTP_", env_file=".env", extra="ignore")

    host: str | None = None
    port: int | None = None
    user: str | None = None
    password: str | None = None
    security: Literal["starttls", "ssl", "none"] = "starttls"
    from_address: str | None = Field(default=None, validation_alias=AliasChoices("SELLSPECHT_SMTP_FROM",
                                                                                 "from_address"))
    from_name: str | None = None
    timeout: int = 30

    @property
    def configured(self) -> bool:
        return bool(self.host and self.from_address)

    @property
    def effective_port(self) -> int:
        return self.port or {"ssl": 465, "starttls": 587, "none": 25}[self.security]


def compose_footer(signature_free_body: str, footer: str, unsubscribe_note: str) -> str:
    parts = [signature_free_body.rstrip()]
    tail = "\n".join(x.strip() for x in (unsubscribe_note, footer) if x and x.strip())
    if tail:
        parts.append("-- \n" + tail)
    return "\n\n".join(parts) + "\n"


class EmailChannel:
    name = "email"
    max_per_day: int | None = None

    def __init__(self, settings: SmtpSettings | None = None, footer: str = "", unsubscribe_note: str = ""):
        self.settings = settings or SmtpSettings()
        self.footer, self.unsubscribe_note = footer, unsubscribe_note

    def _connect(self) -> smtplib.SMTP:
        s = self.settings
        if s.security == "ssl":
            conn = smtplib.SMTP_SSL(s.host, s.effective_port, timeout=s.timeout,
                                    context=ssl.create_default_context())
        else:
            conn = smtplib.SMTP(s.host, s.effective_port, timeout=s.timeout)
            if s.security == "starttls":
                conn.starttls(context=ssl.create_default_context())
        if s.user:
            conn.login(s.user, s.password or "")
        return conn

    def probe(self) -> tuple[bool, str]:
        if not self.settings.configured:
            return False, "SMTP nicht eingerichtet (SELLSPECHT_SMTP_HOST und SELLSPECHT_SMTP_FROM setzen)"
        try:
            conn = self._connect()
            conn.noop()
            conn.quit()
        except (OSError, smtplib.SMTPException) as e:
            return False, f"SMTP nicht erreichbar: {type(e).__name__}: {e}"
        return True, f"SMTP bereit ({self.settings.host})"

    def build(self, message: dict, person: dict) -> EmailMessage:
        s = self.settings
        if not person.get("email"):
            raise ChannelError("Person hat keine E-Mail-Adresse")
        mail = EmailMessage()
        domain = s.from_address.rsplit("@", 1)[-1]
        mail["Message-ID"] = make_msgid(domain=domain)
        mail["Date"] = formatdate(localtime=False, usegmt=True)
        mail["From"] = f"{s.from_name} <{s.from_address}>" if s.from_name else s.from_address
        mail["To"] = person["email"]
        mail["Subject"] = message.get("subject") or ""
        mail["List-Unsubscribe"] = f"<mailto:{s.from_address}?subject=Abmelden>"
        mail.set_content(compose_footer(message["body"], self.footer, self.unsubscribe_note))
        return mail

    def send(self, message: dict, person: dict) -> str:
        if not self.settings.configured:
            raise ChannelError("SMTP nicht eingerichtet")
        mail = self.build(message, person)
        try:
            conn = self._connect()
            try:
                refused = conn.send_message(mail)
            finally:
                try:
                    conn.quit()
                except (OSError, smtplib.SMTPException):
                    pass
        except (OSError, smtplib.SMTPException) as e:
            raise ChannelError(f"SMTP: {type(e).__name__}: {e}") from e
        if refused:
            raise ChannelError(f"Empfänger abgelehnt: {refused}")
        return mail["Message-ID"]
