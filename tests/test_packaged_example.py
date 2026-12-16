# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

from typer.testing import CliRunner

from sellspecht.cli import app

ROOT = Path(__file__).resolve().parents[1]


def test_packaged_example_matches_repo():
    assert (ROOT / "src/sellspecht/profile/beispiel.yaml").read_text() == (ROOT / "profiles/beispiel.yaml").read_text()


def test_setup_outside_repo_uses_packaged_example(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["setup"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "profiles/mein-profil.yaml").exists()
    assert (tmp_path / "profiles/beispiel.yaml").exists()
