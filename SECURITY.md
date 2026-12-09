# Sicherheitsrichtlinie

## Sicherheitslücke melden

Bitte melde Sicherheitslücken **nicht** als öffentliches Issue, sondern vertraulich über GitHub:

**Reiter „Security“ im Repository → „Report a vulnerability“** (GitHub Private Vulnerability Reporting,
`https://github.com/r1marcus/sellspecht/security/advisories/new`).

Bitte beschreibe die Lücke, betroffene Version, Schritte zum Nachstellen und mögliche Auswirkungen.
Poste keine echten Zugangsdaten oder personenbezogenen Daten.

Wir bestätigen den Eingang so bald wie möglich, melden uns mit einer Einschätzung und veröffentlichen
einen Hinweis, sobald ein Fix verfügbar ist. Bei Meldung in gutem Glauben ergreifen wir keine rechtlichen Schritte.

## Unterstützte Versionen

Solange das Projekt vor 1.0 steht, wird nur die jeweils neueste Version mit Sicherheitskorrekturen versorgt.

## Hinweise zum Betrieb

- `.env` (enthält u. a. `SEARXNG_SECRET` und ggf. API-Schlüssel) nie committen.
- Das Werkzeug liest fremde Websites. Fremdtext wird in Prompts abgegrenzt, ersetzt aber keine eigene Prüfung.

## Security policy (English)

Report vulnerabilities privately via GitHub Private Vulnerability Reporting (Security tab, "Report a
vulnerability"). Please do not open public issues for security problems.
