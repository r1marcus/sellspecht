# SPDX-License-Identifier: AGPL-3.0-or-later
"""Entwürfe schreiben (Rang 25). Das Modell liefert nur den Mittelteil als JSON; Anrede, Gruß und
Signatur setzt Python. Aufhänger sind ausschließlich belegte Beobachtungen (mit Quelle)."""

import uuid
from datetime import datetime

from sellspecht.db.store import DuplicateMessage, Store, now as utcnow
from sellspecht.llm.base import ThinkError
from sellspecht.outreach import repo
from sellspecht.outreach.compose import assemble, company_short, last_name
from sellspecht.profile.model import Profile
from sellspecht.profile.outreach import OutreachSpec
from sellspecht.runs import PhaseResult
from sellspecht.untrusted import PREAMBLE, fence_untrusted

PREVIOUS = {"fu1": "first", "fu2": "fu1"}
STEP_TEXT = {"first": "Erstnachricht", "fu1": "erste Nachfrage (Follow-up)", "fu2": "zweite und letzte Nachfrage"}
WRITE_SCHEMA = {"type": "object", "properties": {
    "subject": {"type": "string"}, "body": {"type": "string"},
    "hook": {"type": "string", "description": "welche belegte Beobachtung als Aufhänger dient"}},
    "required": ["subject", "body"]}


def reachable(person: dict, channel: str) -> bool:
    if channel == "email":
        # found = wörtlich auf der Website (Stufe 2); pattern = geraten → nie automatisch
        return bool(person.get("email")) and person.get("email_status") in ("verified", "found")
    if channel == "linkedin":
        return bool(person.get("linkedin_url"))
    return False


def plan_next(person: dict, messages: list[dict], spec: OutreachSpec, now: datetime) -> tuple[str, str] | None:
    """Nächster Schritt für eine Person – oder None. Jede vorhandene Nachricht (auch abgelehnt,
    gestrichen, fehlgeschlagen) blockiert ihren Schritt: nichts wird doppelt angelegt."""
    if person.get("status") in repo.STOP_STATUSES:
        return None
    have = {(m["channel"], m["step"]): m for m in messages}
    for ch in spec.channels:
        first = have.get((ch, "first"))
        if not first:
            continue
        if first["status"] != "sent":
            return None
        due = person.get("next_followup_at") is not None and person["next_followup_at"] <= now
        for i, step in enumerate(("fu1", "fu2")):
            prev = have.get((ch, PREVIOUS[step]))
            if (ch, step) in have:
                continue
            if len(spec.followup_days) <= i or not prev or prev["status"] != "sent" or not due:
                return None
            return ch, step
        return None
    if any(m["step"] == "first" for m in messages):
        return None  # Erstnachricht auf einem Kanal, der nicht mehr im Profil steht
    for ch in spec.channels:
        if not reachable(person, ch):
            continue
        if ch == "email":
            return "email", "first"
        if person.get("linkedin_status") == "connected":
            return "linkedin", "first"
        if ("linkedin", "connect") in have or person.get("linkedin_status") != "none":
            return None  # Anfrage läuft – warten, nicht auf einen anderen Kanal ausweichen
        return "linkedin", "connect"
    return None


def pending_work(store: Store, spec: OutreachSpec, now: datetime, limit: int | None = None) -> list[tuple]:
    if not spec.channels:
        return []
    people = repo.outreach_candidates(store, spec.min_person_score)
    msgs = repo.messages_for_people(store, [p["person_id"] for p in people])
    out = []
    for p in people:
        step = plan_next(p, msgs[p["person_id"]], spec, now)
        if step:
            out.append((p, *step, msgs[p["person_id"]]))
            if limit and len(out) >= limit:
                break
    return out


