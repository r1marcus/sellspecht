# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deterministische Textbausteine: Anrede, Firmen-Kurzname, Zusammensetzen der Nachricht."""

import re

from sellspecht.profile.outreach import OutreachSpec

_LEGAL = re.compile(
    r"[\s,]+(gmbh\s*&\s*co\.?\s*kgaa|gmbh\s*&\s*co\.?\s*kg|ug\s*\(haftungsbeschränkt\)\s*&\s*co\.?\s*kg|"
    r"ug\s*\(haftungsbeschränkt\)|gmbh|mbh|ag\s*&\s*co\.?\s*kg|ag|kgaa|kg|ohg|gbr|se|e\.\s?k\.|e\.\s?v\.|ug|"
    r"inc\.?|ltd\.?)\s*$", re.IGNORECASE)


def last_name(person: dict) -> str:
    if person.get("last_name"):
        return person["last_name"].strip()
    parts = (person.get("full_name") or "").split()
    return parts[-1] if parts else ""


def first_name(person: dict) -> str:
    if person.get("first_name"):
        return person["first_name"].strip()
    parts = (person.get("full_name") or "").split()
    return parts[0] if len(parts) > 1 else ""


def salutation(person: dict, spec: OutreachSpec) -> str:
    sal = (person.get("salutation") or "").strip().lower()
    template = {"herr": spec.tone.salutation_herr, "frau": spec.tone.salutation_frau}.get(
        sal, spec.tone.salutation_unknown)
    return re.sub(r"\s+", " ", template.format(last_name=last_name(person), first_name=first_name(person),
                                               full_name=person.get("full_name", ""))).strip()


def company_short(name: str) -> str:
    out = (name or "").strip()
    while True:
        new = _LEGAL.sub("", out).strip(" ,")
        if new == out:
            return out
        out = new


def assemble(person: dict, spec: OutreachSpec, channel: str, core: str) -> str:
    sign = spec.sender.signature.strip() if channel == "email" else spec.sender.name.strip()
    closing = spec.tone.closing.strip()
    tail = "\n".join(x for x in (closing, sign) if x)
    return f"{salutation(person, spec)},\n\n{core.strip()}" + (f"\n\n{tail}" if tail else "")
