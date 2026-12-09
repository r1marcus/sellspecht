# Roadmap

Ziel: eine deutsche, selbst betriebene Akquise-Pipeline – Firmen finden, nachvollziehbar bewerten,
Entscheider ansprechen, nur mit menschlicher Freigabe.

| Stufe | Inhalt | Stand |
|---|---|---|
| 0 | CLI, Datenbank (SQLite/Postgres), Daemon mit Prioritätsleiter, ehrlicher Status | ✅ im Echtbetrieb geprüft |
| 1a | Finden (Websuche, CSV), Website + Impressum, Signale (Stellen, News), Bewertung Fit × Anlass, Export | ✅ im Echtbetrieb geprüft |
| E | Einfachmodus: `setup`, `doctor`, lokale Suche per Docker, Einrichtung durch KI-Agenten (AGENTS.md) | ✅ im frischen Klon geprüft |
| 1b | Profil aus Website (`train`), Abnahme gegen eigene Urteile (`sample`, `labels`, `eval`), Registerprüfung | ✅ `train` live geprüft, Rest in Tests |
| 2 | Entscheider finden, Personen-Score, E-Mail-Prüfung | ✅ live geprüft (Namen ja; E-Mail/LinkedIn selten gefunden) |
| 3 | LinkedIn-Kanal (experimentell): verbinden, Nachrichten, Antwort-Prüfung vor jedem Senden | 🧪 nur in Tests |
| 4 | Schreiben, Qualitätsprüfung, Freigabe (`review`, `approve`), Senden mit atomarem Claim | 🧪 nur in Tests |
| 5 | Antworten (IMAP), lokales Dashboard, MCP-Server | 🧪 nur in Tests |
| 6 | Lernvorschläge für das Profil (`learn`, nie automatisch angewendet) | 🧪 nur in Tests |

Als Nächstes: Such-APIs als Alternative zu SearXNG, Echtbetrieb von Stufe 3–5, Veröffentlichung.
