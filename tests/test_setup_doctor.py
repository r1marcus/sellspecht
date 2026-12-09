# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

from typer.testing import CliRunner

from sellspecht.cli import app

ROOT = Path(__file__).parent.parent


def _env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "profiles").mkdir()
    (tmp_path / "profiles" / "beispiel.yaml").write_text(
        (ROOT / "profiles" / "beispiel.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    for k in ("SELLSPECHT_PROFILE_PATH", "SELLSPECHT_DB_URL", "SELLSPECHT_LLM", "SELLSPECHT_SEARXNG_URL"):
        monkeypatch.delenv(k, raising=False)


def test_setup_creates_env_and_profile(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    r = CliRunner().invoke(app, ["setup"])
    assert r.exit_code == 0, r.output
    env = (tmp_path / ".env").read_text()
    assert "SELLSPECHT_PROFILE_PATH=profiles/mein-profil.yaml" in env
    secret = [l for l in env.splitlines() if l.startswith("SEARXNG_SECRET=")][0].split("=", 1)[1]
    assert len(secret) >= 32
    assert (tmp_path / "profiles" / "mein-profil.yaml").exists()


def test_setup_never_overwrites(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    (tmp_path / ".env").write_text("EIGEN=1\n")
    (tmp_path / "profiles" / "mein-profil.yaml").write_text("name: eigen\n")
    r = CliRunner().invoke(app, ["setup"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / ".env").read_text() == "EIGEN=1\n"
    assert (tmp_path / "profiles" / "mein-profil.yaml").read_text() == "name: eigen\n"
    assert "bleibt" in r.output


def test_doctor_reports_each_check_and_fails_honestly(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", "profiles/beispiel.yaml")
    monkeypatch.setenv("SELLSPECHT_LLM", "fake")
    monkeypatch.setenv("SELLSPECHT_SEARXNG_URL", "http://127.0.0.1:9")  # nicht erreichbar
    r = CliRunner().invoke(app, ["doctor"])
    assert r.exit_code == 1, r.output
    assert "✓ Profil" in r.output
    assert "✓ Datenbank" in r.output
    assert "✓ Sprachmodell" in r.output
    assert "✗ Suche" in r.output
    assert "docker compose up -d" in r.output  # Hinweis zur Behebung


def test_doctor_flags_invalid_profile(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    (tmp_path / "profiles" / "kaputt.yaml").write_text("name: x\n")
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", "profiles/kaputt.yaml")
    monkeypatch.setenv("SELLSPECHT_LLM", "fake")
    monkeypatch.setenv("SELLSPECHT_SEARXNG_URL", "http://127.0.0.1:9")
    r = CliRunner().invoke(app, ["doctor"])
    assert r.exit_code == 1
    assert "✗ Profil" in r.output


def test_compose_and_searxng_config_consistent():
    import yaml
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    svc = compose["services"]["searxng"]
    assert ":latest" not in svc["image"] and ":" in svc["image"]
    assert "127.0.0.1:8888:8080" in svc["ports"]
    settings = yaml.safe_load((ROOT / "deploy" / "searxng" / "settings.yml").read_text())
    assert "json" in settings["search"]["formats"]
    assert settings["server"]["limiter"] is False


def test_agent_guide_exists_and_has_red_lines():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for must in ("sellspecht setup", "sellspecht doctor", "docker compose up -d", "nie", "Profil"):
        assert must in text
    assert "@AGENTS.md" in (ROOT / "CLAUDE.md").read_text(encoding="utf-8")


def test_doctor_json_for_agents(tmp_path, monkeypatch):
    import json
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("SELLSPECHT_PROFILE_PATH", "profiles/beispiel.yaml")
    monkeypatch.setenv("SELLSPECHT_LLM", "fake")
    monkeypatch.setenv("SELLSPECHT_SEARXNG_URL", "http://127.0.0.1:9")
    r = CliRunner().invoke(app, ["doctor", "--json"])
    data = json.loads(r.output)
    assert data["ready"] is False
    assert data["checks"]["profil"]["ok"] and data["checks"]["suche"]["ok"] is False
    assert data["profile_is_example"] is True  # Beispielprofil noch nicht angepasst
    assert data["counts"] == {"firmen": 0, "bewertet": 0, "personen": 0, "zur_freigabe": 0}
    assert data["next_step"]