def _mark(store: Store, person_id: str, channel: str, step: str, reason: str) -> None:
    """Gestrichener Platzhalter: verhindert, dass derselbe Fall jeden Zyklus neu auftaucht."""
    try:
        mid = store.create_message(person_id, channel, step, "")
    except DuplicateMessage:
        return
    repo.update_message(store, mid, status="cancelled", error=reason, qc_status="failed")


def hooks_for(store: Store, profile: Profile, company_id: str) -> list[dict]:
    out = []
    for o in store.observations_for(company_id):
        spec = profile.signals.get(o["signal_code"])
        if o.get("evidence_url") and spec and spec.kind == "intent":
            out.append({"signal": spec.description, "value": o["value"], "url": o["evidence_url"],
                        "date": f"{o['observed_at']:%d.%m.%Y}"})
    return out[:3]


def _fit_evidence(store: Store, company_id: str) -> list[str]:
    score = store.latest_score(company_id)
    if not score:
        return []
    fit = (score.get("breakdown") or {}).get("fit") or {}
    return [f"{k}: {v.get('label')} – {v['evidence']}" for k, v in fit.items()
            if isinstance(v, dict) and v.get("evidence")][:3]


def build_prompt(profile: Profile, person: dict, company: dict, channel: str, step: str,
                 hooks: list[dict], facts: list[str], previous: dict | None) -> str:
    spec = profile.outreach
    short = company_short(company["name"])
    budget = max(150, spec.max_length_for(channel, step) - 200)
    lines = [
        PREAMBLE, "",
        f"Schreibe eine {'E-Mail' if channel == 'email' else 'LinkedIn-Nachricht'} ({STEP_TEXT[step]}) im Namen von "
        f"{spec.sender.name or 'uns'} ({spec.sender.company or profile.name}) an {person['full_name']}"
        f"{', ' + person['role'] if person.get('role') else ''} bei {short}.",
        f"Unser Angebot: {profile.offer.strip()}",
        f"Wertversprechen: {spec.value_proposition.strip()}" if spec.value_proposition else "",
        f"Handlungsaufforderung am Ende: {spec.cta.strip()}" if spec.cta else "",
        f"Ton: Sie-Form, {spec.tone.style}. Sprache: {'Deutsch' if profile.language == 'de' else profile.language}.",
        "Regeln:",
        "- Nur den Mittelteil schreiben: KEINE Anrede, KEINE Grußformel, KEINE Signatur (setzen wir selbst).",
        f"- Die Firma heißt exakt „{short}“.",
        "- Nur belegte Fakten aus den Beobachtungen unten verwenden. Nichts erfinden: keine Zahlen, Kunden, "
        "Referenzen, Namen oder Ereignisse, die dort nicht stehen.",
        "- Keine Links, keine Emojis, keine Platzhalter wie {…} oder […].",
        f"- Höchstens {budget} Zeichen.",
    ]
    if spec.forbidden_words:
        lines.append(f"- Diese Wörter nie verwenden: {', '.join(spec.forbidden_words)}.")
    lines.append("- Betreff: kurz und sachlich (max. 70 Zeichen)." if channel == "email"
                 else "- Betreff: leerer Text.")
    if step == "first":
        lines.append("- Nutze genau eine der belegten Beobachtungen als Aufhänger und nenne sie im Feld hook.")
    else:
        lines.append("- Knüpfe kurz an die vorige Nachricht an; keine neuen Behauptungen. "
                     + ("Dies ist die letzte Nachfrage – freundlich abschließen." if step == "fu2" else ""))
    lines.append("")
    for i, h in enumerate(hooks, 1):
        lines.append(fence_untrusted(f"{h['signal']}: {h['value']} (Quelle: {h['url']}, {h['date']})",
                                     f"beobachtung {i}"))
    if facts:
        lines.append(fence_untrusted("\n".join(facts), "bewertung"))
    if company.get("description"):
        lines.append(fence_untrusted(company["description"][:1500], "firmenbeschreibung"))
    if previous:
        lines.append(fence_untrusted(previous["body"], "vorige nachricht"))
    return "\n".join(x for x in lines if x is not None)


