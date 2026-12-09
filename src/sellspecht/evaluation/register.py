# SPDX-License-Identifier: AGPL-3.0-or-later
"""CLI der Abnahme: sample, labels import, eval."""

from pathlib import Path

import typer


def _store():
    from sellspecht.cli import _store as make
    from sellspecht.config import Settings

    store = make(Settings())
    store.init_schema()
    return store


def register_cli(app: typer.Typer) -> None:
    labels_app = typer.Typer(no_args_is_help=True, help="Menschliche Urteile verwalten.")

    @labels_app.callback()
    def _labels() -> None:
        """Menschliche Urteile (für Abnahme und Lernen)."""

    @labels_app.command("import")
    def labels_import(path: Path,
                      source: str = typer.Option("blind", "--source", help="frei wählbar, z. B. blind oder crm")) -> None:
        """Urteile aus CSV übernehmen (Spalten domain bzw. website und urteil; optional notiz)."""
        from sellspecht.evaluation.labels import import_labels

        try:
            res = import_labels(_store(), path, source)
        except (OSError, ValueError) as e:
            typer.echo(f"✗ {e}")
            raise typer.Exit(1) from None
        typer.echo(f"✓ {res['imported']} Urteile übernommen (Quelle {source})"
                   f" · leer {res['empty']} · unlesbar {res['invalid']}"
                   f" · Domain (noch) nicht in der DB {res['unknown_domain']}")

    app.add_typer(labels_app, name="labels")

    @app.command("sample")
    def sample_cmd(n: int = typer.Option(30, "--n", help="Größe der Stichprobe"),
                   out: Path = typer.Option(Path("blind.csv"), "--out"),
                   seed: int | None = typer.Option(None, "--seed", help="für eine wiederholbare Stichprobe")) -> None:
        """Stichprobe bewerteter Firmen für eine Blindbewertung (ohne Scores, Spalte urteil leer)."""
        from sellspecht.evaluation.sample import draw_sample, write_sample

        if out.exists():
            typer.echo(f"✗ {out} existiert bereits – wird nicht überschrieben")
            raise typer.Exit(1)
        rows = draw_sample(_store(), n=n, seed=seed)
        write_sample(rows, out)
        typer.echo(f"✓ {len(rows)} Firmen nach {out} geschrieben. Spalte urteil ausfüllen "
                   "(0–100 oder ja / eher ja / eher nein / nein), dann: sellspecht labels import "
                   f"{out} --source blind")

    @app.command("eval")
    def eval_cmd(source: str | None = typer.Option(None, "--source", help="nur Urteile dieser Quelle"),
                 good: int = typer.Option(60, "--good", help="ab diesem Urteil gilt eine Firma als gut")) -> None:
        """Urteile mit dem aktuellen Score vergleichen (Spearman, Precision@k, Ausreißer, Hinweise)."""
        from sellspecht.evaluation.report import evaluate, format_report

        typer.echo(format_report(evaluate(_store(), source=source, good_threshold=good)))
