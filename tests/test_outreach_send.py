# SPDX-License-Identifier: AGPL-3.0-or-later
"""Harte Garantien beim Senden – nur FakeChannel, nie echter Versand."""

import threading
from datetime import timedelta

import pytest

from sellspecht.db.store import make_engine, Store
from sellspecht.outreach import repo
from sellspecht.outreach.approval import approve
from sellspecht.outreach.channels import Checkpoint, FakeChannel
from sellspecht.outreach.send import in_window, send_approved
from sellspecht.outreach.write import plan_next
from outreach_util import IN_WINDOW, make_message, make_person, spec

NOW = IN_WINDOW


def _approved(store, pid=None, **kw):
    if pid is None:
        _, pid = make_person(store)
    mid = make_message(store, pid, **kw)
    approve(store, mid, "human")
    return mid


def _channels(**kw):
    return {"email": FakeChannel("email", **kw), "linkedin": FakeChannel("linkedin")}


# --- nie ohne Freigabe -------------------------------------------------------


@pytest.mark.parametrize("status", ["draft", "pending_review", "rejected", "cancelled", "failed", "sent"])
def test_never_sends_without_approved(store, status):
    _, pid = make_person(store)
    make_message(store, pid, status=status)
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["email"].sent == []


def test_sends_approved_and_records_everything(store):
    _, pid = make_person(store)
    mid = _approved(store, pid)
    ch = _channels()
    results = send_approved(store, spec(), ch, now=NOW)
    m = store.get_message(mid)
    assert [r.status for r in results] == ["ok"]
    assert m["status"] == "sent" and m["maybe_sent"] and m["external_id"] == "<fake-1@email>"
    assert m["sent_at"] == NOW
    p = repo.get_person(store, pid)
    assert p["last_contact_at"] == NOW and p["next_followup_at"] == NOW + timedelta(days=7)
    assert p["status"] == "contacted"
    assert ch["email"].closed


def test_invalid_approved_by_never_sent(store):
    _, pid = make_person(store)
    mid = make_message(store, pid, status="approved", approved_by="llm")
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["email"].sent == [] and store.get_message(mid)["status"] == "pending_review"


def test_qc_approval_revoked_when_policy_changes(store):
    _, pid = make_person(store)
    mid = make_message(store, pid, channel="linkedin", step="fu1")
    policy = spec(approval={"linkedin": {"fu1": "qc"}})
    approve(store, mid, "qc", policy=policy)
    repo.update_person(store, pid, linkedin_status="connected")
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)  # Regel zurückgenommen
    assert ch["linkedin"].sent == [] and store.get_message(mid)["status"] == "pending_review"


def test_qc_approved_first_email_in_db_is_not_sent(store):
    """Selbst wenn jemand approved_by='qc' direkt in die DB schreibt."""
    _, pid = make_person(store)
    mid = make_message(store, pid, status="approved", approved_by="qc")
    ch = _channels()
    send_approved(store, spec(approval={}), ch, now=NOW)
    assert ch["email"].sent == [] and store.get_message(mid)["status"] == "pending_review"


# --- atomarer Claim, maybe_sent ----------------------------------------------


def test_double_claim_impossible(store):
    mid = _approved(store)
    assert store.claim_message(mid) is True
    assert store.claim_message(mid) is False


