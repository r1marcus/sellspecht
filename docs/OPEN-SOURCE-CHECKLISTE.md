# Checkliste vor der Veröffentlichung

Stand 09.12.2026. Nichts davon ist erledigt, solange es hier offen steht.

## Pflicht vor dem ersten Push
- [x] **Name** „Sellspecht“ (GitHub, PyPI, sellspecht.de frei am 09.12.2026); Paket, Befehl, Variablen umbenannt.
- [ ] **Markenrecherche** DPMA/EUIPO für „Sellspecht“ (Abstand zu „Sellbird“) und Domain sellspecht.de sichern.
- [x] **Owner-URL** (r1marcus; bei Umzug in eine Organisation erneut ersetzen): `OWNER` ersetzen in `README.md`, `README.en.md`, `pyproject.toml` (`[project.urls]`),
      `.github/workflows/cla.yml`, `.github/ISSUE_TEMPLATE/config.yml`, `CONTRIBUTING.md`, `SECURITY.md`.
- [ ] **CLA juristisch prüfen** lassen (`CLA.md` ist ein Entwurf; Rechteeinräumung nach deutschem
      Urheberrecht, Unterlizenzierung, Widerruf, Arbeitgeber-Beiträge).
- [x] **Git-Historie**: als frischer Einzelcommit gestartet; ungekürzte Historie liegt als Bundle im privaten Repo.
- [ ] ~~Git-Historie entscheiden~~: Sie enthält Fundstellen (siehe Bericht der PII-Prüfung): echte
      Firmen-/Personennamen in früheren Test-Commits und die GitHub-noreply-Adresse des Autors in
      Commit-Metadaten. Entweder bewusst so veröffentlichen oder als frischen Squash-Einzelcommit starten.
- [x] **Interne Dokumente** ins private Repo verschoben, Roadmap neutralisiert.
- [ ] ~~Interne Dokumente prüfen~~: `docs/design/` und `docs/superpowers/` sowie `docs/ROADMAP.md` nennen
      interne Details (eigene Infrastruktur, Pipeline-Umzug, Namen, Strategie). Entfernen oder
      neutralisieren, bevor das Repo öffentlich wird. Außerdem `CLAUDE.md` und `AGENTS.md` lesen.
- [ ] **Maintainer-Kontakt** in `CODE_OF_CONDUCT.md` eintragen (Platzhalter), keine private Adresse nutzen.
- [x] Link zur Rüb-Studio-Website im README.

## GitHub einrichten
- [ ] Repo anlegen, `main` schützen (PR + grüner CI-Check + CLA-Check erforderlich).
- [ ] **Private Vulnerability Reporting** aktivieren (Settings → Code security).
- [ ] **CLA-Bot**: Branch `cla-signatures` anlegen (leer, ohne Schutzregeln), Workflow `cla.yml` aktivieren;
      der Bot braucht Schreibrechte auf diesen Branch. Mit einem Test-PR prüfen.
- [ ] Issues/Discussions aktivieren, Topics und Beschreibung setzen.
- [ ] Dependabot oder Renovate für Actions-Pins (SHAs) und `uv.lock`.
- [ ] Actions-Pins in `ci.yml`/`cla.yml` sind SHAs mit Versionskommentar; bei Updates erneuern.

## Vor dem Release 0.1.0
- [ ] Letzter Secret-Scan (z. B. gitleaks) über Arbeitsbaum und Historie.
- [ ] `CHANGELOG.md`: Datum für 0.1.0 eintragen, Tag `v0.1.0`.
- [ ] Haftungshinweis (LinkedIn-AGB, UWG § 7, DSGVO) juristisch gegenlesen.
- [ ] Prüfen, dass `uv.lock` und Abhängigkeitslizenzen mit AGPL vereinbar sind.
- [ ] Veröffentlichung nach ROADMAP erst nach Stufe 1b: Abnahme gegen reale Bewertungen.
- [ ] Frischer Klon: `uv sync`, `uv run sellspecht setup`, `doctor`, Tests laufen.
