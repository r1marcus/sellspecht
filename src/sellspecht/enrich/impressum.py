# SPDX-License-Identifier: AGPL-3.0-or-later
"""Impressum auslesen (deterministisch, ohne Modell).

In Deutschland, Österreich und der Schweiz muss ein Impressum Vertretungsberechtigte, Register und Sitz
nennen. Damit bekommen wir Entscheider und Standort ohne kostenpflichtige Datenquelle.
"""

import re
from dataclasses import dataclass, field

_NAME_TOKEN = r"(?:Dr\.|Prof\.|Dipl\.-[A-Za-zäöü]+\.?|[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)"
_NAME = rf"{_NAME_TOKEN}(?:\s+{_NAME_TOKEN}){{1,4}}"
_ROLE = (r"(?:Geschäftsführer(?:in)?|Geschäftsführung|Gesch\.-?führer|Vorstand|Vorstände|Inhaber(?:in)?|"
         r"Vertretungsberechtigte?r?\s+(?:Person(?:en)?|Geschäftsführer(?:in)?)|Managing Directors?|CEO)")
_ROLE_LINE = re.compile(rf"{_ROLE}\s*:?\s*(?P<names>[^\n]+)", re.IGNORECASE)
_REPRESENTED = re.compile(
    rf"vertreten\s+durch\s+(?:den|die|der)?\s*(?:Geschäftsführer(?:in)?|Vorstand|Inhaber(?:in)?)\s*:?\s*(?P<names>[^\n]+)",
    re.IGNORECASE)
_SPLIT = re.compile(r"\s*(?:,|;|/|\bund\b|\bsowie\b|&)\s*")
_STOPWORDS = {"Siehe", "Oben", "Amtsgericht", "Registergericht", "Telefon", "Handelsregister", "Sitz", "Gmbh",
              "Ust", "Verwaltungs", "Telefax", "Mail"}

_REGISTER = re.compile(r"\b(HRB|HRA|GnR|PR|VR)\s*[:.]?\s*(\d{2,7}\s?[A-Z]?)\b")
_COURT = re.compile(r"(?:Amtsgericht|Registergericht\s*:?\s*(?:Amtsgericht)?)\s+([A-ZÄÖÜ][\wäöüß\-]+(?:\s(?:am|an der|im|i\.\s?Br\.)\s?[\wäöüß\-.]+)?)")
_PLZ_DE = re.compile(r"(?<![\d-])(?<!HRA )(?<!HRB )(?<!HRA)(?<!HRB)(?<!Nr\. )(\d{5})\s+([A-ZÄÖÜ][\wäöüß\-.]+(?:[ \-][A-ZÄÖÜ][\wäöüß\-.]+)*)")
_PLZ_CH = re.compile(r"\bCH-?(\d{4})\s+([A-ZÄÖÜ][\wäöüß\-.]+)")
_PLZ_AT = re.compile(r"\b(?:A|AT)-(\d{4})\s+([A-ZÄÖÜ][\wäöüß\-.]+)")
_LEGAL_FORMS = [
    ("GmbH & Co. KG", r"GmbH\s*&\s*Co\.?\s*KG"),
    ("UG (haftungsbeschränkt)", r"UG\s*\(haftungsbeschränkt\)"),
    ("GmbH", r"\bGmbH\b"), ("AG", r"\bAG\b"), ("SE", r"\bSE\b"), ("KG", r"\bKG\b"),
    ("e.K.", r"\be\.\s?K\.?(?=\s|$)"), ("OHG", r"\bOHG\b"), ("GbR", r"\bGbR\b"),
]


@dataclass
class ImpressumData:
    managing_directors: list[str] = field(default_factory=list)
    legal_form: str | None = None
    register_court: str | None = None
    register_number: str | None = None
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str | None = None
    company_name: str | None = None
    salutations: dict[str, str] = field(default_factory=dict)


_SALUTATION = re.compile(r"^(Herrn?|Frau)\s+")


def _names_from(fragment: str) -> list[tuple[str, str | None]]:
    fragment = re.split(r"\(|\s{2,}|\bAmtsgericht\b|\bRegister", fragment)[0]
    names = []
    for part in _SPLIT.split(fragment):
        part = part.strip().rstrip(".")
        salutation = None
        sm = _SALUTATION.match(part)
        if sm:
            salutation = "Herr" if sm.group(1).startswith("Herr") else "Frau"
            part = part[sm.end():]
        m = re.match(rf"\s*({_NAME})\s*$", part)
        if not m:
            continue
        name = m.group(1)
        if any(tok.strip(".") in _STOPWORDS for tok in name.split()):
            continue
        names.append((name, salutation))
    return names


def _directors(text: str) -> tuple[list[str], dict[str, str]]:
    found: list[str] = []
    salutations: dict[str, str] = {}
    for regex in (_REPRESENTED, _ROLE_LINE):
        for m in regex.finditer(text):
            for name, salutation in _names_from(m.group("names")):
                if name not in found:
                    found.append(name)
                    if salutation:
                        salutations[name] = salutation
        if found:
            break
    return found, salutations


def _company_name(text: str) -> str | None:
    for line in text.splitlines()[:40]:
        line = line.strip()
        if 3 < len(line) < 90 and re.search(r"\b(GmbH|AG|KG|SE|e\.\s?K\.|UG|OHG|GbR)\b", line) \
                and not re.search(r"(Amtsgericht|Register|vertreten|Gesellschafterin|Sitz|HR[AB]|§)", line):
            return line.rstrip(",")
    return None


def parse_impressum(text: str) -> ImpressumData:
    directors, salutations = _directors(text or "")
    data = ImpressumData(managing_directors=directors, salutations=salutations)
    if not text:
        return data
    data.company_name = _company_name(text)
    for label, pattern in _LEGAL_FORMS:
        if re.search(pattern, text):
            data.legal_form = label
            break
    reg = _REGISTER.search(text)
    if reg:
        data.register_number = f"{reg.group(1)} {reg.group(2).strip()}"
        court = None
        for m in _COURT.finditer(text):
            if m.start() < reg.start() + 80:
                court = m.group(1)
        if court is None:
            m = re.search(r"Registergericht\s*:?\s*([A-ZÄÖÜ][\wäöüß\-]+)", text)
            court = m.group(1) if m else None
        data.register_court = court
    for regex, country in ((_PLZ_CH, "CH"), (_PLZ_AT, "AT"), (_PLZ_DE, "DE")):
        m = regex.search(text)
        if m:
            data.postal_code, data.city, data.country = m.group(1), m.group(2).rstrip(".,"), country
            line_start = text.rfind("\n", 0, m.start()) + 1
            before = text[line_start:m.start()].strip(" ,")
            if before:
                data.street = before
            else:
                prev_end = line_start - 1
                prev_start = text.rfind("\n", 0, prev_end) + 1
                prev = text[prev_start:prev_end].strip()
                if re.search(r"\d", prev) and len(prev) < 80:
                    data.street = prev
            break
    return data
