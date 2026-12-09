# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testhilfen für Stufe 3/4: Firma, Person, Nachricht anlegen; Profil mit Outreach."""

from datetime import UTC, datetime

from sellspecht.outreach import repo
from sellspecht.profile.outreach import OutreachSpec

# Mittwoch 10:00 Berlin = 09:00 UTC – im Versandfenster
IN_WINDOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)


def spec(**kw) -> OutreachSpec:
    base = dict(channels=["email", "linkedin"], sender={"name": "Erika Muster", "company": "Musterwerk",
                                                        "signature": "Erika Muster\nMusterwerk"},
                value_proposition="Serviceplanung", cta="Kurzes Gespräch?", forbidden_words=["revolutionär"],
                allowed_links=["musterwerk.de"])
    base.update(kw)
    return OutreachSpec.model_validate(base)


def make_person(store, *, name="Max Huber", salutation="Herr", score=80, email="max@huber-maschinen.de",
                email_status="verified", linkedin="https://www.linkedin.com/in/max-huber", company="Huber Maschinen",
                domain="huber-maschinen.de", **fields) -> tuple[str, str]:
    cid, _ = store.upsert_company(company + " GmbH", domain, source="t")
    first, last = name.split(" ", 1)
    kw = dict(first_name=first, last_name=last, salutation=salutation, person_score=score, email_status=email_status)
    if email:
        kw["email"] = email
    if linkedin:
        kw["linkedin_url"] = linkedin
    kw.update(fields)
    pid = store.add_person(cid, name, source="t", **kw)
    return cid, pid


def make_message(store, pid, *, channel="email", step="first", status="pending_review", body=None,
                 subject="Ihr Service", qc_status="passed", **fields) -> str:
    body = body if body is not None else ("Sehr geehrter Herr Huber,\n\nbei Huber Maschinen suchen Sie gerade "
                                         "Servicetechniker. Kurzes Gespräch?\n\nMit freundlichen Grüßen\nErika Muster")
    mid = store.create_message(pid, channel, step, body)
    repo.update_message(store, mid, status=status, subject=subject, qc_status=qc_status, **fields)
    return mid
