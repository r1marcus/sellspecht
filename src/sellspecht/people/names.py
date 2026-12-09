# SPDX-License-Identifier: AGPL-3.0-or-later
"""Namen zerlegen und für Abgleich und E-Mail-Lokalteile normalisieren (Umlaute: ä→ae, ö→oe, ü→ue, ß→ss)."""

import re
import unicodedata

_TRANSLIT = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "đ": "d", "ł": "l"}
_PARTICLES = {"von", "van", "de", "der", "den", "zu", "zur", "vom", "ten", "ter", "la", "le", "da", "di"}


def fold(text: str) -> str:
    """Kleinschreibung, Umlaute ausgeschrieben, übrige Akzente entfernt."""
    out = "".join(_TRANSLIT.get(ch, ch) for ch in text.lower())
    out = unicodedata.normalize("NFKD", out)
    return "".join(ch for ch in out if not unicodedata.combining(ch))


def _is_title(token: str) -> bool:
    return token.endswith(".") or token.lower().startswith(("dipl", "prof", "dr-", "dr."))


def split_name(full: str) -> tuple[str | None, str | None]:
    """(Vorname, Nachname) ohne Titel und Adelspartikel; (None, None), wenn kein Vor- und Nachname erkennbar."""
    tokens = [t for t in re.split(r"\s+", (full or "").strip()) if t and not _is_title(t)]
    tokens = [t for t in tokens if t.lower() not in _PARTICLES]
    if len(tokens) < 2:
        return None, None
    return tokens[0], tokens[-1]


def name_key(full: str) -> str | None:
    first, last = split_name(full)
    if not first or not last:
        return None
    return f"{fold(first)} {fold(last)}"


def _clean(token: str) -> str:
    return re.sub(r"[^a-z0-9\-]", "", fold(token))


# Reihenfolge = Priorität bei Gleichstand
PATTERNS = ("vorname.nachname", "v.nachname", "vornamenachname", "vnachname", "nachname", "vorname_nachname",
            "vorname-nachname", "nachname.vorname", "vorname")


def local_candidates(first: str, last: str) -> dict[str, str]:
    f, l = _clean(first), _clean(last)
    if not f or not l:
        return {}
    return {
        "vorname.nachname": f"{f}.{l}", "v.nachname": f"{f[0]}.{l}", "vornamenachname": f"{f}{l}",
        "vnachname": f"{f[0]}{l}", "nachname": l, "vorname_nachname": f"{f}_{l}",
        "vorname-nachname": f"{f}-{l}", "nachname.vorname": f"{l}.{f}", "vorname": f,
    }