def test_concurrent_claims_only_one_wins(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/c.db")
    s = Store(engine, "w1")
    s.init_schema()
    mid = _approved(s)
    wins = []
    barrier = threading.Barrier(8)

    def worker():
        st = Store(engine, "w1")
        barrier.wait()
        wins.append(st.claim_message(mid))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wins.count(True) == 1


def test_maybe_sent_never_resent(store):
    _, pid = make_person(store)
    mid = make_message(store, pid, status="approved", approved_by="human", maybe_sent=True)
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["email"].sent == []
    assert store.get_message(mid)["status"] == "failed"


def test_mark_maybe_sent_only_once(store):
    mid = _approved(store)
    store.claim_message(mid)
    assert repo.mark_maybe_sent(store, mid) is True
    assert repo.mark_maybe_sent(store, mid) is False


def test_failure_sets_failed_keeps_maybe_sent_and_no_retry(store):
    mid = _approved(store)
    ch = _channels(fail_with=RuntimeError("SMTP 421"))
    r = send_approved(store, spec(), ch, now=NOW)
    m = store.get_message(mid)
    assert r[0].status == "red" and m["status"] == "failed" and m["maybe_sent"] and "421" in m["error"]
    ok = _channels()
    send_approved(store, spec(), ok, now=NOW + timedelta(minutes=5))
    assert ok["email"].sent == []


def test_maybe_sent_set_before_channel_call(store):
    mid = _approved(store)
    seen = {}

    class Spy(FakeChannel):
        def send(self, message, person):
            seen.update(store.get_message(mid))
            return "x"

    send_approved(store, spec(), {"email": Spy("email")}, now=NOW)
    assert seen["maybe_sent"] is True and seen["status"] == "sending"


def test_stuck_sending_becomes_failed(store):
    mid = _approved(store)
    store.claim_message(mid)
    repo.update_message(store, mid, updated_at=NOW - timedelta(hours=2))
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert store.get_message(mid)["status"] == "failed" and ch["email"].sent == []


# --- Sperrliste, Stopp ---------------------------------------------------------


@pytest.mark.parametrize("kind,value", [("email", "max@huber-maschinen.de"), ("domain", "huber-maschinen.de")])
def test_suppression_checked_at_send(store, kind, value):
    mid = _approved(store)
    store.add_suppression(kind, value, "Abmeldung")  # nach der Freigabe gesperrt
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["email"].sent == [] and store.get_message(mid)["status"] == "cancelled"


def test_linkedin_suppression(store):
    _, pid = make_person(store, linkedin_status="connected")
    mid = _approved(store, pid, channel="linkedin")
    store.add_suppression("linkedin", "https://www.linkedin.com/in/max-huber")
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["linkedin"].sent == [] and store.get_message(mid)["status"] == "cancelled"


@pytest.mark.parametrize("status", ["replied", "bounced", "unsubscribed"])
def test_no_followup_sent_after_stop_status(store, status):
    _, pid = make_person(store)
    make_message(store, pid, status="sent")
    fu = _approved(store, pid, step="fu1")
    repo.update_person(store, pid, status=status)
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["email"].sent == [] and store.get_message(fu)["status"] == "cancelled"


def test_no_followup_after_reply_event(store):
    from sqlalchemy import insert

    from sellspecht.db import schema as t

    _, pid = make_person(store)
    make_message(store, pid, status="sent")
    fu = _approved(store, pid, step="fu1")
    with store.engine.begin() as c:
        c.execute(insert(t.events).values(event_id="e1", workspace_id="w1", person_id=pid, channel="email",
                                          kind="reply", occurred_at=NOW))
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["email"].sent == [] and store.get_message(fu)["status"] == "cancelled"


def test_full_sequence_stops_after_reply(store):
    """first gesendet → Antwort (Stufe 5 setzt replied) → kein fu1 wird geplant oder gesendet."""
    _, pid = make_person(store)
    _approved(store, pid)
    send_approved(store, spec(), _channels(), now=NOW)
    repo.update_person(store, pid, status="replied")
    later = NOW + timedelta(days=30)
    person = repo.get_person(store, pid)
    assert plan_next(person, repo.messages_for_people(store, [pid])[pid], spec(), later) is None


# --- Fenster, Limits, Probe ----------------------------------------------------


def test_window():
    s = spec()
    assert in_window(s, NOW)
    assert not in_window(s, NOW.replace(hour=20))  # 21:00 Berlin
    assert not in_window(s, NOW + timedelta(days=3))  # Samstag


def test_outside_window_nothing_sent(store):
    mid = _approved(store)
    ch = _channels()
    r = send_approved(store, spec(), ch, now=NOW.replace(hour=22))
    assert ch["email"].sent == [] and store.get_message(mid)["status"] == "approved"
    assert "Versandfenster" in r[0].reason


def test_daily_limit(store):
    for i in range(3):
        _, pid = make_person(store, name=f"Max Huber{i}", email=f"m{i}@huber-maschinen.de", linkedin=None)
        _approved(store, pid)
    ch = _channels()
    r = send_approved(store, spec(daily_limits={"email": 2}), ch, now=NOW)
    assert len(ch["email"].sent) == 2 and any("Tageslimit" in x.reason for x in r)
    send_approved(store, spec(daily_limits={"email": 2}), ch, now=NOW + timedelta(hours=1))
    assert len(ch["email"].sent) == 2
    send_approved(store, spec(daily_limits={"email": 2}), ch, now=NOW + timedelta(days=1))
    assert len(ch["email"].sent) == 3


def test_channel_cap_applies(store):
    for i in range(2):
        _, pid = make_person(store, name=f"Max Huber{i}", email=f"m{i}@huber-maschinen.de", linkedin=None)
        _approved(store, pid)
    ch = {"email": FakeChannel("email", max_per_day=1)}
    send_approved(store, spec(channels=["email"]), ch, now=NOW)
    assert len(ch["email"].sent) == 1


def test_probe_not_configured_skips(store):
    mid = _approved(store)
    ch = _channels(ok=False, reason="SMTP nicht eingerichtet")
    r = send_approved(store, spec(), ch, now=NOW)
    assert ch["email"].sent == [] and store.get_message(mid)["status"] == "approved"
    assert any("SMTP nicht eingerichtet" in x.reason for x in r)


def test_linkedin_message_waits_until_connected(store):
    _, pid = make_person(store, linkedin_status="requested")
    mid = _approved(store, pid, channel="linkedin")
    ch = _channels()
    send_approved(store, spec(), ch, now=NOW)
    assert ch["linkedin"].sent == [] and store.get_message(mid)["status"] == "approved"
    assert not store.get_message(mid)["maybe_sent"]


def test_connect_sets_requested(store):
    _, pid = make_person(store)
    _approved(store, pid, channel="linkedin", step="connect", body="")
    send_approved(store, spec(), _channels(), now=NOW)
    assert repo.get_person(store, pid)["linkedin_status"] == "requested"


def test_checkpoint_stops_channel_and_marks(store):
    for i in range(2):
        _, pid = make_person(store, name=f"Max Huber{i}", email=None, linkedin=f"https://www.linkedin.com/in/m{i}")
        _approved(store, pid, channel="linkedin", step="connect", body="")
    li = FakeChannel("linkedin", fail_with=Checkpoint("captcha"))
    r = send_approved(store, spec(), {"linkedin": li, "email": FakeChannel()}, now=NOW)
    assert any(x.status == "red" and "Sicherheitsprüfung" in x.reason for x in r)
    statuses = sorted(m["status"] for m in repo.messages_with_status(store, "approved")) + \
        [m["status"] for m in repo.messages_with_status(store, "failed")]
    assert statuses == ["approved", "failed"]  # zweite nicht mehr versucht
    assert store.get_setting("linkedin_checkpoint_at")


def test_dry_run_changes_nothing(store):
    mid = _approved(store)
    ch = _channels()
    r = send_approved(store, spec(), ch, now=NOW, dry_run=True)
    assert ch["email"].sent == [] and store.get_message(mid)["status"] == "approved"
    assert "würde senden" in r[0].reason
