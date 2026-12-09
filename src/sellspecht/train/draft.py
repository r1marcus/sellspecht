# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aus der Website des Anbieters einen Profil-Entwurf machen. Das Modell entwirft, der Loader prüft.

Ablauf: Prompt (Website-Text eingezäunt) → JSON → YAML → load_profile + Zusatzregeln.
Bei Fehlern bekommt das Modell genau einmal die Fehlermeldung zur Korrektur zurück.
"""

import json
import re
import tempfile
from datetime import date
from pathlib import Path

import yaml

from sellspecht.llm.base import ThinkError, Thinker
from sellspecht.profile.loader import ProfileError, load_profile
from sellspecht.profile.model import Profile
from sellspecht.train.site import TrainError
from sellspecht.untrusted import PREAMBLE, fence_untrusted

__all__ = ["TrainError", "check_draft", "draft_profile", "summarize", "to_yaml"]

MAX_ATTEMPTS = 2  # Entwurf + eine Korrektur
_OPERATOR = re.compile(r'["“”„]|\b(site|inurl|intitle|filetype):|\s(OR|AND|NOT)\s|(^|\s)[-+]\w|[()|]')

TASK = """Du entwirfst ein ICP-Profil (wer ist ein guter Kunde?) für den Anbieter, dessen Website unten steht.
Ziel: Sellspecht bewertet damit fremde Firmen. Erfinde keine Fakten über den Anbieter; leite nur ab.

Regeln für das Profil:
- offer: 1–3 Sätze, was der Anbieter verkauft und welches Problem es löst.
- fit.components: 3–5 Komponenten, typischerweise branche (kind llm_choice), groesse (kind employees, Zeilen
  mit min/max Mitarbeitern), bedarf (kind llm_choice: woran man von außen den Bedarf erkennt) und region
  (kind region, Zeilen mit countries als ISO-Codes und optional postal_prefixes; "*" = übriges Ausland).
- Jede Komponente hat 3–6 Zeilen mit id (klein, ohne Leerzeichen), label und points sowie eine default_row
  für „unbekannt / kein Hinweis“, die es als Zeile gibt.
- Die höchsten Punkte je Komponente ergeben zusammen genau 100.
- Wettbewerber des Anbieters (verkaufen dasselbe) bekommen in branche 0 Punkte.
- fit.deductions: optional, Punkte negativ (z. B. insolvent -100).
- fit.hard_rules: nur, wenn eindeutig nötig (z. B. Region außerhalb des Zielmarkts).
- signals: 4–8 Anlässe (Code klein_mit_unterstrich): Stellenanzeigen, News, Wachstum, Beschäftigung mit dem
  Thema, ggf. Stellenabbau; weight 0–1 (wie stark der Anlass für ein Gespräch spricht);
  Insolvenz als kind "exclude" mit weight 0.
- discovery.queries: 3–8 einfache Suchanfragen auf Deutsch, nur Wörter – keine Anführungszeichen, kein site:,
  kein OR/AND, kein Minus. weekly_quota: 50, min_stock_days: 5.
