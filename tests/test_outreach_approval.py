# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from sellspecht.outreach.approval import ApprovalError, approve, reject
from outreach_util import make_message, make_person, spec


def test_human_approves_pending(store):
    _, pid = make_person(store)
    mid = make_message(store, pid)
    approve(store, mid, "human")
    m = store.get_message(mid)
    assert m["status"] == "approved" and m["approved_by"] == "human" and m["approved_at"] is not None


@pytest.mark.parametrize("by", ["llm", "claude", "model", "", "HUMAN", None])
def test_only_human_or_qc(store, by):
    _, pid = make_person(store)
    mid = make_message(store, pid)
    with pytest.raises(ApprovalError):
        approve(store, mid, by)
    assert store.get_message(mid)["status"] == "pending_review"


@pytest.mark.parametrize("channel,step", [("email", "first"), ("email", "fu1"), ("email", "fu2"),
                                          ("linkedin", "first"), ("linkedin", "connect")])
def test_qc_can_never_approve_first_or_email(store, channel, step):
    # selbst wenn jemand das Profil am Validator vorbei manipuliert
    policy = spec()
    policy.approval = {channel: {step: "qc"}}
    _, pid = make_person(store)
    mid = make_message(store, pid, channel=channel, step=step)
    with pytest.raises(ApprovalError, match="Mensch"):
        approve(store, mid, "qc", policy=policy)
    assert store.get_message(mid)["status"] == "pending_review"


def test_qc_approves_linkedin_followup_only_when_policy_says_so(store):
    _, pid = make_person(store)
    mid = make_message(store, pid, channel="linkedin", step="fu1")
    with pytest.raises(ApprovalError):
        approve(store, mid, "qc", policy=spec())  # Standard: human
    with pytest.raises(ApprovalError):
        approve(store, mid, "qc")  # ohne Politik nie
    approve(store, mid, "qc", policy=spec(approval={"linkedin": {"fu1": "qc"}}))
    assert store.get_message(mid)["approved_by"] == "qc"


def test_qc_needs_passed_check(store):
    _, pid = make_person(store)
    mid = make_message(store, pid, channel="linkedin", step="fu1", qc_status="failed")
    with pytest.raises(ApprovalError):
        approve(store, mid, "qc", policy=spec(approval={"linkedin": {"fu1": "qc"}}))


def test_only_from_pending_review(store):
    _, pid = make_person(store)
    mid = make_message(store, pid, status="draft")
    with pytest.raises(ApprovalError):
        approve(store, mid, "human")
    mid2 = make_message(store, pid, step="fu1", status="sent")
    with pytest.raises(ApprovalError):
        approve(store, mid2, "human")


def test_reject(store):
    _, pid = make_person(store)
    mid = make_message(store, pid)
    reject(store, mid, "passt nicht")
    assert store.get_message(mid)["status"] == "rejected"
