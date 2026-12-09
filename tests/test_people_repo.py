# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import timedelta
from pathlib import Path

from sellspecht.db.store import now
from sellspecht.people import repo
from sellspecht.profile.loader import load_profile

PROFILE = load_profile(Path(__file__).parent.parent / "profiles" / "beispiel.yaml")


def _scored_company(store, name="Muster GmbH", domain="muster.de", fit=70):
    cid, _ = store.upsert_company(name, domain, source="t")
    store.update_company(cid, status="scored")
    store.save_score(cid, fit, 0, float(fit), {}, "v")
    return cid


def test_companies_needing_people_filters(store):
    good = _scored_company(store)
    _scored_company(store, "Schwach", "schwach.de", fit=20)
    unscored, _ = store.upsert_company("Neu", "neu.de", source="t")
    done = _scored_company(store, "Fertig", "fertig.de")
    store.update_company(done, people_checked_at=now())
    old = _scored_company(store, "Alt", "alt.de")
    store.update_company(old, people_checked_at=now() - timedelta(days=45))
    ids = {c["company_id"] for c in repo.companies_needing_people(store, PROFILE, 10)}
    assert ids == {good, old} and unscored not in ids


def test_no_personas_means_no_work(store):
    _scored_company(store)
    empty = PROFILE.model_copy(update={"personas": PROFILE.personas.model_copy(update={"roles": []})})
    assert repo.companies_needing_people(store, empty, 10) == []


def test_suppressed_domain_company_skipped(store):
    _scored_company(store)
    store.add_suppression("domain", "muster.de")
    assert repo.companies_needing_people(store, PROFILE, 10) == []


def test_upsert_person_dedupes_by_name_key_and_fills_gaps(store):
    cid = _scored_company(store)
    pid, status = repo.upsert_person(store, cid, "Dr. Jörg Müller", "Geschäftsführer", None, None, "website")
    assert status == "new"
    pid2, status2 = repo.upsert_person(store, cid, "Joerg Mueller", "Geschäftsführer", "Herr",
                                       "https://www.linkedin.com/in/joerg-mueller", "search")
    assert pid2 == pid and status2 == "existing"
    p = store.people_for(cid)[0]
    assert len(store.people_for(cid)) == 1
    assert p["salutation"] == "Herr" and p["linkedin_url"] == "linkedin.com/in/joerg-mueller"


def test_upsert_person_blocks_suppressed_linkedin(store):
    cid = _scored_company(store)
    store.add_suppression("linkedin", "linkedin.com/in/gesperrt")
    pid, status = repo.upsert_person(store, cid, "Max Muster", "CEO", None, "linkedin.com/in/gesperrt", "search")
    assert pid is None and status == "suppressed" and store.people_for(cid) == []


def test_upsert_person_linkedin_collision_keeps_person_without_url(store):
    a = _scored_company(store)
    b = _scored_company(store, "Andere", "andere.de")
    repo.upsert_person(store, a, "Max Muster", "CEO", None, "linkedin.com/in/max", "search")
    pid, status = repo.upsert_person(store, b, "Max Muster", "CEO", None, "linkedin.com/in/max", "search")
    assert pid and status == "new"
    assert store.people_for(b)[0]["linkedin_url"] is None


def test_rescore_uses_persona_and_evidence(store):
    cid = _scored_company(store)
    pid = store.add_person(cid, "Max Muster", source="impressum", role="Geschäftsführer")
    azubi, _ = repo.upsert_person(store, cid, "Lisa Lern", "Azubi Service", None, None, "website")
    unknown = store.add_person(cid, "Ute Buch", source="website", role="Buchhalterin")
    repo.add_evidence(store, cid, pid, "impressum", "https://muster.de/impressum", "Geschäftsführer: Max Muster")
    repo.rescore_company(store, PROFILE, cid)
    by = {p["full_name"]: p for p in store.people_for(cid)}
    assert by["Max Muster"]["persona"] == "geschaeftsfuehrung" and by["Max Muster"]["decision_level"] == "gf"
    assert by["Max Muster"]["person_score"] >= 80
    assert by["Ute Buch"]["person_score"] == 0 and by["Ute Buch"]["persona"] is None
    assert azubi is None or by["Lisa Lern"]["person_score"] == 0
    assert unknown


def test_evidence_dedup(store):
    cid = _scored_company(store)
    repo.add_evidence(store, cid, None, "email", "https://muster.de/kontakt", "info@muster.de")
    repo.add_evidence(store, cid, None, "email", "https://muster.de/kontakt", "info@muster.de")
    assert len(repo.evidence_for(store, cid)) == 1


def test_company_by_domain(store):
    cid = _scored_company(store)
    assert repo.company_by_domain(store, "https://www.Muster.de/x")["company_id"] == cid
    assert repo.company_by_domain(store, "nix.de") is None