- name: Name des Anbieters, language: "de", version: beliebig (wird ersetzt).
"""


def check_draft(profile: Profile) -> list[str]:
    """Regeln, die der Loader nicht prüft, ein brauchbarer Entwurf aber erfüllen muss."""
    errors = []
    total = profile.fit.max_total
    if total != 100:
        errors.append(f"fit: Summe der höchsten Punkte je Komponente ist {total}, muss genau 100 sein")
    for comp in profile.fit.components:
        if not comp.default_row:
            errors.append(f"fit.components.{comp.id}: default_row fehlt (Zeile für „unbekannt / kein Hinweis“)")
    if not any(s.kind == "intent" for s in profile.signals.values()):
        errors.append("signals: mindestens ein Anlass mit kind intent nötig")
    queries = profile.discovery.queries
    if not 3 <= len(queries) <= 8:
        errors.append(f"discovery.queries: 3 bis 8 Suchanfragen nötig, nicht {len(queries)}")
    for q in queries:
        if _OPERATOR.search(q):
            errors.append(f"discovery.queries: „{q}“ enthält einen Operator (Anführungszeichen, site:, OR, Minus …)"
                          " – nur einfache Wörter")
    return errors


def to_yaml(profile: Profile, source_url: str) -> str:
    data = profile.model_dump(mode="json", exclude_defaults=True)
    head = (f"# Entwurf von `sellspecht train` aus {source_url} am {date.today():%d.%m.%Y}.\n"
            "# Bitte prüfen und anpassen: Punkte, Zeilen, Signale und Suchanfragen sind Vorschläge.\n")
    return head + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=110)


def _validate(answer: dict, source_url: str) -> tuple[Profile | None, str, list[str]]:
    data = dict(answer)
    data["version"] = f"entwurf-{date.today():%Y-%m-%d}"
    data.setdefault("language", "de")
    try:
        text = to_yaml(Profile.model_validate(data), source_url)
    except Exception:  # noqa: BLE001 – ungültig: die Fehlermeldung des Loaders soll es sagen
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    with tempfile.TemporaryDirectory(prefix="sellspecht-train-") as tmp:
        path = Path(tmp) / "entwurf.yaml"
        path.write_text(text, encoding="utf-8")
        try:
            profile = load_profile(path)  # derselbe Loader wie im Betrieb, auf genau dem Text, der geschrieben wird
        except ProfileError as e:
            return None, text, [str(e).replace(f"{path}: ", "")]
    errors = check_draft(profile)
    return (None if errors else profile), text, errors


def _prompt(pages: list[tuple[str, str]]) -> str:
    parts = [PREAMBLE, "", TASK, ""]
    for url, text in pages:
        parts.append(fence_untrusted(f"Quelle: {url}\n{text}", "website"))
    return "\n".join(parts)


def draft_profile(thinker: Thinker, pages: list[tuple[str, str]], source_url: str) -> tuple[Profile, str]:
    """Gibt (Profil, YAML-Text) zurück oder wirft TrainError."""
    base = _prompt(pages)
    schema = Profile.model_json_schema()
    prompt, errors = base, []
    for _ in range(MAX_ATTEMPTS):
        try:
            answer = thinker.think(prompt, schema)
        except ThinkError as e:
            raise TrainError(f"Sprachmodell: {e}") from e
        profile, text, errors = _validate(answer, source_url)
        if profile is not None:
            return profile, text
        prompt = (base + "\n\nDein letzter Entwurf war ungültig. Fehler:\n"
                  + "\n".join(f"- {e}" for e in errors)
                  + "\nKorrigiere genau diese Punkte und gib das vollständige Profil erneut aus.\n"
                  + fence_untrusted(json.dumps(answer, ensure_ascii=False)[:8000], "letzter entwurf"))
    raise TrainError("kein gültiger Entwurf nach einer Korrektur: " + "; ".join(errors))


def summarize(profile: Profile) -> str:
    """Zusammenfassung in Klartext (kein YAML) zum Bestätigen durch den Menschen."""
    lines = [f"Anbieter: {profile.name}", f"Angebot: {' '.join(profile.offer.split())}", "",
             f"Bewertung der Passung (zusammen höchstens {profile.fit.max_total} Punkte):"]
    for comp in profile.fit.components:
        rows = sorted(comp.rows, key=lambda r: -r.points)
        best = ", ".join(f"{r.label} ({r.points})" for r in rows)
        default = comp.row(comp.default_row) if comp.default_row else None
        lines.append(f"- {comp.label} (bis {comp.max_points} Punkte): {best}"
                     + (f"; ohne Hinweis: {default.label}" if default else ""))
    for d in profile.fit.deductions:
        lines.append(f"- Abzug: {d.label} ({d.points})")
    for rule in profile.fit.hard_rules:
        lines.append(f"- Ausschluss: {rule.note}")
    lines += ["", "Anlässe für ein Gespräch (Gewicht 0–1):"]
    for code, s in profile.signals.items():
        if s.kind == "intent":
            lines.append(f"- {s.description} (Gewicht {s.weight:g})")
    excl = [s.description for s in profile.signals.values() if s.kind == "exclude"]
    if excl:
        lines.append("Schließt aus: " + "; ".join(excl))
    lines += ["", "Suchanfragen: " + " · ".join(profile.discovery.queries),
              f"Neue Firmen pro Woche höchstens: {profile.discovery.weekly_quota}"]
    return "\n".join(lines)
