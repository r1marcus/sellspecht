# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from sellspecht.db.store import DuplicateMessage, Store, UnknownSignal


def test_duplicate_domain_returns_existing(store):
    cid, created = store.upsert_company("A", "https://www.a.de", source="test")
    cid2, created2 = store.upsert_company("A GmbH", "http://a.de/x", source="test")
    assert created is True and created2 is False and cid == cid2


def test_workspaces_isolated(engine, store):
    other = Store(engine, "w2")
    a, _ = store.upsert_company("A", "a.de", source="t")
    b, _ = other.upsert_company("A", "a.de", source="t")
    assert a != b


def test_company_without_website_allowed_twice(store):
    a, _ = store.upsert_company("Ohne Web", None, source="t")
    b, _ = store.upsert_company("Ohne Web 2", None, source="t")
    assert a != b


def test_unknown_signal_rejected(store):
    cid, _ = store.upsert_company("A", "a.de", source="t")
    with pytest.raises(UnknownSignal):
        store.add_observation(cid, "tippfehler", "x", 0.5, None, "test", None)
    oid = store.add_observation(cid, "stelle_service", "Servicetechniker", 0.8, "https://a.de/jobs", "jobs", None)
    assert store.observations_for(cid)[0]["observation_id"] == oid


def _person(store):
    cid, _ = store.upsert_company("A", "a.de", source="t")
    return store.add_person(cid, full_name="Max Muster", role="Geschäftsführer", source="impressum")


def test_duplicate_message_blocked(store):
    pid = _person(store)
    mid = store.create_message(pid, "linkedin", "first", "Hallo")
    with pytest.raises(DuplicateMessage):
        store.create_message(pid, "linkedin", "first", "Hallo nochmal")
    store.set_message_status(mid, "rejected")
    assert store.create_message(pid, "linkedin", "first", "Neu")


def test_claim_once(store):
    mid = store.create_message(_person(store), "linkedin", "first", "Hallo")
    store.set_message_status(mid, "approved", approved_by="human")
    assert store.claim_message(mid) is True
    assert store.claim_message(mid) is False
    assert store.get_message(mid)["status"] == "sending"


def test_failure_backoff(store):
    cid, _ = store.upsert_company("A", "a.de", source="t")
    assert [c["company_id"] for c in store.companies_needing("enrich", 10)] == [cid]
    store.mark_failure(cid, "enrich", "timeout")
    assert store.companies_needing("enrich", 10) == []
    assert store.get_company(cid)["last_failure"] == "timeout"


def test_update_rejects_unknown_column(store):
    cid, _ = store.upsert_company("A", "a.de", source="t")
    with pytest.raises(ValueError):
        store.update_company(cid, evil=1)


def test_score_roundtrip(store):
    cid, _ = store.upsert_company("A", "a.de", source="t")
    store.save_score(cid, 80, 20, 48.0, {"fit": {}}, "v1")
    s = store.latest_score(cid)
    assert s["fit"] == 80 and s["breakdown"] == {"fit": {}}
