# SPDX-License-Identifier: AGPL-3.0-or-later
"""Datenbankschema. Garantien (Dubletten, Send-once) stehen hier als Indizes, nicht im Code."""

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, MetaData, String, Table, Text,
    false, func,
)

metadata = MetaData()


_PK = {"companies": "company_id", "people": "person_id", "observations": "observation_id",
       "scores": "score_id", "messages": "message_id", "runs": "run_id", "events": "event_id",
       "suppressions": "suppression_id", "labels": "label_id"}


def _base(name: str, *cols, **kw) -> Table:
    return Table(
        name, metadata,
        Column(_PK[name], String(36), primary_key=True),
        Column("workspace_id", String(64), nullable=False, index=True),
        *cols,
        Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
        Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
        **kw,
    )


companies = _base(
    "companies",
    Column("name", Text, nullable=False),
    Column("website", Text), Column("domain", String(255)), Column("linkedin_url", String(255)),
    Column("street", Text), Column("city", Text), Column("postal_code", String(16)),
    Column("country", String(2)), Column("region", Text),
    Column("employees_min", Integer), Column("employees_max", Integer),
    Column("description", Text), Column("page_text", Text),
    Column("legal_form", Text), Column("register_court", Text), Column("register_number", Text),
    Column("source", String(64), nullable=False),
    Column("status", String(32), nullable=False, server_default="new"),
    Column("enriched_at", DateTime(timezone=True)), Column("signals_checked_at", DateTime(timezone=True)),
    Column("scored_at", DateTime(timezone=True)), Column("last_checked_at", DateTime(timezone=True)),
    Column("last_failure", Text), Column("last_failure_step", String(32)),
    Column("retry_after", DateTime(timezone=True)),
    Column("failure_count", Integer, nullable=False, server_default="0"),
    # v2 – Stufe 2: wann zuletzt nach Entscheidern gesucht wurde
    Column("people_checked_at", DateTime(timezone=True)),
)
Index("uq_companies_domain", companies.c.workspace_id, companies.c.domain, unique=True,
      sqlite_where=companies.c.domain.isnot(None), postgresql_where=companies.c.domain.isnot(None))
Index("uq_companies_linkedin", companies.c.workspace_id, companies.c.linkedin_url, unique=True,
      sqlite_where=companies.c.linkedin_url.isnot(None), postgresql_where=companies.c.linkedin_url.isnot(None))

people = _base(
    "people",
    Column("company_id", String(36), ForeignKey("companies.company_id"), nullable=False),
    Column("full_name", Text, nullable=False), Column("first_name", Text), Column("last_name", Text),
    Column("salutation", String(16)), Column("role", Text),
    Column("linkedin_url", String(255)), Column("email", String(255)),
    Column("email_status", String(16), nullable=False, server_default="unknown"),
    Column("source", String(64), nullable=False),
    # v2 – Stufe 1b/2: Personen-Score und Persona (Zuordnung zu profile.personas)
    Column("person_score", Integer), Column("persona", String(64)),
    Column("decision_level", String(16)),  # z. B. gf | bereichsleitung | fach | unbekannt
    Column("email_checked_at", DateTime(timezone=True)),
    # v2 – Stufe 3/4: Kontaktverlauf je Person
    Column("status", String(32), nullable=False, server_default="new"),
    Column("linkedin_status", String(16), nullable=False, server_default="none"),  # none|requested|connected
    Column("connected_at", DateTime(timezone=True)),
    Column("last_contact_at", DateTime(timezone=True)),
    Column("next_followup_at", DateTime(timezone=True)),
)
Index("uq_people_linkedin", people.c.workspace_id, people.c.linkedin_url, unique=True,
      sqlite_where=people.c.linkedin_url.isnot(None), postgresql_where=people.c.linkedin_url.isnot(None))
Index("uq_people_email", people.c.workspace_id, people.c.email, unique=True,
      sqlite_where=people.c.email.isnot(None), postgresql_where=people.c.email.isnot(None))
Index("uq_people_company_name", people.c.workspace_id, people.c.company_id, people.c.full_name, unique=True)

signal_codes = Table(
    "signal_codes", metadata,
    Column("code", String(64), primary_key=True),
    Column("description", Text, nullable=False),
)

observations = _base(
    "observations",
    Column("company_id", String(36), ForeignKey("companies.company_id"), nullable=False, index=True),
    Column("signal_code", String(64), ForeignKey("signal_codes.code"), nullable=False),
    Column("value", Text, nullable=False), Column("confidence", Float, nullable=False),
    Column("evidence_url", Text), Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("source_module", String(64), nullable=False), Column("run_id", String(36)),
)

scores = _base(
    "scores",
    Column("company_id", String(36), ForeignKey("companies.company_id"), nullable=False, index=True),
    Column("fit", Integer, nullable=False), Column("intent", Integer, nullable=False),
    Column("priority", Float, nullable=False), Column("breakdown", JSON, nullable=False),
    Column("profile_version", String(64), nullable=False),
    Column("computed_at", DateTime(timezone=True), nullable=False),
)

