# SPDX-License-Identifier: AGPL-3.0-or-later
"""CLI: sellspecht learn [--min-events 20] [--out vorschlag.yaml] – schlägt nur vor, ändert nie das Profil."""

from pathlib import Path

import typer


def register_actions(reg) -> None:
    pass


def register_cli(app: typer.Typer) -> None:
    @app.command("learn")
    def learn_cmd(min_events: int = typer.Option(20, "--min-events", help="Mindestzahl Erfolge bzw. Labels"),
                  out: Path = typer.Option(None, "--out", help="Vorschlag als YAML-Datei speichern")) -> None:
        """Vorschlag für Profil-Änderungen aus Antworten, Terminen und Labels (wird nie angewendet)."""
        from sellspecht.cli import _store, load_profile
        from sellspecht.config import Settings
        from sellspecht.learn.lift import learn, render_yaml

        settings = Settings()
        store = _store(settings)
        store.init_schema()
        profile = load_profile(settings.profile_path)
        if out is not None and out.resolve() == Path(settings.profile_path).resolve():
            typer.echo("✗ --out darf nicht das Profil selbst sein (Vorschläge werden nie angewendet)")
            raise typer.Exit(1)
        text = render_yaml(learn(store, profile, min_events), profile.version)
        typer.echo(text)
        if out is not None:
            out.write_text(text, encoding="utf-8")
            typer.echo(f"✓ Vorschlag nach {out} geschrieben – Profil unverändert")
