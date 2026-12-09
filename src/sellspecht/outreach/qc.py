# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsprüfung (Rang 20). Deterministisch; das Sprachmodell darf optional nur bewerten.

Ergebnis: qc_status passed/failed + qc_notes, Status pending_review. Nur wo die Politik es
erlaubt (LinkedIn-Follow-ups), gibt eine bestandene QC mit approved_by='qc' frei.
"""

import json
import re

from sellspecht.db.store import Store
from sellspecht.llm.base import ThinkError
from sellspecht.outreach import repo
from sellspecht.outreach.approval import approve, qc_allowed
from sellspecht.outreach.compose import company_short, salutation
from sellspecht.profile.outreach import OutreachSpec
from sellspecht.runs import PhaseResult
from sellspecht.untrusted import PREAMBLE, fence_untrusted

_PLACEHOLDER = re.compile(r"\{[^}\n]*\}|\[[^\]\n]*\]|\bTODO\b|\bTBD\b|\bXXX\b|<[A-ZÄÖÜ_][A-ZÄÖÜ_ ]+>|\.\.\.\]|…\]")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\"']+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:de|com|net|org|io|ai|eu|"
                  r"at|ch|info|biz)\b(?:/[^\s<>()\"']*)?", re.IGNORECASE)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF]")
_DU = re.compile(r"\b(du|dich|dir|dein|deine|deinen|deinem|deiner|euch|euer|eure|Dich|Dein|Deine|Deinen)\b")
_EN_WORDS = {"the", "and", "you", "your", "we", "our", "with", "please", "best", "regards", "hi", "hello",
             "thanks", "thank", "looking", "forward", "would", "could", "meeting", "call", "let", "know",
             "if", "are", "is", "this", "that", "to", "of", "for", "in", "on", "be", "have", "can"}
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+")

CRITIQUE_SCHEMA = {"type": "object", "properties": {
    "score": {"type": "integer", "minimum": 0, "maximum": 100},
    "issues": {"type": "array", "items": {"type": "string"}}}, "required": ["score", "issues"]}
CRITIQUE_MIN_SCORE = 60


def _domain_allowed(found: str, allowed: list[str]) -> bool:
    host = re.sub(r"^(https?://)?(www\.)?", "", found.lower()).split("/")[0].rstrip(".,;:")
    return any(host == a.lower() or host.endswith("." + a.lower()) for a in allowed)


def check_message(message: dict, person: dict, company: dict, spec: OutreachSpec, language: str = "de") -> list[str]:
    channel, step = message["channel"], message["step"]
    body = message.get("body") or ""
    issues: list[str] = []
    if step == "connect":  # Vernetzungsanfrage ohne Notiz – kein Text zu prüfen
        if body.strip():
            issues.append("Vernetzungsanfrage muss ohne Notiz sein (Text vorhanden)")
        return issues
    if not body.strip():
        return ["leerer Text"]
    limit = spec.max_length_for(channel, step)
    if len(body) > limit:
        issues.append(f"zu lang: {len(body)} > {limit} Zeichen")
    if channel == "email" and not (message.get("subject") or "").strip():
        issues.append("Betreff fehlt")
    expected = salutation(person, spec)
    if not re.match(re.escape(expected) + r"(?![\wÄÖÜäöüß])", body.lstrip()):
        issues.append(f"Anrede falsch: erwartet „{expected}“")
    text = f"{message.get('subject') or ''}\n{body}"
    if m := _PLACEHOLDER.search(text):
        issues.append(f"Platzhalter: {m.group(0)!r}")
    low = text.lower()
    for word in spec.forbidden_words:
        if re.search(rf"(?<!\w){re.escape(word.lower())}(?!\w)", low):
            issues.append(f"verbotenes Wort: {word}")
    no_mail = re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", "", text)  # E-Mail-Adressen sind keine Links
    links = [u for u in _URL.findall(no_mail) if not _domain_allowed(u, spec.allowed_links)]
    if links:
        issues.append(f"Link nicht erlaubt: {', '.join(sorted(set(links))[:3])}")
    if _EMOJI.search(text):
        issues.append("Emoji")
    if spec.tone.form == "sie" and (m := _DU.search(body)):
        issues.append(f"Du-Form statt Sie: {m.group(0)!r}")
    if language == "de":
        words = [w.lower() for w in _WORD.findall(body)]
        en = [w for w in words if w in _EN_WORDS and w not in ("in", "is")]
        if len(set(en)) >= 3 and len(en) >= max(3, len(words) * 0.05):
            issues.append(f"Englisch-Mix: {', '.join(sorted(set(en))[:5])}")
    short = company_short(company.get("name") or "")
    if short:
        found_exact = short in body
        variants = {m.group(0) for m in re.finditer(re.escape(short), body, re.IGNORECASE)} - {short}
        if variants:
            issues.append(f"Firmenname falsch geschrieben: {sorted(variants)[0]!r} statt {short!r}")
        elif step == "first" and not found_exact:
            issues.append(f"Firmenname {short!r} fehlt")
    return issues


def critique(thinker, message: dict, spec: OutreachSpec) -> list[str]:
    """LLM bewertet nur. Rückgabe sind Befunde; jedes Feld außer score/issues wird ignoriert."""
    prompt = (f"{PREAMBLE}\n\nDu prüfst einen Akquise-Entwurf ({message['channel']}, Schritt {message['step']}) "
              f"auf Ton ({spec.tone.style}), Sie-Form, Verständlichkeit und unbelegte Behauptungen. "
              "Du gibst nichts frei; du bewertest nur mit einer Zahl 0–100 und listest konkrete Mängel.\n\n"
              + fence_untrusted(f"Betreff: {message.get('subject') or ''}\n\n{message.get('body') or ''}", "entwurf"))
    answer = thinker.think(prompt, CRITIQUE_SCHEMA)
    try:
        score = int(answer.get("score"))
    except (TypeError, ValueError):
        raise ThinkError(f"Kritik ohne Zahl: {answer!r}") from None
    issues = [str(x)[:200] for x in (answer.get("issues") or []) if str(x).strip()][:5]
    if score < CRITIQUE_MIN_SCORE:
        return [f"LLM-Kritik {score}/100: " + ("; ".join(issues) or "ohne Begründung")]
    return []


def qc_message(store: Store, spec: OutreachSpec, message: dict, thinker=None, language: str = "de") -> PhaseResult:
    mid = message["message_id"]
    person = repo.get_person(store, message["person_id"])
    company = store.get_company(person["company_id"])
    who = f"{person['full_name']} ({message['channel']}/{message['step']})"
    if stop := repo.person_stopped(store, person):
        repo.transition(store, mid, "draft", "cancelled", error=stop)
        return PhaseResult("work", "qc", "skipped", f"{who}: {stop} – Entwurf gestrichen")
    issues = check_message(message, person, company, spec, language)
    if spec.qc_llm_critique and thinker is not None and message["step"] != "connect":
        try:
            issues += critique(thinker, message, spec)
        except ThinkError as e:  # ohne Kritik keine Bestätigung – ein Mensch sieht es sich an
            issues.append(f"LLM-Kritik fehlgeschlagen: {str(e)[:100]}")
    notes = issues
    status = "passed" if not issues else "failed"
    if not repo.transition(store, mid, "draft", "pending_review", qc_status=status,
                           qc_notes=json.dumps(notes, ensure_ascii=False)):
        return PhaseResult("work", "qc", "skipped", f"{who}: nicht mehr Entwurf")
    if status == "passed" and qc_allowed(spec, message["channel"], message["step"]):
        approve(store, mid, "qc", policy=spec)
        return PhaseResult("work", "qc", "ok", f"{who}: bestanden, durch QC freigegeben", {"approved": 1})
    return PhaseResult("work", "qc", "ok", f"{who}: {'bestanden' if status == 'passed' else 'Mängel'} → Prüfung",
                       {"passed": int(status == "passed"), "failed": int(status == "failed")})
