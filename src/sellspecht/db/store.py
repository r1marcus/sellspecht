# SPDX-License-Identifier: AGPL-3.0-or-later
"""Alle Datenbankzugriffe. Jede Abfrage ist auf einen Workspace begrenzt."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, create_engine, event, insert, or_, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

from sellspecht.db import schema as t
from sellspecht.normalize import normalize_domain, normalize_email, normalize_linkedin


class UnknownSignal(ValueError):
    """Signal-Code ist nicht registriert."""


class DuplicateMessage(ValueError):
    """Für diese Person, diesen Kanal und diesen Schritt gibt es schon eine lebende Nachricht."""


MAX_ATTEMPTS = 5  # danach keine automatischen Wiederholungen mehr (Firma bleibt mit last_failure sichtbar)


def now() -> datetime:
    return datetime.now(UTC)


def _id() -> str:
    return str(uuid.uuid4())


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        kw = {"connect_args": {"check_same_thread": False}}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kw["poolclass"] = StaticPool
        engine = create_engine(url, **kw)

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

        return engine
    return create_engine(url)


_COMPANY_FIELDS = {c.name for c in t.companies.c} - {"company_id", "workspace_id", "created_at"}
_PERSON_FIELDS = {c.name for c in t.people.c} - {"person_id", "workspace_id", "created_at"}
_STEPS = {
    "enrich": t.companies.c.status == "new",
    "signals": and_(t.companies.c.status == "enriched", t.companies.c.signals_checked_at.is_(None)),
    "score": and_(t.companies.c.status == "enriched", t.companies.c.signals_checked_at.isnot(None)),
}


def _aware(value):
    """SQLite gibt Zeitstempel ohne Zeitzone zurück; wir speichern immer UTC."""
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _row(r) -> dict:
    return {k: _aware(v) for k, v in r._mapping.items()}


class Store:
    def __init__(self, engine: Engine, workspace_id: str):
        self.engine = engine
        self.ws = workspace_id

    # --- Schema -------------------------------------------------------------
    def init_schema(self) -> None:
        t.metadata.create_all(self.engine)
        self._add_missing_columns()
        with self.engine.begin() as c:
            where = (t.settings.c.workspace_id == "_global", t.settings.c.key == "schema_version")
            existing = c.execute(select(t.settings.c.value).where(*where)).scalar()
            if existing is None:
                c.execute(insert(t.settings).values(workspace_id="_global", key="schema_version",
                                                    value=t.SCHEMA_VERSION))
            elif existing != t.SCHEMA_VERSION:
                c.execute(update(t.settings).where(*where).values(value=t.SCHEMA_VERSION))

    def _add_missing_columns(self) -> None:
        """Additive Migration: neue Spalten an bestehende Tabellen anhängen (nie löschen/ändern).
        Neue Spalten müssen nullable sein oder einen server_default haben."""
        from sqlalchemy import inspect
        from sqlalchemy.schema import CreateColumn

        insp = inspect(self.engine)
        with self.engine.begin() as c:
            for table in t.metadata.sorted_tables:
                if not insp.has_table(table.name):
                    continue
                have = {col["name"] for col in insp.get_columns(table.name)}
                for col in table.columns:
                    if col.name in have:
                        continue
                    if not col.nullable and col.server_default is None:
                        raise RuntimeError(f"Migration unmöglich: {table.name}.{col.name} ist NOT NULL ohne Default")
                    ddl = CreateColumn(col).compile(dialect=self.engine.dialect)
                    c.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {ddl}"))

    def schema_version(self) -> str | None:
        return self.get_setting_global("schema_version")

    def get_setting_global(self, key: str) -> str | None:
        with self.engine.connect() as c:
            return c.execute(select(t.settings.c.value).where(
                t.settings.c.workspace_id == "_global", t.settings.c.key == key)).scalar()

    def register_signal_codes(self, codes: dict[str, str]) -> None:
        with self.engine.begin() as c:
            known = set(c.execute(select(t.signal_codes.c.code)).scalars())
            for code, desc in codes.items():
                if code in known:
                    c.execute(update(t.signal_codes).where(t.signal_codes.c.code == code).values(description=desc))
                else:
                    c.execute(insert(t.signal_codes).values(code=code, description=desc))

    # --- Firmen -------------------------------------------------------------
    def upsert_company(self, name: str, website: str | None, source: str, **fields) -> tuple[str, bool]:
        domain = normalize_domain(website)
        linkedin = normalize_linkedin(fields.pop("linkedin_url", None))
        self._check_fields(fields, _COMPANY_FIELDS)
        with self.engine.begin() as c:
            conds = []
            if domain:
                conds.append(t.companies.c.domain == domain)
            if linkedin:
                conds.append(t.companies.c.linkedin_url == linkedin)
            if conds:
                found = c.execute(select(t.companies.c.company_id).where(
                    t.companies.c.workspace_id == self.ws, or_(*conds))).scalar()
                if found:
                    return found, False
            cid = _id()
            c.execute(insert(t.companies).values(
                company_id=cid, workspace_id=self.ws, name=name.strip(),
                website=f"https://{domain}" if domain else None, domain=domain,
                linkedin_url=linkedin, source=source, **fields))
            return cid, True

    def get_company(self, company_id: str) -> dict:
        with self.engine.connect() as c:
            r = c.execute(select(t.companies).where(t.companies.c.workspace_id == self.ws,
                                                    t.companies.c.company_id == company_id)).one()
            return _row(r)

    def list_companies(self, status: str | None = None) -> list[dict]:
        q = select(t.companies).where(t.companies.c.workspace_id == self.ws)
        if status:
            q = q.where(t.companies.c.status == status)
        with self.engine.connect() as c:
            return [_row(r) for r in c.execute(q.order_by(t.companies.c.created_at))]

    def companies_needing(self, step: str, limit: int) -> list[dict]:
        cond = _STEPS[step]
        q = (select(t.companies)
             .where(t.companies.c.workspace_id == self.ws, cond, t.companies.c.failure_count < MAX_ATTEMPTS,
                    or_(t.companies.c.retry_after.is_(None), t.companies.c.retry_after <= now()))
             .order_by(t.companies.c.created_at).limit(limit))
        with self.engine.connect() as c:
            return [_row(r) for r in c.execute(q)]

    def count_needing(self, step: str) -> int:
        return len(self.companies_needing(step, 100_000))

    def mark_failure(self, company_id: str, step: str, reason: str, retry_hours: int = 24) -> None:
        count = self.get_company(company_id)["failure_count"] or 0
        self.update_company(company_id, last_failure=reason[:1000], last_failure_step=step, failure_count=count + 1,
                            last_checked_at=now(), retry_after=now() + timedelta(hours=retry_hours))

    def clear_failure(self, company_id: str) -> dict:
        """Felder für einen erfolgreichen Schritt (in update_company einsetzen)."""
        return {"last_failure": None, "last_failure_step": None, "retry_after": None, "failure_count": 0}

    # --- Einstellungen ------------------------------------------------------
    def get_setting(self, key: str) -> str | None:
        with self.engine.connect() as c:
            return c.execute(select(t.settings.c.value).where(t.settings.c.workspace_id == self.ws,
                                                              t.settings.c.key == key)).scalar()

    def set_setting(self, key: str, value: str) -> None:
        with self.engine.begin() as c:
            res = c.execute(update(t.settings).where(t.settings.c.workspace_id == self.ws,
                                                     t.settings.c.key == key).values(value=value))
            if res.rowcount == 0:
                c.execute(insert(t.settings).values(workspace_id=self.ws, key=key, value=value))

    def count_created_since(self, source: str, since: datetime) -> int:
        with self.engine.connect() as c:
            return len(c.execute(select(t.companies.c.company_id).where(
                t.companies.c.workspace_id == self.ws, t.companies.c.source == source,
                t.companies.c.created_at >= since)).all())

    def update_company(self, company_id: str, **fields) -> None:
        self._check_fields(fields, _COMPANY_FIELDS)
        fields["updated_at"] = now()
        with self.engine.begin() as c:
            c.execute(update(t.companies).where(t.companies.c.workspace_id == self.ws,
                                                t.companies.c.company_id == company_id).values(**fields))

    @staticmethod
    def _check_fields(fields: dict, allowed: set[str]) -> None:
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"Unbekannte Spalten: {sorted(bad)}")

    # --- Personen -----------------------------------------------------------
    def add_person(self, company_id: str, full_name: str, source: str, **fields) -> str:
        if "email" in fields:
            fields["email"] = normalize_email(fields["email"])
        if "linkedin_url" in fields:
            fields["linkedin_url"] = normalize_linkedin(fields["linkedin_url"])
        self._check_fields(fields, _PERSON_FIELDS)
        with self.engine.begin() as c:
            found = c.execute(select(t.people.c.person_id).where(
                t.people.c.workspace_id == self.ws, t.people.c.company_id == company_id,
                t.people.c.full_name == full_name.strip())).scalar()
            if found:
                return found
            pid = _id()
            c.execute(insert(t.people).values(person_id=pid, workspace_id=self.ws, company_id=company_id,
                                              full_name=full_name.strip(), source=source, **fields))
            return pid

    def people_for(self, company_id: str) -> list[dict]:
        with self.engine.connect() as c:
            return [_row(r) for r in c.execute(select(t.people).where(
                t.people.c.workspace_id == self.ws, t.people.c.company_id == company_id))]

    # --- Beobachtungen ------------------------------------------------------
    def add_observation(self, company_id: str, signal_code: str, value: str, confidence: float,
                        evidence_url: str | None, source_module: str, run_id: str | None,
                        observed_at: datetime | None = None) -> str:
        oid = _id()
        try:
            with self.engine.begin() as c:
                c.execute(insert(t.observations).values(
                    observation_id=oid, workspace_id=self.ws, company_id=company_id, signal_code=signal_code,
                    value=value[:2000], confidence=confidence, evidence_url=evidence_url,
                    observed_at=observed_at or now(), source_module=source_module, run_id=run_id))
        except IntegrityError as e:
            raise UnknownSignal(signal_code) from e
        return oid

    def observations_for(self, company_id: str) -> list[dict]:
        with self.engine.connect() as c:
            return [_row(r) for r in c.execute(select(t.observations).where(
                t.observations.c.workspace_id == self.ws, t.observations.c.company_id == company_id
            ).order_by(t.observations.c.observed_at.desc()))]

    # --- Bewertungen --------------------------------------------------------
    def save_score(self, company_id: str, fit: int, intent: int, priority: float, breakdown: dict,
                   profile_version: str) -> str:
        sid = _id()
        with self.engine.begin() as c:
            c.execute(insert(t.scores).values(score_id=sid, workspace_id=self.ws, company_id=company_id, fit=fit,
                                              intent=intent, priority=priority, breakdown=breakdown,
                                              profile_version=profile_version, computed_at=now()))
        return sid

    def latest_score(self, company_id: str) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(t.scores).where(t.scores.c.workspace_id == self.ws,
                                                 t.scores.c.company_id == company_id)
                          .order_by(t.scores.c.computed_at.desc()).limit(1)).first()
            return _row(r) if r else None

    # --- Sperrliste (gilt für jeden Kanal; jeder Versand MUSS is_suppressed prüfen) ---
    @staticmethod
    def _norm_suppression(kind: str, value: str) -> str | None:
        if kind == "domain":
            return normalize_domain(value.split("@")[-1] if "@" in value and "/" not in value else value)
        if kind == "email":
            return normalize_email(value)
        if kind == "linkedin":
            return normalize_linkedin(value)
        raise ValueError(f"unbekannte Sperr-Art: {kind}")

    def add_suppression(self, kind: str, value: str, reason: str | None = None) -> None:
        norm = self._norm_suppression(kind, value)
        if not norm:
            raise ValueError(f"ungültiger Wert für {kind}: {value!r}")
        try:
            with self.engine.begin() as c:
                c.execute(insert(t.suppressions).values(suppression_id=_id(), workspace_id=self.ws, kind=kind,
                                                        value=norm, reason=reason))
        except IntegrityError:
            pass  # schon gesperrt

    def list_suppressions(self) -> list[dict]:
        with self.engine.connect() as c:
            return [_row(r) for r in c.execute(select(t.suppressions).where(t.suppressions.c.workspace_id == self.ws))]

    def is_suppressed(self, email: str | None = None, domain: str | None = None,
                      linkedin: str | None = None) -> bool:
        wanted: list[tuple[str, str]] = []
        if email and (e := normalize_email(email)):
            wanted += [("email", e), ("domain", e.split("@", 1)[1])]
        if domain and (d := normalize_domain(domain)):
            wanted.append(("domain", d))
        if linkedin and (li := normalize_linkedin(linkedin)):
            wanted.append(("linkedin", li))
        if not wanted:
            return False
        cond = or_(*[and_(t.suppressions.c.kind == k, t.suppressions.c.value == v) for k, v in wanted])
        with self.engine.connect() as c:
            return c.execute(select(t.suppressions.c.suppression_id).where(
                t.suppressions.c.workspace_id == self.ws, cond).limit(1)).first() is not None

    # --- Nachrichten (Garantien für spätere Stufen) --------------------------
    def create_message(self, person_id: str, channel: str, step: str, body: str) -> str:
        mid = _id()
        try:
            with self.engine.begin() as c:
                c.execute(insert(t.messages).values(message_id=mid, workspace_id=self.ws, person_id=person_id,
                                                    channel=channel, step=step, body=body))
        except IntegrityError as e:
            raise DuplicateMessage(f"{person_id}/{channel}/{step}") from e
        return mid

    def set_message_status(self, message_id: str, status: str, approved_by: str | None = None) -> None:
        if status not in t.MESSAGE_STATUSES:
            raise ValueError(status)
        values = {"status": status, "updated_at": now()}
        if approved_by:
            values["approved_by"] = approved_by
        with self.engine.begin() as c:
            c.execute(update(t.messages).where(t.messages.c.workspace_id == self.ws,
                                               t.messages.c.message_id == message_id).values(**values))

    def get_message(self, message_id: str) -> dict:
        with self.engine.connect() as c:
            return _row(c.execute(select(t.messages).where(t.messages.c.workspace_id == self.ws,
                                                           t.messages.c.message_id == message_id)).one())

    def claim_message(self, message_id: str) -> bool:
        """approved → sending, atomar. Nur wer genau eine Zeile umstellt, darf senden."""
        with self.engine.begin() as c:
            res = c.execute(update(t.messages).where(
                t.messages.c.workspace_id == self.ws, t.messages.c.message_id == message_id,
                t.messages.c.status == "approved").values(status="sending", updated_at=now()))
            return res.rowcount == 1
