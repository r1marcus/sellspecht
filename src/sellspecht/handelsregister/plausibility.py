# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registerangaben aus dem Impressum auf Plausibilität prüfen – ohne Abruf beim Registerportal.

Geprüft wird: Nummernformat (HRA/HRB/GnR/PR/VR/GsR), vorhandenes Registergericht, ob die Registerart
zur Rechtsform passt (GmbH → HRB, KG → HRA …) und ob die Rechtsform im Namen zum Impressum passt.
Optional gleicht eine `RegisterSource` ab (Schnittstelle für eine spätere, zulässige Quelle).
"""

import re
from dataclasses import dataclass, field

from sellspecht.handelsregister.source import RegisterSource, RegisterSourceError

# Reihenfolge = Vorrang (lange/zusammengesetzte Formen zuerst)
_FORMS = [
    ("GmbH & Co. KG", r"GmbH\s*&\s*Co\.?\s*KG\b"),
    ("UG (haftungsbeschränkt)", r"\bUG\b"),
    ("KGaA", r"\bKGaA\b"),
    ("GmbH", r"\bg?GmbH\b"),
    ("AG", r"\bAG\b"),
    ("SE", r"\bSE\b"),
    ("eGbR", r"\beGbR\b"),
    ("GbR", r"\bGbR\b"),
    ("PartG", r"\bPartG\b|\bPartnerschaft(?:sgesellschaft)?\b"),
    ("OHG", r"\bOHG\b"),
    ("KG", r"\bKG\b"),
    ("e.K.", r"\be\.\s?K(?:fm|fr)?\.?(?=\s|,|$)"),
    ("eG", r"\beG\b"),
    ("e.V.", r"\be\.\s?V\.?(?=\s|,|$)"),
]
REGISTER_FOR_FORM = {
    "GmbH": "HRB", "UG (haftungsbeschränkt)": "HRB", "AG": "HRB", "SE": "HRB", "KGaA": "HRB",
    "KG": "HRA", "GmbH & Co. KG": "HRA", "OHG": "HRA", "e.K.": "HRA",
    "eG": "GnR", "PartG": "PR", "e.V.": "VR", "eGbR": "GsR",
}
NO_REGISTER = {"GbR"}
_NUMBER = re.compile(r"^(HRA|HRB|GNR|PR|VR|GSR)\s?(\d{1,6})(?:\s?([A-Z]{1,3}))?$", re.IGNORECASE)
_CANON = {"HRA": "HRA", "HRB": "HRB", "GNR": "GnR", "PR": "PR", "VR": "VR", "GSR": "GsR"}
_COURT = re.compile(r"^[A-ZÄÖÜ][A-Za-zÄÖÜäöüß.\- ()]{1,50}$")


@dataclass
class RegisterCheck:
    status: str  # plausible | implausible | missing
    notes: list[str] = field(default_factory=list)
    updates: dict = field(default_factory=dict)  # bereinigte Werte für companies


def legal_form_from_name(name: str | None) -> str | None:
    for label, pattern in _FORMS:
        if re.search(pattern, name or ""):
            return label
    return None


def normalize_register_number(raw: str | None) -> str | None:
    m = _NUMBER.match(" ".join((raw or "").split()))
    if not m:
        return None
    kind, digits, suffix = _CANON[m.group(1).upper()], m.group(2), m.group(3)
    return f"{kind} {digits}" + (f" {suffix.upper()}" if suffix else "")


def _compare(record, form: str | None, source_name: str) -> list[str]:
    if record is None:
        return [f"{source_name}: Eintrag nicht gefunden"]
    notes = []
    if record.status == "geloescht":
        notes.append(f"{source_name}: Eintrag gelöscht")
    elif record.status == "insolvenz":
        notes.append(f"{source_name}: Insolvenzvermerk")
    if record.legal_form and form and record.legal_form != form:
        notes.append(f"{source_name}: Rechtsform laut Register {record.legal_form}, laut Website {form}")
    return notes


def check_register(company: dict, source: RegisterSource | None = None) -> RegisterCheck:
    name_form = legal_form_from_name(company.get("name"))
    stored_form = company.get("legal_form")
    form = name_form or stored_form
    raw_number, court = company.get("register_number"), (company.get("register_court") or "").strip()
    notes: list[str] = []
    updates: dict = {}
    if name_form and not stored_form:
        updates["legal_form"] = name_form
    if name_form and stored_form and name_form != stored_form:
        notes.append(f"Rechtsform im Namen ({name_form}) passt nicht zum Impressum ({stored_form})")

    if not raw_number:
        if form in NO_REGISTER:
            return RegisterCheck("implausible" if notes else "plausible", notes, updates)
        if form in REGISTER_FOR_FORM:
            notes.append(f"Registernummer fehlt im Impressum (Pflichtangabe für {form})")
        else:
            notes.append("keine Registerangaben gefunden")
        return RegisterCheck("missing", notes, updates)

    number = normalize_register_number(raw_number)
    if number is None:
        notes.append(f"Format der Registernummer unplausibel: {raw_number!r}")
    else:
        if number != raw_number:
            updates["register_number"] = number
        expected = REGISTER_FOR_FORM.get(form or "")
        kind = number.split()[0]
        if form in NO_REGISTER:
            notes.append(f"{form} ist nicht eingetragen, Impressum nennt aber {kind}")
        elif expected and kind != expected:
            notes.append(f"{form} gehört ins {expected}, Impressum nennt {kind}")
    if not court:
        notes.append("Registergericht fehlt")
    elif not _COURT.match(court):
        notes.append(f"Registergericht unplausibel: {court!r}")

    if source is not None and not notes and number:
        try:
            record = source.lookup(court, number, company.get("name") or "")
        except RegisterSourceError as e:  # nie umgehen – nur vermerken, Ergebnis der lokalen Prüfung bleibt
            return RegisterCheck("plausible", [f"Registerabgleich ({source.name}) nicht möglich: {e}"], updates)
        notes += _compare(record, form, source.name)
        if record and record.legal_form and not stored_form and "legal_form" not in updates:
            updates["legal_form"] = record.legal_form
    return RegisterCheck("implausible" if notes else "plausible", notes, updates)
