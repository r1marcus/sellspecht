# SPDX-License-Identifier: AGPL-3.0-or-later
"""Befehle: review, approve, send, linkedin login/sync. Freigeben kann hier nur ein Mensch."""

import json
import os
import shlex
import subprocess
import tempfile
import uuid
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import typer


def edit_text(text: str) -> str | None:
    """Text im $EDITOR (bzw. $VISUAL, sonst nano/vi) bearbeiten. None, wenn der Editor scheitert."""
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("nano" if os.path.exists("/usr/bin/nano")
                                                                       else "vi")
    with tempfile.TemporaryDirectory(prefix="sellspecht-edit-") as tmp:
        path = Path(tmp) / "nachricht.txt"
        path.write_text(text, encoding="utf-8")
        try:
            rc = subprocess.call([*shlex.split(editor), str(path)])
        except OSError as e:
            typer.echo(f"✗ Editor nicht startbar ({editor}): {e}")
            return None
        if rc != 0:
            return None
        return path.read_text(encoding="utf-8")


def _env():
    from sellspecht.cli import _store, load_profile
    from sellspecht.config import Settings

    settings = Settings()
    store = _store(settings)
    store.init_schema()
    return settings, store, load_profile(settings.profile_path)


def _notes(m: dict) -> list[str]:
    try:
        return json.loads(m.get("qc_notes") or "[]")
    except (TypeError, ValueError):
        return [str(m.get("qc_notes"))]


def _show(store, m: dict, index: int | None = None, total: int | None = None) -> None:
    from sellspecht.outreach import repo

    p = repo.get_person(store, m["person_id"])
    c = store.get_company(p["company_id"])
    head = f"[{index}/{total}] " if index else ""
    typer.echo("─" * 72)
    typer.echo(f"{head}{p['full_name']} · {p.get('role') or '–'} · {c['name']}")
    typer.echo(f"Kanal {m['channel']} / {m['step']} · an: {p.get('email') if m['channel'] == 'email' else p.get('linkedin_url')}")
    qc = m.get("qc_status")
    typer.echo(f"QC: {qc}" + "".join(f"\n  ✗ {n}" for n in _notes(m)))
    if m.get("subject"):
        typer.echo(f"Betreff: {m['subject']}")
    typer.echo("")
    typer.echo(m["body"] or "(Vernetzungsanfrage ohne Notiz)")
    typer.echo("")


def _edit(store, profile, m: dict) -> dict:
    from sellspecht.outreach import repo
    from sellspecht.outreach.qc import check_message

    text = (f"Betreff: {m.get('subject') or ''}\n\n" if m["channel"] == "email" else "") + (m["body"] or "")
    new = edit_text(text)
    if new is None or new == text:
        typer.echo("– unverändert")
        return m
    subject = m.get("subject")
    if m["channel"] == "email" and new.startswith("Betreff:"):
        first, _, rest = new.partition("\n")
        subject, new = first.removeprefix("Betreff:").strip(), rest.lstrip("\n")
    body = new.rstrip()
    p = repo.get_person(store, m["person_id"])
    c = store.get_company(p["company_id"])
    edited = {**m, "body": body, "subject": subject}
    issues = check_message(edited, p, c, profile.outreach, profile.language)
    repo.update_message(store, m["message_id"], body=body, subject=subject,
                        qc_status="passed" if not issues else "failed",
                        qc_notes=json.dumps(issues, ensure_ascii=False))
    return store.get_message(m["message_id"])


def review(channel: str = typer.Option(None, help="nur email oder linkedin")) -> None:
    """Entwürfe in Prüfung durchgehen: a=freigeben, r=ablehnen, e=bearbeiten ($EDITOR), s=überspringen, q=Ende."""
    from sellspecht.outreach import repo
    from sellspecht.outreach.approval import ApprovalError, approve, reject

    _, store, profile = _env()
    msgs = repo.messages_with_status(store, "pending_review", channel=channel)
    if not msgs:
        typer.echo("Nichts in Prüfung.")
        return
    done = Counter()
    for i, m in enumerate(msgs, 1):
        while True:
            _show(store, m, i, len(msgs))
            choice = typer.prompt("[a] freigeben  [r] ablehnen  [e] bearbeiten  [s] überspringen  [q] Ende",
                                  default="s").strip().lower()[:1]
            try:
                if choice == "a":
                    approve(store, m["message_id"], "human")
                    done["freigegeben"] += 1
                elif choice == "r":
                    reject(store, m["message_id"])
                    done["abgelehnt"] += 1
                elif choice == "e":
                    m = _edit(store, profile, m)
                    continue
                elif choice == "q":
                    typer.echo(f"Ende. {dict(done)}")
                    return
                else:
                    done["übersprungen"] += 1
            except ApprovalError as e:
                typer.echo(f"✗ {e}")
            break
    typer.echo(f"Fertig. {dict(done)}")


