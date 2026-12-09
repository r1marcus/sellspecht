# Changelog

Alle nennenswerten Änderungen stehen hier. Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [SemVer](https://semver.org/lang/de/).

## [Unreleased]

### Hinzugefügt
- Dateien für die Veröffentlichung: CI, CLA-Workflow, Issue-/PR-Vorlagen, CONTRIBUTING, SECURITY,
  Verhaltenskodex, `.env.example`, englische README, Veröffentlichungs-Checkliste.
- Ruff-Konfiguration und dev-Abhängigkeit `ruff`.

### Geändert
- Echte Firmen- und Personennamen in Tests und Fixtures durch ausgedachte ersetzt.

## [0.1.0] - Unveröffentlicht

### Hinzugefügt
- **Stufe 0:** Gerüst mit CLI (Typer), Datenbank (SQLite/Postgres über SQLAlchemy), Daemon mit
  Prioritätsleiter und ehrlichem Status (`ok`/`skipped`/`red`).
- **Stufe 1a:** Finden über SearXNG und CSV-Import, Website- und Impressum-Auswertung, Signale
  (Stellenanzeigen, News, Stellenabbau), Bewertung nach Fit × Anlass aus einem YAML-Profil, CSV-Export.
- **Einfachmodus:** `sellspecht setup` und `sellspecht doctor`, `docker-compose.yml` für die lokale Suche,
  `AGENTS.md` zur Einrichtung durch einen KI-Agenten.
- **Plugin-Verträge:** Aktions-Register, CLI-Plugins über `sellspecht/<paket>/register.py`,
  Datenbankschema v2 mit additiver Migration, Sperrliste (`suppressions`).
