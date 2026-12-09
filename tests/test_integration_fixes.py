# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lücken zwischen den parallel gebauten Stufen."""

import pytest
from test_outreach_linkedin import BODY, PERSON, FakePage, _msg_pages, channel

from sellspecht.outreach import repo
from sellspecht.outreach.approval import approve
from sellspecht.outreach.channels import FakeChannel
from sellspecht.outreach.linkedin import selectors as S
from sellspecht.outreach.linkedin.channel import ReplyDetected
from sellspecht.outreach.send import send_approved
from outreach_util import IN_WINDOW, make_message, make_person, spec


def _reply_pages(senders):
    pages = _msg_pages(thread="Sehr geehrter Herr Huber, ... Danke, melde mich nächste Woche.")
    pages["messaging/compose"][S.MSG_SENDER_NAMES] = senders
    return pages


def test_linkedin_never_types_when_contact_replied():
    page = FakePage(_reply_pages(["Erika Muster", "Max Huber"]))
    with pytest.raises(ReplyDetected):
        channel(page).send({"step": "fu1", "body": BODY}, PERSON)
    assert page.filled is None and page.clicks == []


def test_linkedin_sends_when_only_own_messages_in_thread():
    page = FakePage(_reply_pages(["Erika Muster"]))
    channel(page).send({"step": "fu1", "body": BODY}, PERSON)
    assert page.clicks == [S.MSG_SEND_BUTTON]


class ReplyingChannel(FakeChannel):
    def send(self, message, person):
        raise ReplyDetected("Kontakt hat im Verlauf geantwortet")


def test_send_cancels_and_marks_replied_on_reply_detected(store):
    _, pid = make_person(store, linkedin_status="connected")
    mid = make_message(store, pid, channel="linkedin", step="fu1")
    approve(store, mid, "human")
    results = send_approved(store, spec(), {"email": FakeChannel("email"),
                                            "linkedin": ReplyingChannel("linkedin")}, now=IN_WINDOW)
    assert store.get_message(mid)["status"] == "cancelled"
    assert repo.get_person(store, pid)["status"] == "replied"
    assert any("geantwortet" in r.reason for r in results)


def test_email_found_by_stage2_is_writable(store):
    from sellspecht.outreach.write import reachable
    _, pid = make_person(store, email_status="found")
    assert reachable(repo.get_person(store, pid), "email")
    _, pid2 = make_person(store, name="Eva Klein", email="eva@klein.de", email_status="pattern", linkedin=None,
                          company="Klein", domain="klein.de")
    assert not reachable(repo.get_person(store, pid2), "email")  # geraten → nie automatisch anschreiben


def test_check_replies_runs_before_send():
    from sellspecht.daemon import core_registry
    from sellspecht.plugins import load_actions
    reg = load_actions(core_registry())
    ranks = {a.name: a.rank for a in reg.ladder()}
    assert ranks["check_replies"] < ranks["send"]


def test_enrich_does_not_create_suppressed_people(store):
    from sellspecht.enrich.website import enrich_company
    from sellspecht.http import FetchError, FetchResult
    store.add_suppression("domain", "gesperrt-beispiel.de")
    cid, _ = store.upsert_company("Gesperrt GmbH", "gesperrt-beispiel.de", source="t")
    impressum = ("<html><body><h1>Impressum</h1><p>Gesperrt GmbH, Musterweg 1, 70173 Stuttgart. "
                 "Geschäftsführer: Herr Max Muster. Amtsgericht Stuttgart HRB 123456.</p>"
                 + "<p>Text</p>" * 60 + "</body></html>")

    def R(url, html):
        return FetchResult(url=url, status=200, text=html, content_type="text/html")

    def fetcher(url, **kw):
        if "impressum" in url:
            return R(url, impressum)
        if url.startswith("https://gesperrt"):
            return R(url, "<html><body><a href='/impressum'>Impressum</a>" + "<p>Startseite</p>" * 60 + "</body></html>")
        raise FetchError("nicht da")

    enrich_company(store, cid, fetcher=fetcher)
    assert store.people_for(cid) == []
