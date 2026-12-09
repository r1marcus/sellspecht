# SPDX-License-Identifier: AGPL-3.0-or-later
from typer.testing import CliRunner

from sellspecht.cli import app


def test_version_command():
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output


def test_init_creates_db(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{tmp_path}/x/a.db")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(Path(__file__).parent.parent / "profiles" / "beispiel.yaml"))
    result = CliRunner().invoke(app, ["init"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "x" / "a.db").exists()
    assert "7 Signale" in result.output


def test_import_csv_command(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{tmp_path}/a.db")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(Path(__file__).parent.parent / "profiles" / "beispiel.yaml"))
    CliRunner().invoke(app, ["init"])
    p = tmp_path / "l.csv"
    p.write_text("Firma,Website\nA GmbH,a.de\n", encoding="utf-8")
    result = CliRunner().invoke(app, ["import-csv", str(p)])
    assert result.exit_code == 0 and "'new': 1" in result.output


def test_run_once_and_status_with_fake(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{tmp_path}/a.db")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(Path(__file__).parent.parent / "profiles" / "beispiel.yaml"))
    monkeypatch.setenv("SELLSPECHT_LLM", "fake")
    monkeypatch.setenv("SELLSPECHT_SEARXNG_URL", "http://127.0.0.1:9")  # nicht erreichbar
    r = CliRunner().invoke(app, ["run", "--once"])
    assert r.exit_code == 0, r.output
    assert "✗ search" in r.output
    s = CliRunner().invoke(app, ["status"])
    assert s.exit_code == 0 and "Vorrat" in s.output and "preflight/search" in s.output


def test_missing_profile_friendly_error(tmp_path, monkeypatch):
    monkeypatch.setenv("SELLSPECHT_DB_URL", f"sqlite:///{tmp_path}/a.db")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", str(tmp_path / "fehlt.yaml"))
    r = CliRunner().invoke(app, ["init"])
    assert r.exit_code == 1 and "Profil" in r.output and "Traceback" not in r.output
