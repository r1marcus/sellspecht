# SPDX-License-Identifier: AGPL-3.0-or-later
"""LinkedInChannel nur mit Fake-Seite – nie ein echter Browser, nie eine echte LinkedIn-Aktion."""

import pytest

from sellspecht.outreach import repo
from sellspecht.outreach.channels import ChannelError, Checkpoint
from sellspecht.outreach.linkedin import selectors as S
from sellspecht.outreach.linkedin.channel import LOGIN_MARKER, LinkedInChannel, slug_of
from outreach_util import make_person

PERSON = {"full_name": "Max Huber", "linkedin_url": "https://www.linkedin.com/in/max-huber"}
BODY = "Sehr geehrter Herr Huber,\n\nvielen Dank für die Vernetzung. Kurzes Gespräch?\n\nMit freundlichen Grüßen"


class FakePage:
    """Simuliert nur, was der Kanal abfragt. `on_goto` liefert je URL die sichtbaren Elemente."""

    def __init__(self, pages: dict, after_click: dict | None = None):
        self.pages, self.after_click = pages, after_click or {}
        self.url, self.state, self.clicks, self.visits, self.filled = "", {}, [], [], None
        self.sent_text = ""

    def goto(self, url):
        self.visits.append(url)
        self.url = url
        for key, state in self.pages.items():
            if key in url:
                self.state = dict(state(self) if callable(state) else state)
                return
        self.state = {}

    def wait(self, ms):
        pass

    def count(self, sel):
        v = self.state.get(sel)
        return (len(v) if isinstance(v, list) else 1) if v else 0

    def text(self, sel):
        if sel == S.MSG_TEXTBOX:
            return self.filled or ""
        if sel == S.PAGE_TEXT:
            return self.state.get(sel, "") + " " + self.sent_text
        return self.state.get(sel, "")

    def attr(self, sel, name):
        return self.state.get(sel)

    def attrs(self, sel, name):
        return self.state.get(sel, [])

    def texts(self, sel):
        return self.state.get(sel, [])

    def click(self, sel):
        self.clicks.append(sel)
        if sel == S.MSG_SEND_BUTTON:
            self.sent_text, self.filled = self.filled, ""

    def click_button(self, pattern):
        self.clicks.append(pattern.pattern)
        self.pages.update(self.after_click)

    def fill(self, sel, text):
        self.filled = text

    def scroll(self):
        pass


def channel(page, store=None):
    return LinkedInChannel(page_factory=lambda: page, pause=lambda: None, store=store)


def invite_pages(name="Max Huber", pending_after=True, gate=False):
    pages = {"preload/custom-invite": {S.INVITE_DIALOG_NAME: name, **({S.INVITE_EMAIL_GATE: "x"} if gate else {})},
             "/in/max-huber": {S.TOP_CARD: "Max Huber\nGeschäftsführer\nVernetzen"}}
    after = {"/in/max-huber": {S.TOP_CARD: "Max Huber\nGeschäftsführer\nAusstehend"}} if pending_after else {}
    return pages, after


def test_slug():
    assert slug_of("https://www.linkedin.com/in/erika-m%C3%BCller-1/") == "erika-müller-1"
    assert slug_of("linkedin.com/in/abc?x=1") == "abc"
    assert slug_of("https://www.linkedin.com/company/x") is None


def test_connect_without_note_verified_after_reload():
    page = FakePage(*invite_pages())
    ext = channel(page).connect(PERSON)
    assert ext.startswith("li-invite:max-huber:")
    assert page.clicks == [S.SEND_WITHOUT_NOTE.pattern]
    assert "preload/custom-invite/?vanityName=max-huber" in page.visits[0]
    assert "/in/max-huber" in page.visits[-1]  # Prüfung nach Neuladen


def test_connect_name_mismatch_clicks_nothing():
    page = FakePage(*invite_pages(name="Erik Fremd"))
    with pytest.raises(ChannelError, match="dialog_name_mismatch"):
        channel(page).connect(PERSON)
    assert page.clicks == []


