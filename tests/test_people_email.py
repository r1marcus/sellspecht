# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest

from sellspecht.people import repo
from sellspecht.people.email import DnsMx, MxTemporary, verify_person
from sellspecht.profile.loader import load_profile

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")


class FakeMx:
    def __init__(self, result=True, error=False):
        self.result, self.error, self.asked = result, error, []

    def has_mx(self, domain):
        self.asked.append(domain)
        if self.error:
            raise MxTemporary("Timeout")
        return self.result


def _company(store):
    cid, _ = store.upsert_company("Muster GmbH", "muster.de", source="t")
    store.update_company(cid, status="scored")
    return cid


def _person(store, cid, name, score=90, role="Geschäftsführer"):
    pid = store.add_person(cid, name, source="website", role=role)
    from sellspecht.people.names import split_name
    first, last = split_name(name)
    repo.update_person(store, pid, person_score=score, first_name=first, last_name=last)
    return pid


def _seen(store, cid, email, pid=None):
    repo.add_evidence(store, cid, pid, "email", "https://muster.de/kontakt", email)


def _p(store, pid):
    return next(p for p in store.people_for(store.get_person_company(pid)) if p["person_id"] == pid) \
        if hasattr(store, "get_person_company") else \
        next(p for c in store.list_companies() for p in store.people_for(c["company_id"]) if p["person_id"] == pid)


def test_found_via_person_linked_evidence(store):
    cid = _company(store)
    pid = _person(store, cid, "Jörg Müller")
    _seen(store, cid, "joerg.mueller@muster.de", pid)
    res = verify_person(store, PROFILE, pid, FakeMx(True))
    p = _p(store, pid)
    assert res.status == "ok" and p["email"] == "joerg.mueller@muster.de" and p["email_status"] == "found"
    assert p["email_checked_at"] is not None


def test_found_via_name_match_of_company_level_address(store):
    cid = _company(store)
    pid = _person(store, cid, "Jörg Müller")
    _seen(store, cid, "info@muster.de")
    _seen(store, cid, "j.mueller@muster.de")
    verify_person(store, PROFILE, pid, FakeMx(True))
    p = _p(store, pid)
    assert p["email"] == "j.mueller@muster.de" and p["email_status"] == "found"


def test_pattern_from_other_persons_address(store):
    cid = _company(store)
    known = _person(store, cid, "Anna Beispiel", role="Leiter Service")
    _seen(store, cid, "anna.beispiel@muster.de", known)
    pid = _person(store, cid, "Jörg Müller")
    verify_person(store, PROFILE, pid, FakeMx(True))
    p = _p(store, pid)
    assert p["email"] == "joerg.mueller@muster.de" and p["email_status"] == "pattern"


def test_pattern_initial_dot_lastname(store):
    cid = _company(store)
    known = _person(store, cid, "Anna Beispiel")
    _seen(store, cid, "a.beispiel@muster.de", known)
    pid = _person(store, cid, "Max Müller")
    verify_person(store, PROFILE, pid, FakeMx(True))
    assert _p(store, pid)["email"] == "m.mueller@muster.de"


def test_no_evidence_no_pattern_is_unknown_and_stores_no_guess(store):
    cid = _company(store)
    pid = _person(store, cid, "Max Muster")
    _seen(store, cid, "info@muster.de")
    res = verify_person(store, PROFILE, pid, FakeMx(True))
    p = _p(store, pid)
    assert p["email"] is None and p["email_status"] == "unknown" and p["email_checked_at"] is not None
    assert res.status == "ok"


def test_no_mx(store):
    cid = _company(store)
    pid = _person(store, cid, "Max Muster")
    _seen(store, cid, "max.muster@muster.de", pid)
    verify_person(store, PROFILE, pid, FakeMx(False))
    assert _p(store, pid)["email_status"] == "no_mx"


def test_mx_skipped_honestly_without_checker(store):
    cid = _company(store)
    pid = _person(store, cid, "Max Muster")
    _seen(store, cid, "max.muster@muster.de", pid)
    res = verify_person(store, PROFILE, pid, None)
    assert _p(store, pid)["email_status"] == "found"
    assert res.counts["mx_skipped"] == 1 and "MX" in res.reason and "extra email" in res.reason


