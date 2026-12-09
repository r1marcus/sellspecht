# SPDX-License-Identifier: AGPL-3.0-or-later
import json

import pytest

from sellspecht.llm.fake import FakeThinker
from sellspecht.outreach.compose import company_short, salutation
from sellspecht.outreach.qc import check_message, qc_message
from outreach_util import make_message, make_person, spec

PERSON = {"full_name": "Max Huber", "first_name": "Max", "last_name": "Huber", "salutation": "Herr"}
COMPANY = {"name": "Huber Maschinen GmbH & Co. KG"}
GOOD = ("Sehr geehrter Herr Huber,\n\nbei Huber Maschinen suchen Sie gerade Servicetechniker. "
        "Wir planen Serviceeinsätze. Hätten Sie Zeit für ein kurzes Gespräch?\n\nMit freundlichen Grüßen\nErika Muster")


def msg(body=GOOD, channel="email", step="first", subject="Service bei Huber Maschinen"):
    return {"body": body, "channel": channel, "step": step, "subject": subject}


def test_good_message_passes():
    assert check_message(msg(), PERSON, COMPANY, spec()) == []


def test_salutation_variants():
    s = spec()
    assert salutation(PERSON, s) == "Sehr geehrter Herr Huber"
    assert salutation({**PERSON, "salutation": "Frau", "last_name": "Weber"}, s) == "Sehr geehrte Frau Weber"
    assert salutation({"full_name": "Kim Weber", "salutation": None}, s) == "Guten Tag Kim Weber"


def test_company_short():
    assert company_short("Huber Maschinen GmbH & Co. KG") == "Huber Maschinen"
    assert company_short("Weber AG") == "Weber"


@pytest.mark.parametrize("body,expected", [
    (GOOD.replace("Herr Huber", "Herr Hubert"), "Anrede"),
    (GOOD.replace("Sehr geehrter Herr Huber", "Hallo Max"), "Anrede"),
    (GOOD.replace("Servicetechniker", "{stelle}"), "Platzhalter"),
    (GOOD.replace("Servicetechniker", "[Stelle einfügen]"), "Platzhalter"),
    (GOOD + "\nTODO", "Platzhalter"),
    (GOOD.replace("Wir planen", "Wir planen revolutionär"), "verbotenes Wort"),
    (GOOD.replace("Wir planen", "Siehe https://evil.example.com/x. Wir planen"), "Link"),
    (GOOD.replace("Wir planen", "Mehr auf calendly.com/x. Wir planen"), "Link"),
    (GOOD.replace("Hätten Sie", "Hast du"), "Du-Form"),
    (GOOD.replace("Wir planen Serviceeinsätze.", "We would love to have a call with you and your team."),
     "Englisch"),
    (GOOD.replace("bei Huber Maschinen", "bei HUBER maschinen"), "Firmenname"),
    (GOOD.replace("bei Huber Maschinen", "bei Ihnen"), "Firmenname"),
    (GOOD + " 🚀", "Emoji"),
    (GOOD * 10, "zu lang"),
])
def test_deterministic_failures(body, expected):
    issues = check_message(msg(body), PERSON, COMPANY, spec())
    assert any(expected in i for i in issues), issues


def test_allowed_link_and_email_address_ok():
    body = GOOD.replace("Wir planen", "Details: https://www.musterwerk.de/service. Wir planen") + "\nerika@firma.de"
    assert check_message(msg(body), PERSON, COMPANY, spec()) == []


def test_email_needs_subject_linkedin_not():
    assert any("Betreff" in i for i in check_message(msg(subject=""), PERSON, COMPANY, spec()))
    assert check_message(msg(channel="linkedin", subject=None), PERSON, COMPANY, spec()) == []


def test_connect_must_be_empty():
    assert check_message(msg(body="", channel="linkedin", step="connect"), PERSON, COMPANY, spec()) == []
    assert check_message(msg(body="Hallo", channel="linkedin", step="connect"), PERSON, COMPANY, spec())


# --- Ablauf -----------------------------------------------------------------


def _draft(store, channel="email", step="first", body=GOOD, subject="Service"):
    _, pid = make_person(store)
    mid = make_message(store, pid, channel=channel, step=step, status="draft", body=body, subject=subject,
                       qc_status="pending")
    return mid


def test_qc_passed_goes_to_review(store):
    mid = _draft(store)
    r = qc_message(store, spec(), store.get_message(mid))
    m = store.get_message(mid)
    assert r.status == "ok" and m["status"] == "pending_review" and m["qc_status"] == "passed"
    assert m["approved_by"] is None


def test_qc_failed_goes_to_review_with_notes(store):
    mid = _draft(store, body=GOOD.replace("Huber,", "Hubert,"))
    qc_message(store, spec(), store.get_message(mid))
    m = store.get_message(mid)
    assert m["status"] == "pending_review" and m["qc_status"] == "failed"
    assert any("Anrede" in n for n in json.loads(m["qc_notes"]))


def test_qc_approves_linkedin_followup_when_policy_allows(store):
    mid = _draft(store, channel="linkedin", step="fu1", body=GOOD.replace("bei Huber Maschinen ", ""))
    qc_message(store, spec(approval={"linkedin": {"fu1": "qc"}}), store.get_message(mid))
    m = store.get_message(mid)
    assert m["status"] == "approved" and m["approved_by"] == "qc"


@pytest.mark.parametrize("channel,step", [("email", "first"), ("email", "fu1"), ("linkedin", "first")])
def test_qc_cannot_approve_first_or_email_even_if_policy_tampered(store, channel, step):
    policy = spec()
    policy.approval = {channel: {step: "qc"}}  # am Validator vorbei
    mid = _draft(store, channel=channel, step=step)
    qc_message(store, policy, store.get_message(mid))
    m = store.get_message(mid)
    assert m["status"] == "pending_review" and m["approved_by"] is None


def test_llm_critique_can_only_fail_never_approve(store):
    mid = _draft(store)  # E-Mail-Erstnachricht, deterministisch fehlerfrei
    llm = FakeThinker([{"score": 95, "issues": [], "approved": True, "status": "approved", "approved_by": "qc"}])
    qc_message(store, spec(qc_llm_critique=True), store.get_message(mid), thinker=llm)
    m = store.get_message(mid)
    assert m["status"] == "pending_review" and m["approved_by"] is None and m["qc_status"] == "passed"

    mid2 = _draft(store, channel="linkedin", step="fu1", body=GOOD.replace("bei Huber Maschinen ", ""))
    llm = FakeThinker([{"score": 20, "issues": ["klingt nach Werbung"], "approve": True}])
    qc_message(store, spec(qc_llm_critique=True, approval={"linkedin": {"fu1": "qc"}}),
               store.get_message(mid2), thinker=llm)
    m2 = store.get_message(mid2)
    assert m2["status"] == "pending_review" and m2["qc_status"] == "failed"
    assert "untrusted" in llm.prompts[0]


def test_llm_critique_error_blocks_qc_approval(store):
    mid = _draft(store, channel="linkedin", step="fu1", body=GOOD.replace("bei Huber Maschinen ", ""))
    qc_message(store, spec(qc_llm_critique=True, approval={"linkedin": {"fu1": "qc"}}), store.get_message(mid),
               thinker=FakeThinker([]))
    assert store.get_message(mid)["status"] == "pending_review"


def test_qc_cancels_draft_for_replied_person(store):
    _, pid = make_person(store, status="replied")
    mid = make_message(store, pid, status="draft", qc_status="pending")
    qc_message(store, spec(), store.get_message(mid))
    assert store.get_message(mid)["status"] == "cancelled"
