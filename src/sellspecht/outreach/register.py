# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anmeldung beim Daemon und an der Kommandozeile (Verträge: plugins.py, docs/design/vertraege.md).

Ränge: 10 send · 20 qc · 25 write · 30 linkedin_sync (Verbindungsstatus abgleichen).
"""

import time
from datetime import datetime, timedelta

from sellspecht.db.store import now
from sellspecht.plugins import Action, Registry
from sellspecht.runs import PhaseResult

SYNC_EVERY = timedelta(hours=6)
SYNC_KEY = "linkedin_synced_at"


def _spec(ctx):
    return ctx.profile.outreach


def build_channels(ctx) -> dict:
    """Kanäle aus Umgebung/Profil bauen. Tests setzen `ctx.channels` vorher selbst (Fakes)."""
    existing = getattr(ctx, "channels", None)
    if existing is not None:
        return existing
    from sellspecht.outreach.email import EmailChannel, SmtpSettings
    from sellspecht.outreach.linkedin.channel import LinkedInChannel
    from sellspecht.outreach.settings import LinkedInSettings

    spec = _spec(ctx)
    channels: dict = {}
    if "email" in spec.channels:
        channels["email"] = EmailChannel(SmtpSettings(), footer=spec.email_footer,
                                         unsubscribe_note=spec.unsubscribe_note)
    if "linkedin" in spec.channels:
        li = LinkedInSettings()
        channels["linkedin"] = LinkedInChannel(li.profile_dir, store=ctx.store, headless=li.headless)
    ctx.channels = channels
    return channels


def _probe_channels(ctx) -> tuple[bool, str]:
    from sellspecht.outreach.send import probe_channels

    health = probe_channels(_spec(ctx), build_channels(ctx))
    if not health:
        return False, "keine Kanäle im Profil (outreach.channels)"
    ok = any(v[0] for v in health.values())
    return ok, "; ".join(f"{k}: {v[1]}" for k, v in health.items())


def _probe_linkedin(ctx) -> tuple[bool, str]:
    ch = build_channels(ctx).get("linkedin")
    return ch.probe() if ch else (False, "LinkedIn nicht im Profil")


# --- Aktionen ------------------------------------------------------------------


def _send_has_work(ctx) -> bool:
    from sellspecht.outreach import repo

    return bool(_spec(ctx).channels) and repo.has_status(ctx.store, "approved")


def _send_run(ctx, deadline: float, record) -> None:
    from sellspecht.outreach.send import send_approved

    send_approved(ctx.store, _spec(ctx), build_channels(ctx), deadline=deadline, record=record)


def _qc_has_work(ctx) -> bool:
    from sellspecht.outreach import repo

    return repo.has_status(ctx.store, "draft")


def _qc_run(ctx, deadline: float, record) -> None:
    from sellspecht.outreach import repo
    from sellspecht.outreach.qc import qc_message

    for msg in repo.messages_with_status(ctx.store, "draft", 50):
        if time.monotonic() > deadline:
            record(PhaseResult("work", "qc", "skipped", "Zeitgrenze des Zyklus erreicht"))
            return
        try:
            record(qc_message(ctx.store, _spec(ctx), msg, thinker=ctx.thinker, language=ctx.profile.language))
        except Exception as e:  # noqa: BLE001
            record(PhaseResult("work", "qc", "red", f"{msg['message_id']}: unerwarteter Fehler: {e!r}"))


def _write_has_work(ctx) -> bool:
    from sellspecht.outreach.write import pending_work

    return bool(pending_work(ctx.store, _spec(ctx), now(), limit=1))


def _write_run(ctx, deadline: float, record) -> None:
    from sellspecht.outreach.write import write_due

    write_due(ctx.store, ctx.thinker, ctx.profile, limit=10, deadline=deadline, record=record)


def _sync_has_work(ctx) -> bool:
    from sellspecht.outreach import repo

    if "linkedin" not in _spec(ctx).channels:
        return False
    last = ctx.store.get_setting(SYNC_KEY)
    if last and datetime.fromisoformat(last) > now() - SYNC_EVERY:
        return False
    return bool(repo.people_with_linkedin_status(ctx.store, "requested"))


def _sync_run(ctx, deadline: float, record) -> None:
    from sellspecht.outreach.channels import Checkpoint
    from sellspecht.outreach.send import CHECKPOINT_KEY

    ch = build_channels(ctx)["linkedin"]
    try:
        n = ch.sync_connections(ctx.store)
        record(PhaseResult("work", "linkedin_sync", "ok", f"{n} neue Verbindung(en)", {"connected": n}))
    except Checkpoint as e:
        ctx.store.set_setting(CHECKPOINT_KEY, now().isoformat())
        record(PhaseResult("work", "linkedin_sync", "red", f"Sicherheitsprüfung – gestoppt: {e}"))
    except Exception as e:  # noqa: BLE001
        record(PhaseResult("work", "linkedin_sync", "red", f"{type(e).__name__}: {e}"))
    finally:
        ctx.store.set_setting(SYNC_KEY, now().isoformat())
        try:
            ch.close()
        except Exception:  # noqa: BLE001
            pass


def register_actions(reg: Registry) -> None:
    reg.add_action(Action("send", 10, ("outreach_channels",), _send_has_work, _send_run))
    reg.add_action(Action("qc", 20, (), _qc_has_work, _qc_run))
    reg.add_action(Action("write", 25, ("llm",), _write_has_work, _write_run))
    reg.add_action(Action("linkedin_sync", 30, ("linkedin",), _sync_has_work, _sync_run))
    reg.add_probe("outreach_channels", _probe_channels)
    reg.add_probe("linkedin", _probe_linkedin)


def register_cli(app) -> None:
    from sellspecht.outreach.cli import register

    register(app)