def test_connect_email_gate_skips():
    page = FakePage(*invite_pages(gate=True))
    with pytest.raises(ChannelError, match="email_gate"):
        channel(page).connect(PERSON)
    assert page.clicks == []


def test_connect_not_verified_is_error():
    page = FakePage(*invite_pages(pending_after=False))
    with pytest.raises(ChannelError, match="click_not_verified"):
        channel(page).connect(PERSON)


@pytest.mark.parametrize("url_part", ["checkpoint/challenge", "uas/login", "authwall"])
def test_checkpoint_aborts_before_any_click(url_part):
    page = FakePage({})
    page.goto = lambda url: setattr(page, "url", f"https://www.linkedin.com/{url_part}?x") or page.visits.append(url)
    with pytest.raises(Checkpoint):
        channel(page).connect(PERSON)
    assert page.clicks == []


def test_captcha_aborts():
    pages, after = invite_pages()
    pages["preload/custom-invite"][S.CAPTCHA] = "iframe"
    page = FakePage(pages, after)
    with pytest.raises(Checkpoint):
        channel(page).connect(PERSON)
    assert page.clicks == []


def _msg_pages(connected=True, thread=""):
    return {"/in/max-huber": {S.COMPOSE_LINK: "/messaging/compose/?recipient=abc"},
            "messaging/compose": {**({S.MSG_FORM: "x"} if connected else {}), S.PAGE_TEXT: thread}}


def test_message_to_connected_contact():
    page = FakePage(_msg_pages())
    ext = channel(page).send({"step": "first", "body": BODY}, PERSON)
    assert ext.startswith("li-msg:max-huber:") and page.clicks == [S.MSG_SEND_BUTTON]
    assert page.visits[1] == "https://www.linkedin.com/messaging/compose/?recipient=abc"


def test_message_not_connected_never_types():
    page = FakePage(_msg_pages(connected=False))
    with pytest.raises(ChannelError, match="not_connected"):
        channel(page).send({"step": "first", "body": BODY}, PERSON)
    assert page.filled is None and page.clicks == []


def test_message_duplicate_in_thread_not_sent():
    page = FakePage(_msg_pages(thread="... vielen Dank für die Vernetzung. Kurzes Gespräch? ..."))
    with pytest.raises(ChannelError, match="duplicate"):
        channel(page).send({"step": "fu1", "body": BODY}, PERSON)
    assert page.clicks == []


def test_followup_with_same_salutation_is_not_a_duplicate():
    page = FakePage(_msg_pages(thread="Sehr geehrter Herr Huber, eine ganz andere Erstnachricht."))
    channel(page).send({"step": "fu1", "body": BODY}, PERSON)
    assert page.clicks == [S.MSG_SEND_BUTTON]


def test_message_send_not_verified():
    page = FakePage(_msg_pages())
    page.click = lambda sel: page.clicks.append(sel)  # Klick verpufft, Text bleibt im Feld
    with pytest.raises(ChannelError, match="send_not_verified"):
        channel(page).send({"step": "first", "body": BODY}, PERSON)


def test_probe(tmp_path, store):
    ch = LinkedInChannel(profile_dir=tmp_path, page_factory=lambda: None, store=store)
    ok, reason = ch.probe()
    assert not ok and "nicht eingerichtet" in reason
    (tmp_path / LOGIN_MARKER).write_text("x")
    assert ch.probe()[0]
    store.set_setting("linkedin_checkpoint_at", "2026-12-09T10:00:00+00:00")
    ok, reason = ch.probe()
    assert not ok and "Sicherheitsprüfung" in reason


def test_sync_connections(store):
    _, a = make_person(store, name="Max Huber", email=None, linkedin_status="requested")
    _, b = make_person(store, name="Eva Weber", email=None, linkedin="https://www.linkedin.com/in/eva-weber",
                       linkedin_status="requested")
    page = FakePage({"mynetwork": {S.CONNECTION_LINKS: ["/in/max-huber/", "https://www.linkedin.com/in/other/"]}})
    assert channel(page).sync_connections(store) == 1
    assert repo.get_person(store, a)["linkedin_status"] == "connected"
    assert repo.get_person(store, b)["linkedin_status"] == "requested"
