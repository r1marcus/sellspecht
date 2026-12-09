# Verträge für paralleles Bauen (Stand Schema v2)

Damit mehrere Stufen gleichzeitig entstehen, gelten diese Regeln. Wer sie brechen muss: im
Abschlussbericht begründen.

## Erweiterungspunkte (nicht daemon.py / cli.py anfassen)
- Neues Teilpaket `src/sellspecht/<paket>/` mit `register.py`:
  - `register_actions(reg)` → `reg.add_action(Action(...))`, `reg.add_probe(name, fn)`
  - `register_cli(app)` → `@app.command()` oder `app.add_typer(sub, name=...)`
- Ränge der Prioritätsleiter (siehe `plugins.Action`): 5 check_replies · 10 send · 20 qc ·
  25 write · 40 find_people · 45 verify_email · 50 score · 60 signals · 70 enrich · 90 discover
- Proben laufen nur, wenn eine Aktion mit Arbeit sie braucht. Nicht eingerichtet → `(False, "… nicht eingerichtet")`.
- Schwere Abhängigkeiten (playwright, fastapi, mcp, …) nur in Funktionen importieren und als
  optionales Extra in `pyproject.toml` eintragen: `[project.optional-dependencies] <extra> = [...]`.

## Datenbank
- Schema liegt zentral in `db/schema.py`. Neue Spalten nur **nullable oder mit server_default**
  (die additive Migration in `Store.init_schema` hängt sie an alte DBs an). Neue Tabellen/Spalten
  am **Dateiende** in einem Abschnitt `# --- Stufe <n> ---`.
- Datenzugriff der Stufe in eigenem Modul (z. B. `outreach/repo.py`, Funktionen mit `store`
  als erstem Argument). `db/store.py` nur für geteilte Garantien ändern.
- Vorhanden für alle: `people.person_score/persona/decision_level/status/linkedin_status/
  next_followup_at`, `companies.people_checked_at`, `messages.subject/qc_status/qc_notes/batch_id/
  approved_at/external_id/parent_message_id/error`, Tabellen `events`, `suppressions`, `labels`.

## Harte Garantien (Tests Pflicht)
- **Kein Versand ohne Freigabe:** gesendet wird nur `status == approved`, nach `claim_message()`
  (atomar approved→sending). `maybe_sent=True` wird nie erneut versucht.
- **`approved_by`** ist `human` oder `qc` – nie das Sprachmodell. Erstnachrichten und E-Mails
  gibt standardmäßig nur ein Mensch frei (Profil kann QC-Freigabe nur für Follow-ups erlauben).
- **Sperrliste:** jeder Versand und jede neue Person prüft `store.is_suppressed(...)`.
- **Fremdtext** (Websites, Antworten, Profile) immer mit `fence_untrusted()` in Prompts.
- **Ehrlicher Status:** `PhaseResult` ok/skipped/red; nie ok bei Fehlschlag.
- Tests senden nie echt: Kanäle hinter einem Protokoll, im Test Fakes; kein Netz in Tests (respx).

## Profil
Neue Profilabschnitte als eigenes Pydantic-Modell in `profile/<abschnitt>.py`, im `Profile`
mit Default (leer/None) eingehängt – bestehende Profile bleiben gültig. `profiles/beispiel.yaml`
um ein Beispiel ergänzen.