def test_temporary_dns_error_is_red_and_retried_later(store):
    cid = _company(store)
    pid = _person(store, cid, "Max Muster")
    _seen(store, cid, "max.muster@muster.de", pid)
    res = verify_person(store, PROFILE, pid, FakeMx(error=True))
    assert res.status == "red" and _p(store, pid)["email_checked_at"] is None
    assert repo.people_needing_email(store, PROFILE, 10) == []  # erst nach der Wartezeit wieder dran


def test_invalid_address(store):
    cid = _company(store)
    pid = _person(store, cid, "Max Muster")
    repo.add_evidence(store, cid, pid, "email", "https://muster.de", "max..muster@@muster.de")
    verify_person(store, PROFILE, pid, FakeMx(True))
    p = _p(store, pid)
    assert p["email_status"] == "invalid" and p["email"] is None


def test_suppressed_email_never_stored(store):
    cid = _company(store)
    pid = _person(store, cid, "Max Muster")
    _seen(store, cid, "max.muster@muster.de", pid)
    store.add_suppression("email", "max.muster@muster.de")
    res = verify_person(store, PROFILE, pid, FakeMx(True))
    p = _p(store, pid)
    assert p["email"] is None and p["email_status"] == "unknown" and res.counts["suppressed"] == 1


def test_email_owned_by_other_person_not_duplicated(store):
    cid = _company(store)
    a = _person(store, cid, "Max Muster")
    b = _person(store, cid, "Moritz Muster")
    _seen(store, cid, "muster@muster.de", a)
    verify_person(store, PROFILE, a, FakeMx(True))
    _seen(store, cid, "muster@muster.de", b)
    verify_person(store, PROFILE, b, FakeMx(True))
    assert _p(store, b)["email"] is None


def test_people_needing_email_threshold(store):
    cid = _company(store)
    hi = _person(store, cid, "Max Muster", score=90)
    _person(store, cid, "Ute Niedrig", score=10)
    ids = [p["person_id"] for p in repo.people_needing_email(store, PROFILE, 10)]
    assert ids == [hi]
    _seen(store, cid, "max.muster@muster.de", hi)
    verify_person(store, PROFILE, hi, FakeMx(True))
    assert repo.people_needing_email(store, PROFILE, 10) == []


def test_no_smtp_probing_in_module():
    import sellspecht.people.email as mod
    src = Path(mod.__file__).read_text()
    assert "smtplib" not in src and "RCPT" not in src.replace("RCPT-Probing", "")


class _Answers(list):
    pass


class FakeResolver:
    def __init__(self, mx=None, a=None, exc=None):
        self.mx, self.a, self.exc = mx, a, exc

    def resolve(self, domain, rtype):
        import dns.resolver
        if self.exc and rtype == "MX":
            raise self.exc
        data = self.mx if rtype == "MX" else self.a
        if not data:
            raise dns.resolver.NoAnswer()
        return data


class _MxRec:
    def __init__(self, host):
        self.exchange = host


def test_dnsmx_logic_with_fake_resolver():
    pytest.importorskip("dns")  # optionales Extra (people)
    import dns.exception
    import dns.resolver

    assert DnsMx(FakeResolver(mx=[_MxRec("mail.muster.de.")])).has_mx("muster.de") is True
    assert DnsMx(FakeResolver(mx=[_MxRec(".")])).has_mx("muster.de") is False  # Null-MX
    assert DnsMx(FakeResolver(a=["1.2.3.4"])).has_mx("muster.de") is True  # implizites MX über A-Eintrag
    assert DnsMx(FakeResolver()).has_mx("muster.de") is False
    assert DnsMx(FakeResolver(exc=dns.resolver.NXDOMAIN())).has_mx("muster.de") is False
    with pytest.raises(MxTemporary):
        DnsMx(FakeResolver(exc=dns.exception.Timeout())).has_mx("muster.de")