MESSAGE_STATUSES = ("draft", "pending_review", "approved", "sending", "sent", "failed", "rejected", "cancelled")
messages = _base(
    "messages",
    Column("person_id", String(36), ForeignKey("people.person_id"), nullable=False),
    Column("channel", String(16), nullable=False), Column("step", String(32), nullable=False),
    Column("body", Text, nullable=False),
    Column("status", String(16), nullable=False, server_default="pending_review"),
    Column("approved_by", String(16)), Column("maybe_sent", Boolean, nullable=False, server_default=false()),
    Column("sent_at", DateTime(timezone=True)),
    # v2 – Stufe 4: Betreff, Qualitätsprüfung, Freigabe-Charge, Kanal-ID, Fehler
    Column("subject", Text),
    Column("qc_status", String(16), nullable=False, server_default="pending"),  # pending|passed|failed
    Column("qc_notes", Text),
    Column("batch_id", String(36)), Column("approved_at", DateTime(timezone=True)),
    Column("external_id", String(255)), Column("parent_message_id", String(36)),
    Column("error", Text),
)
_live = messages.c.status.notin_(["rejected", "cancelled"])
Index("uq_messages_step", messages.c.workspace_id, messages.c.person_id, messages.c.channel, messages.c.step,
      unique=True, sqlite_where=_live, postgresql_where=_live)

runs = _base(
    "runs",
    Column("phase", String(32), nullable=False), Column("action", String(32), nullable=False),
    Column("status", String(8), nullable=False), Column("reason", Text, nullable=False, server_default=""),
    Column("counts", JSON), Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
)

settings = Table(
    "settings", metadata,
    Column("workspace_id", String(64), primary_key=True),
    Column("key", String(64), primary_key=True),
    Column("value", Text),
)

# --- v2 ---------------------------------------------------------------------

EVENT_KINDS = ("reply", "bounce", "connection_accepted", "meeting", "unsubscribe", "outcome")
events = _base(
    "events",
    Column("company_id", String(36), ForeignKey("companies.company_id"), index=True),
    Column("person_id", String(36), ForeignKey("people.person_id"), index=True),
    Column("message_id", String(36), ForeignKey("messages.message_id")),
    Column("channel", String(16), nullable=False), Column("kind", String(32), nullable=False),
    Column("sentiment", String(16)),  # positive | neutral | negative | null
    Column("body", Text), Column("external_id", String(255)),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
)
Index("uq_events_external", events.c.workspace_id, events.c.channel, events.c.external_id, unique=True,
      sqlite_where=events.c.external_id.isnot(None), postgresql_where=events.c.external_id.isnot(None))

SUPPRESSION_KINDS = ("domain", "email", "linkedin")
suppressions = _base(
    "suppressions",
    Column("kind", String(16), nullable=False), Column("value", String(255), nullable=False),
    Column("reason", Text),
)
Index("uq_suppressions", suppressions.c.workspace_id, suppressions.c.kind, suppressions.c.value, unique=True)

labels = _base(  # menschliche Urteile über Firmen – für Abnahme (Stufe 1b) und Lernen (Stufe 6)
    "labels",
    Column("company_id", String(36), ForeignKey("companies.company_id"), index=True),
    Column("domain", String(255)), Column("label", Integer, nullable=False),  # 0–100
    Column("source", String(64), nullable=False), Column("note", Text),
)

SCHEMA_VERSION = "2"

# --- Stufe 2 ----------------------------------------------------------------
EVIDENCE_KINDS = ("impressum", "website", "linkedin", "search", "email")
people_evidence = Table(  # Belege: woher wissen wir, dass es diese Person (bzw. E-Mail-Adresse) gibt
    "people_evidence", metadata,
    Column("evidence_id", String(36), primary_key=True),
    Column("workspace_id", String(64), nullable=False, index=True),
    Column("company_id", String(36), ForeignKey("companies.company_id"), nullable=False, index=True),
    Column("person_id", String(36), ForeignKey("people.person_id"), index=True),  # leer: Adresse ohne Person
    Column("kind", String(16), nullable=False),
    Column("url", Text), Column("quote", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)
Index("uq_people_evidence", people_evidence.c.workspace_id, people_evidence.c.company_id,
      people_evidence.c.kind, people_evidence.c.quote, people_evidence.c.person_id, unique=True)

# --- Stufe 1b ---------------------------------------------------------------
# Prüfung der Registerangaben aus dem Impressum (sellspecht/handelsregister). Alle nullable → additive Migration.
companies.append_column(Column("register_checked_at", DateTime(timezone=True)))
companies.append_column(Column("register_status", String(16)))  # plausible | implausible | missing
companies.append_column(Column("register_notes", Text))
