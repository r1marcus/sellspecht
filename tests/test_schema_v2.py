# SPDX-License-Identifier: AGPL-3.0-or-later
from sqlalchemy import inspect, text

from sellspecht.db.store import Store, make_engine


def test_additive_migration_from_v1(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/old.db")
    with eng.begin() as c:  # Tabelle im Stand v1, ohne neue Spalten
        c.execute(text("CREATE TABLE people (person_id VARCHAR(36) PRIMARY KEY, workspace_id VARCHAR(64) NOT NULL,"
                       " company_id VARCHAR(36) NOT NULL, full_name TEXT NOT NULL, source VARCHAR(64) NOT NULL,"
                       " email_status VARCHAR(16) NOT NULL DEFAULT 'unknown',"
                       " created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,"
                       " updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL)"))
    Store(eng, "w").init_schema()
    cols = {c["name"] for c in inspect(eng).get_columns("people")}
    assert {"person_score", "linkedin_status", "status", "next_followup_at"} <= cols
    assert "events" in inspect(eng).get_table_names()


def test_schema_version_bumped(store):
    store.init_schema()
    assert store.schema_version() == "2"


def test_suppression_blocks_email_domain_and_linkedin(store):
    store.add_suppression("domain", "Sperrfirma-Beispiel.de", reason="nie anschreiben")
    store.add_suppression("email", "Max@Beispiel.de", reason="abgemeldet")
    store.add_suppression("linkedin", "https://www.linkedin.com/in/max-muster/", reason="manuell")
    assert store.is_suppressed(email="info@sperrfirma-beispiel.de")
    assert store.is_suppressed(domain="https://www.sperrfirma-beispiel.de/kontakt")
    assert store.is_suppressed(email="max@beispiel.de")
    assert store.is_suppressed(linkedin="linkedin.com/in/max-muster")
    assert not store.is_suppressed(email="erika@beispiel.de")
    store.add_suppression("domain", "sperrfirma-beispiel.de")  # doppelt: kein Fehler
    assert len(store.list_suppressions()) == 3


def test_draft_status_allowed(store):
    store.init_schema()
    cid, _ = store.upsert_company("A", "a.de", source="t")
    pid = store.add_person(cid, "Max Muster", source="t")
    mid = store.create_message(pid, "email", "first", "Hallo")
    store.set_message_status(mid, "draft")
    assert store.get_message(mid)["status"] == "draft"