def write_one(store: Store, thinker, profile: Profile, person: dict, channel: str, step: str,
              messages: list[dict], batch_id: str | None = None) -> PhaseResult:
    spec = profile.outreach
    pid = person["person_id"]
    company = store.get_company(person["company_id"])
    who = f"{person['full_name']} ({channel}/{step})"
    if store.is_suppressed(email=person.get("email"), domain=company.get("domain"),
                           linkedin=person.get("linkedin_url")):
        _mark(store, pid, channel, step, "gesperrt (Sperrliste)")
        return PhaseResult("work", "write", "skipped", f"{who}: gesperrt")
    if stop := repo.person_stopped(store, person):
        _mark(store, pid, channel, step, stop)
        return PhaseResult("work", "write", "skipped", f"{who}: {stop}")
    if not last_name(person):
        _mark(store, pid, channel, step, "Nachname fehlt – keine korrekte Anrede möglich")
        return PhaseResult("work", "write", "skipped", f"{who}: Nachname fehlt")

    if step == "connect":  # Vernetzungsanfrage immer ohne Notiz
        body, subject, parent = "", None, None
    else:
        hooks = hooks_for(store, profile, company["company_id"])
        if step == "first" and spec.require_hook and not hooks:
            _mark(store, pid, channel, step, "kein belegter Aufhänger (Signal mit Quelle)")
            return PhaseResult("work", "write", "skipped", f"{who}: kein belegter Aufhänger")
        previous = next((m for m in messages if m["channel"] == channel and m["step"] == PREVIOUS.get(step)), None)
        prompt = build_prompt(profile, person, company, channel, step, hooks,
                              _fit_evidence(store, company["company_id"]), previous)
        try:
            answer = thinker.think(prompt, WRITE_SCHEMA)
        except ThinkError as e:
            return PhaseResult("work", "write", "red", f"{who}: {e}")
        core, subject = str(answer.get("body") or "").strip(), str(answer.get("subject") or "").strip()
        if not core or (channel == "email" and not subject):
            return PhaseResult("work", "write", "red", f"{who}: Modell lieferte keinen Text/Betreff")
        if channel == "email" and step != "first" and previous and previous.get("subject"):
            subject = "AW: " + previous["subject"].removeprefix("AW: ")
        body = assemble(person, spec, channel, core)
        subject = subject if channel == "email" else None
        parent = previous["message_id"] if previous else None
    try:
        mid = store.create_message(pid, channel, step, body)
    except DuplicateMessage:
        return PhaseResult("work", "write", "skipped", f"{who}: schon vorhanden")
    repo.update_message(store, mid, status="draft", subject=subject, parent_message_id=parent,
                        batch_id=batch_id if channel == "email" else None)
    return PhaseResult("work", "write", "ok", f"{who}: Entwurf", {"drafts": 1})


def new_batch_id() -> str:
    return str(uuid.uuid4())


def write_due(store: Store, thinker, profile: Profile, limit: int = 10, now: datetime | None = None,
              deadline: float | None = None, record=None) -> list[PhaseResult]:
    import time

    now = now or utcnow()
    batch = new_batch_id()
    results: list[PhaseResult] = []

    def emit(r: PhaseResult) -> None:
        results.append(r)
        if record:
            record(r)

    for person, channel, step, msgs in pending_work(store, profile.outreach, now, limit):
        if deadline is not None and time.monotonic() > deadline:
            emit(PhaseResult("work", "write", "skipped", "Zeitgrenze des Zyklus erreicht"))
            break
        try:
            emit(write_one(store, thinker, profile, person, channel, step, msgs, batch_id=batch))
        except Exception as e:  # noqa: BLE001 – eine Person darf den Zyklus nie abbrechen
            emit(PhaseResult("work", "write", "red", f"{person['full_name']}: unerwarteter Fehler: {e!r}"))
    return results
