# SPDX-License-Identifier: AGPL-3.0-or-later
"""Senden (Rang 10). Reihenfolge je Nachricht – jede Stufe ist eine harte Garantie:

1. nur `approved` mit approved_by human/qc (qc nur, wo die Politik es weiterhin erlaubt)
2. Versandfenster und Tageslimit des Kanals
3. `claim_message` (atomar approved → sending) – wer verliert, sendet nicht
4. erneut: Person gestoppt (replied/bounced/unsubscribed/Ereignis)? Sperrliste?
5. `maybe_sent=True` atomar VOR dem Kanalaufruf; ist es schon gesetzt, wird nie gesendet
6. Kanal senden → sent/sent_at/external_id; Ausnahme → failed + error, maybe_sent bleibt True
7. Person: last_contact_at, next_followup_at, Status
"""

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sellspecht.db.store import Store, now as utcnow
from sellspecht.outreach import repo
from sellspecht.outreach.approval import APPROVERS, qc_allowed
from sellspecht.outreach.linkedin.channel import ReplyDetected
from sellspecht.outreach.channels import Checkpoint
from sellspecht.profile.outreach import OutreachSpec
from sellspecht.runs import PhaseResult

STUCK_AFTER = timedelta(minutes=30)
DEFAULT_DAILY_LIMIT = 20
CHECKPOINT_KEY = "linkedin_checkpoint_at"


def _local(spec: OutreachSpec, now: datetime) -> datetime:
    return now.astimezone(ZoneInfo(spec.send_window.timezone))


def in_window(spec: OutreachSpec, now: datetime) -> bool:
    local = _local(spec, now)
    w = spec.send_window
    return local.weekday() in w.weekdays and w.start <= f"{local:%H:%M}" < w.end


def day_start(spec: OutreachSpec, now: datetime) -> datetime:
    local = _local(spec, now)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def daily_limit(spec: OutreachSpec, channel_obj, channel: str, step: str) -> int:
    limit = spec.daily_limits.get(spec.limit_key(channel, step), DEFAULT_DAILY_LIMIT)
    cap = getattr(channel_obj, "max_per_day", None)
    return min(limit, cap) if cap is not None else limit


def sent_today(store: Store, spec: OutreachSpec, channel: str, step: str, now: datetime) -> int:
    since = day_start(spec, now)
    if channel == "linkedin" and "linkedin_connect" in spec.daily_limits:
        if step == "connect":
            return repo.count_sent_since(store, channel, since, steps=("connect",))
        return repo.count_sent_since(store, channel, since, exclude_steps=("connect",))
    return repo.count_sent_since(store, channel, since)


def _after_send(store: Store, spec: OutreachSpec, msg: dict, person: dict, now: datetime) -> None:
    fields: dict = {"last_contact_at": now}
    step, days = msg["step"], spec.followup_days
    if step == "connect":
        fields["linkedin_status"] = "requested"
    else:
        nxt = {"first": 0, "fu1": 1}.get(step)
        fields["next_followup_at"] = now + timedelta(days=days[nxt]) if nxt is not None and len(days) > nxt else None
        if person.get("status") in (None, "new", "qualified"):
            fields["status"] = "contacted"
    repo.update_person(store, person["person_id"], **fields)


def send_one(store: Store, spec: OutreachSpec, channel_obj, msg: dict, now: datetime) -> PhaseResult:
    mid = msg["message_id"]
    if msg.get("maybe_sent"):  # nie erneut versuchen
        repo.transition(store, mid, "approved", "failed", error="maybe_sent bereits gesetzt – nicht erneut senden")
        return PhaseResult("work", "send", "red", f"{mid}: war möglicherweise schon gesendet – nicht erneut")
    if not store.claim_message(mid):
        return PhaseResult("work", "send", "skipped", f"{mid}: nicht mehr freigegeben oder schon in Arbeit")
    person = repo.get_person(store, msg["person_id"])
    company = store.get_company(person["company_id"])
    who = f"{person['full_name']} ({msg['channel']}/{msg['step']})"

    def back(to: str, reason: str) -> PhaseResult:
        repo.transition(store, mid, "sending", to, error=reason)
        return PhaseResult("work", "send", "skipped", f"{who}: {reason}")

    if msg.get("approved_by") not in APPROVERS:
        return back("pending_review", f"ungültige Freigabe ({msg.get('approved_by')!r}) – zurück in Prüfung")
    if msg["approved_by"] == "qc" and not qc_allowed(spec, msg["channel"], msg["step"]):
        return back("pending_review", "QC-Freigabe ist laut Profil nicht mehr erlaubt – zurück in Prüfung")
    if stop := repo.person_stopped(store, person):
        return back("cancelled", stop)
    if store.is_suppressed(email=person.get("email"), domain=company.get("domain"),
                           linkedin=person.get("linkedin_url")):
        return back("cancelled", "gesperrt (Sperrliste)")
    if msg["channel"] == "email" and not person.get("email"):
        return back("cancelled", "keine E-Mail-Adresse")
    if msg["channel"] == "linkedin" and msg["step"] != "connect" and person.get("linkedin_status") != "connected":
        return back("approved", "noch nicht verbunden – wartet")
    if not repo.mark_maybe_sent(store, mid):
        return PhaseResult("work", "send", "red", f"{who}: maybe_sent nicht setzbar – nicht gesendet")
    try:
        external_id = channel_obj.send(msg, person)
    except ReplyDetected as e:  # vor dem Tippen erkannt: nichts gesendet, Kontakt hat geantwortet
        repo.transition(store, mid, "sending", "cancelled", error=str(e))
        repo.update_person(store, person["person_id"], status="replied")
        return PhaseResult("work", "send", "skipped", f"{who}: {e}")
    except Exception as e:  # noqa: BLE001 – jeder Fehler: failed, nie erneut
        repo.transition(store, mid, "sending", "failed", error=f"{type(e).__name__}: {e}"[:1000])
        if isinstance(e, Checkpoint):
            raise
        return PhaseResult("work", "send", "red", f"{who}: {type(e).__name__}: {e}")
    repo.transition(store, mid, "sending", "sent", sent_at=now, external_id=str(external_id)[:255])
    _after_send(store, spec, msg, person, now)
    return PhaseResult("work", "send", "ok", f"{who}: gesendet", {"sent": 1})


