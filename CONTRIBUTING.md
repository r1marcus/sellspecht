# Mitwirken an Sellspecht

Danke für dein Interesse. Dieses Dokument ist auf Deutsch, ein kurzer englischer Abschnitt steht am Ende.

## Setup

Du brauchst Python 3.12 oder neuer und [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/r1marcus/sellspecht
cd sellspecht
uv sync                  # Abhängigkeiten inkl. dev-Gruppe (pytest, respx, ruff)
uv run pytest -q         # Tests
uv run ruff check        # Lint
```

Optional für manuelle Läufe: `uv run sellspecht setup` und `docker compose up -d` (lokale Suche), siehe README.

## Tests und TDD

- **Test zuerst:** Schreibe für Fehlerbehebungen und neue Funktionen zuerst einen fehlschlagenden Test,
  dann die Umsetzung. PRs ohne Tests für neues Verhalten werden zurückgewiesen.
- Tests dürfen **nie echt senden und kein Netz benutzen**: HTTP wird mit `respx` abgefangen, Kanäle und
  Sprachmodell sind im Test Fakes.
- **Keine echten Daten** in Tests, Fixtures oder Beispielen: nur ausgedachte Firmen und Personen
  (z. B. „Beispiel Maschinenbau GmbH“) und Domains wie `beispiel-mb.de` oder `*.example`.
- `uv run pytest -q` und `uv run ruff check` müssen grün sein, bevor du einen PR öffnest.

## Plugin-Architektur

Erweiterungen kommen als eigenes Teilpaket `src/sellspecht/<paket>/` mit einer Datei `register.py`.
`daemon.py` und `cli.py` werden dafür nicht angefasst. Die vollständigen Regeln stehen in
[docs/design/vertraege.md](docs/design/vertraege.md). Kurzfassung:

- `register_actions(reg)` hängt Aktionen (`Action(...)`) und Proben (`reg.add_probe`) in die
  Prioritätsleiter ein. Ränge: 10 send · 15 check_replies · 20 qc · 25 write · 40 find_people ·
  45 verify_email · 50 score · 60 signals · 70 enrich · 90 discover.
- `register_cli(app)` ergänzt Befehle (`@app.command()` oder `app.add_typer(...)`).
- Schwere Abhängigkeiten nur in Funktionen importieren und als optionales Extra in `pyproject.toml` eintragen.
- Datenbank: neue Spalten nur nullable oder mit `server_default`, am Dateiende von `db/schema.py`.
- **Harte Garantien** mit Tests: kein Versand ohne Freigabe (`approved`), Sperrliste prüfen,
  Fremdtext mit `fence_untrusted()` in Prompts, ehrlicher Status (nie `ok` bei Fehlschlag).

## Pull Requests

1. Fork, Branch von `main`, kleine thematisch klare Änderungen.
2. `CHANGELOG.md` unter „Unreleased“ ergänzen.
3. PR-Vorlage ausfüllen.

## Contributor License Agreement (CLA)

Beiträge setzen die Zustimmung zur [CLA](CLA.md) voraus: Du räumst der Rueb Holding UG
(haftungsbeschränkt) ein Nutzungsrecht ein, das auch Lizenzen außer der AGPL umfasst. Beim ersten PR
fordert der CLA-Bot dich auf, mit dem Kommentar „Ich stimme der CLA zu.“ zuzustimmen. Die Unterschrift
wird einmalig gespeichert.

## Verhalten

Es gilt der [Verhaltenskodex](CODE_OF_CONDUCT.md). Sicherheitslücken bitte nach [SECURITY.md](SECURITY.md) melden.

---

## Contributing (English, short)

- Setup: `uv sync`, then `uv run pytest -q` and `uv run ruff check` (both must pass).
- Write the failing test first. Tests never send for real and never use the network (`respx`, fakes).
  Use fictional companies and people only.
- Extend via a sub-package `src/sellspecht/<package>/register.py` (`register_actions`, `register_cli`);
  do not edit `daemon.py` or `cli.py`. Rules: [docs/design/vertraege.md](docs/design/vertraege.md) (German).
- Contributions require agreeing to the [CLA](CLA.md) (comment "Ich stimme der CLA zu." on your first PR;
  the CLA bot guides you). Documentation and discussion in English are welcome.
