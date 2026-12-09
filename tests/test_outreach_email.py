# SPDX-License-Identifier: AGPL-3.0-or-later
"""EmailChannel – smtplib ist immer gemockt, kein Netz, kein echter Versand."""

import smtplib

import pytest

from sellspecht.outreach.channels import ChannelError
from sellspecht.outreach.email import EmailChannel, SmtpSettings


class FakeSMTP:
    instances: list["FakeSMTP"] = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.calls, self.sent = host, port, [], []
        FakeSMTP.instances.append(self)

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user))

    def noop(self):
        self.calls.append("noop")

    def send_message(self, mail):
        self.sent.append(mail)
        return {}

    def quit(self):
        self.calls.append("quit")


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    for k in ("HOST", "PORT", "USER", "PASSWORD", "SECURITY", "FROM", "FROM_NAME"):
        monkeypatch.delenv(f"SELLSPECHT_SMTP_{k}", raising=False)
    return FakeSMTP


def _settings(**kw):
    base = dict(host="smtp.example.org", user="u", password="p", from_address="erika@musterwerk.de",
                from_name="Erika Muster")
    base.update(kw)
    return SmtpSettings(_env_file=None, **base)


MSG = {"subject": "Ihr Service", "body": "Sehr geehrter Herr Huber,\n\nText.\n\nMit freundlichen Grüßen\nErika"}
PERSON = {"email": "max@huber.de", "full_name": "Max Huber"}


def test_probe_not_configured():
    ok, reason = EmailChannel(SmtpSettings(_env_file=None)).probe()
    assert not ok and reason.startswith("SMTP nicht eingerichtet")
    assert FakeSMTP.instances == []


def test_probe_configured_uses_starttls_and_login():
    ok, _ = EmailChannel(_settings()).probe()
    assert ok
    conn = FakeSMTP.instances[0]
    assert conn.port == 587 and conn.calls[:2] == ["starttls", ("login", "u")]


def test_env_settings(monkeypatch):
    monkeypatch.setenv("SELLSPECHT_SMTP_HOST", "mail.x.de")
    monkeypatch.setenv("SELLSPECHT_SMTP_FROM", "a@x.de")
    monkeypatch.setenv("SELLSPECHT_SMTP_SECURITY", "ssl")
    s = SmtpSettings(_env_file=None)
    assert s.configured and s.from_address == "a@x.de" and s.effective_port == 465


def test_send_returns_own_message_id_and_appends_footer():
    ch = EmailChannel(_settings(), footer="Musterwerk GmbH · HRB 1", unsubscribe_note="Abmelden: antworten.")
    mid = ch.send(MSG, PERSON)
    mail = FakeSMTP.instances[0].sent[0]
    assert mid == mail["Message-ID"] and mid.endswith("@musterwerk.de>")
    body = mail.get_content()
    assert body.index("Text.") < body.index("Abmelden: antworten.") < body.index("HRB 1")
    assert mail["To"] == "max@huber.de" and mail["Subject"] == "Ihr Service"
    assert "Erika Muster" in mail["From"] and mail["List-Unsubscribe"]


def test_send_errors_become_channel_error():
    class Boom(FakeSMTP):
        def send_message(self, mail):
            raise smtplib.SMTPServerDisconnected("weg")

    smtplib.SMTP = Boom
    with pytest.raises(ChannelError):
        EmailChannel(_settings()).send(MSG, PERSON)


def test_refused_recipient_is_error():
    class Refuse(FakeSMTP):
        def send_message(self, mail):
            return {"max@huber.de": (550, b"no")}

    smtplib.SMTP = Refuse
    with pytest.raises(ChannelError, match="abgelehnt"):
        EmailChannel(_settings()).send(MSG, PERSON)


def test_missing_address():
    with pytest.raises(ChannelError):
        EmailChannel(_settings()).send(MSG, {"email": None})
