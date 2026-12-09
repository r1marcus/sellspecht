# Fehlerbehebung

Zuerst immer: `uv run sellspecht doctor` und `uv run sellspecht status`.

| Meldung | Ursache | Lösung |
|---|---|---|
| `✗ Suche … nicht erreichbar` | lokale Suche läuft nicht | `docker compose up -d`; läuft Docker Desktop? `docker compose logs searxng` |
| `Suche eingeschränkt – gesperrt/gestört: google …` | Suchmaschinen sperren die lokale SearXNG-Instanz | später erneut; besser Serper oder Brave (AGENTS.md Schritt 2b) oder eigene CSV-Liste |
| `SEARXNG_SECRET fehlt` | `.env` fehlt | `uv run sellspecht setup` |
| `SELLSPECHT_SEARCH=serper braucht SELLSPECHT_SEARCH_API_KEY` | Schlüssel fehlt | Schlüssel in `.env` eintragen |
| `Serper: … 401/403` | Schlüssel ungültig oder Guthaben leer | Schlüssel und Guthaben beim Anbieter prüfen |
| `✗ Sprachmodell … claude nicht aufrufbar` | Claude Code fehlt oder ist nicht angemeldet | Claude Code installieren, `claude` einmal starten und anmelden |
| `Flag fehlt … Isolation nicht möglich` | sehr alte Claude-CLI | Claude Code aktualisieren |
| `✗ Profil … <feldpfad>: …` | YAML-Fehler im Profil | Feldpfad ansehen und korrigieren; Vorlage `profiles/beispiel.yaml` |
| `läuft bereits` beim Daemon | zweite Instanz | nur ein `sellspecht run` gleichzeitig |
| viele Firmen `red` mit „zu wenig Text“ | Website rendert nur per JavaScript | übersprungen; nach 7 Tagen neuer Versuch |
| `Wochenquote erreicht` | Schutz gegen zu viele neue Firmen | `discovery.weekly_quota` im Profil erhöhen |
| keine Entwürfe | keine Personen mit E-Mail (`found`) oder LinkedIn-Profil, oder kein `outreach`-Abschnitt | `sellspecht people <domain>`; Profil `outreach` und `personas` prüfen |
| LinkedIn: `Checkpoint/Captcha` | LinkedIn verlangt eine Sicherheitsprüfung | Person meldet sich selbst an: `sellspecht linkedin login`; nie umgehen |