def probe_channels(spec: OutreachSpec, channels: dict) -> dict[str, tuple[bool, str]]:
    out = {}
    for name in spec.channels:
        ch = channels.get(name)
        if ch is None:
            out[name] = (False, f"Kanal {name} nicht eingerichtet")
            continue
        try:
            out[name] = ch.probe()
        except Exception as e:  # noqa: BLE001
            out[name] = (False, f"{name}: {e!r}")
    return out


def send_approved(store: Store, spec: OutreachSpec, channels: dict, now: datetime | None = None,
                  limit: int = 50, deadline: float | None = None, record=None, dry_run: bool = False,
                  health: dict | None = None) -> list[PhaseResult]:
    now = now or utcnow()
    results: list[PhaseResult] = []

    def emit(r: PhaseResult) -> None:
        results.append(r)
        if record:
            record(r)

    if not dry_run and (n := repo.expire_stuck_sending(store, now - STUCK_AFTER)):
        emit(PhaseResult("work", "send", "red", f"{n} Nachricht(en) hingen in 'sending' → failed (bitte prüfen)"))
    approved = repo.messages_with_status(store, "approved", limit)
    if not approved:
        return results
    if not in_window(spec, now):
        emit(PhaseResult("work", "send", "skipped", f"außerhalb des Versandfensters ({len(approved)} warten)"))
        return results
    health = health if health is not None else probe_channels(spec, channels)
    used: dict[str, int] = {}
    caps: dict[str, int] = {}
    blocked: dict[str, str] = {}
    for msg in approved:
        if deadline is not None and time.monotonic() > deadline:
            emit(PhaseResult("work", "send", "skipped", "Zeitgrenze des Zyklus erreicht"))
            break
        name, step = msg["channel"], msg["step"]
        if name not in spec.channels:
            blocked.setdefault(name, f"Kanal {name} ist im Profil nicht erlaubt")
        elif not health.get(name, (False,))[0]:
            blocked.setdefault(name, health.get(name, (False, f"Kanal {name} nicht eingerichtet"))[1])
        if name in blocked:
            continue
        ch = channels[name]
        key = spec.limit_key(name, step)
        if key not in used:
            used[key] = sent_today(store, spec, name, step, now)
            caps[key] = daily_limit(spec, ch, name, step)
        if used[key] >= caps[key]:
            continue
        if dry_run:
            person = repo.get_person(store, msg["person_id"])
            company = store.get_company(person["company_id"])
            why = repo.person_stopped(store, person) or (
                "gesperrt" if store.is_suppressed(email=person.get("email"), domain=company.get("domain"),
                                                  linkedin=person.get("linkedin_url")) else "")
            emit(PhaseResult("dry-run", "send", "skipped" if why else "ok",
                             f"{person['full_name']} ({name}/{step}, {msg['approved_by']}): "
                             + (f"würde NICHT senden – {why}" if why else "würde senden")
                             + (f" – {msg['subject']}" if msg.get("subject") else "")))
            used[key] += 0 if why else 1
            continue
        try:
            r = send_one(store, spec, ch, msg, now)
        except Checkpoint as e:
            store.set_setting(CHECKPOINT_KEY, now.isoformat())
            blocked[name] = f"Checkpoint/Captcha – Kanal gestoppt: {e}"
            emit(PhaseResult("work", "send", "red", f"{name}: Sicherheitsprüfung verlangt – gestoppt, "
                                                    f"bitte selbst lösen (sellspecht linkedin login): {e}"))
            continue
        except Exception as e:  # noqa: BLE001
            r = PhaseResult("work", "send", "red", f"{msg['message_id']}: unerwarteter Fehler: {e!r}")
        if r.counts.get("sent"):
            used[key] += 1
        emit(r)
    for name, reason in blocked.items():
        emit(PhaseResult("work", "send", "skipped", f"{name}: {reason}"))
    for key in [k for k, v in used.items() if v >= caps[k]]:
        emit(PhaseResult("work", "send", "skipped", f"Tageslimit {key} erreicht ({caps[key]})"))
    for ch in channels.values():
        if hasattr(ch, "close") and not dry_run:
            try:
                ch.close()
            except Exception:  # noqa: BLE001
                pass
    return results