def approve_cmd(batch: str = typer.Option(None, "--batch", help="Charge (batch_id) freigeben"),
                all_email: bool = typer.Option(False, "--all-email", help="alle geprüften E-Mails in Prüfung")) -> None:
    """E-Mail-Chargen freigeben: Liste ansehen, dann die Bestätigung exakt eintippen."""
    from sellspecht.outreach import repo
    from sellspecht.outreach.approval import approve

    _, store, _ = _env()
    pending = repo.messages_with_status(store, "pending_review", channel="email")
    if not batch and not all_email:
        counts = Counter(m.get("batch_id") or "(ohne)" for m in pending)
        if not counts:
            typer.echo("Keine E-Mails in Prüfung.")
            return
        typer.echo("E-Mail-Chargen in Prüfung:")
        for b, n in counts.most_common():
            typer.echo(f"  {b}: {n}")
        typer.echo("Freigeben: sellspecht approve --batch <id>  oder  sellspecht approve --all-email")
        return
    msgs = [m for m in pending if not batch or m.get("batch_id") == batch]
    ok = [m for m in msgs if m.get("qc_status") == "passed"]
    skipped = [m for m in msgs if m.get("qc_status") != "passed"]
    if not ok:
        typer.echo("Keine geprüften E-Mails zum Freigeben." + (f" ({len(skipped)} mit QC-Mängeln → sellspecht review)"
                                                              if skipped else ""))
        raise typer.Exit(1)
    for m in ok:
        p = repo.get_person(store, m["person_id"])
        typer.echo(f"  {p['full_name']} <{p.get('email')}> · {m['step']} · {m.get('subject') or ''}")
    if skipped:
        typer.echo(f"Nicht enthalten: {len(skipped)} mit QC-Mängeln (einzeln über sellspecht review).")
    token = f"FREIGEBEN {len(ok)}"
    typed = typer.prompt(f"Diese {len(ok)} E-Mails freigeben? Zum Bestätigen exakt „{token}“ eintippen", default="")
    if typed.strip() != token:
        typer.echo("✗ Abgebrochen – nichts freigegeben.")
        raise typer.Exit(1)
    batch_id = batch or str(uuid.uuid4())
    for m in ok:
        approve(store, m["message_id"], "human", batch_id=batch_id)
    typer.echo(f"✓ {len(ok)} E-Mails freigegeben (Charge {batch_id}). Versand im Fenster: sellspecht send oder Daemon.")


def send_cmd(dry_run: bool = typer.Option(False, "--dry-run", help="nur zeigen, was gesendet würde")) -> None:
    """Freigegebene Nachrichten senden (Fenster, Tageslimit, Sperrliste gelten)."""
    from sellspecht.outreach.register import build_channels
    from sellspecht.outreach.send import send_approved
    from sellspecht.runs import RunLog

    _, store, profile = _env()
    channels = build_channels(SimpleNamespace(profile=profile, store=store))
    results = send_approved(store, profile.outreach, channels, dry_run=dry_run)
    if not results:
        typer.echo("Nichts freigegeben.")
    log = RunLog(store)
    for r in results:
        mark = {"ok": "✓", "skipped": "–", "red": "✗"}[r.status]
        typer.echo(f"{mark} {r.reason}")
        if not dry_run:
            log.record(r)
    if any(r.status == "red" for r in results):
        raise typer.Exit(1)


linkedin_app = typer.Typer(no_args_is_help=True, help="LinkedIn-Kanal (experimentell, Extra 'linkedin').")


@linkedin_app.command("login")
def linkedin_login() -> None:
    """Browser sichtbar öffnen – du meldest dich selbst an. Danach Enter drücken."""
    from sellspecht.outreach.linkedin.channel import login_interactive
    from sellspecht.outreach.settings import LinkedInSettings

    try:
        import playwright  # noqa: F401
    except ImportError:
        typer.echo("✗ Playwright fehlt: uv sync --extra linkedin && uv run playwright install chromium")
        raise typer.Exit(1) from None
    _, store, _ = _env()
    ok, reason = login_interactive(LinkedInSettings().profile_dir,
                                   lambda: typer.prompt("Im Browser anmelden, dann hier Enter drücken",
                                                        default="", show_default=False), store=store)
    typer.echo(("✓ " if ok else "✗ ") + reason)
    if not ok:
        raise typer.Exit(1)


@linkedin_app.command("sync")
def linkedin_sync() -> None:
    """Verbindungsstatus abgleichen (liest die Kontaktliste, sendet nichts)."""
    from sellspecht.outreach.channels import Checkpoint
    from sellspecht.outreach.register import build_channels

    _, store, profile = _env()
    ch = build_channels(SimpleNamespace(profile=profile, store=store)).get("linkedin")
    if ch is None:
        typer.echo("✗ LinkedIn steht nicht in outreach.channels")
        raise typer.Exit(1)
    ok, reason = ch.probe()
    if not ok:
        typer.echo(f"✗ {reason}")
        raise typer.Exit(1)
    try:
        typer.echo(f"✓ {ch.sync_connections(store)} neue Verbindung(en)")
    except Checkpoint as e:
        from sellspecht.db.store import now
        from sellspecht.outreach.send import CHECKPOINT_KEY

        store.set_setting(CHECKPOINT_KEY, now().isoformat())
        typer.echo(f"✗ Sicherheitsprüfung – gestoppt, bitte selbst lösen (sellspecht linkedin login): {e}")
        raise typer.Exit(1) from None
    finally:
        ch.close()


def register(app) -> None:
    app.command("review")(review)
    app.command("approve")(approve_cmd)
    app.command("send")(send_cmd)
    app.add_typer(linkedin_app, name="linkedin")
