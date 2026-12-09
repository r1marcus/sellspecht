---
name: tagesgeschaeft
description: Täglicher Umgang mit Sellspecht – Stand, beste neue Firmen, Ansprechpartner, wartende Freigaben, Sperrliste. Nutzen bei „was gibt's Neues“, „zeig mir die besten Firmen“, „wer ist Ansprechpartner bei …“.
---

# Tagesgeschäft

- Stand: `uv run sellspecht status` (rote Läufe ehrlich nennen) und `uv run sellspecht doctor --json`
  (Zahlen, `zur_freigabe`).
- Beste Firmen: `uv run sellspecht export /tmp/sellspecht-top.csv --min-priority 50`, Top 10 mit
  Fit, Anlass, Signalen (mit Beleg-Link) und Ansprechpartnern zeigen.
- Ansprechpartner: `uv run sellspecht people <domain>`.
- Freigaben: Anzahl nennen und erklären, dass die Person sie selbst mit `uv run sellspecht review`
  durchgeht (E-Mail-Chargen: `uv run sellspecht approve --all-email`). Du gibst nie frei.
- „Nie anschreiben“: Sperrliste über Dashboard (`uv run sellspecht dashboard`) oder MCP-Werkzeug (nur wenn schreibende
  Werkzeuge per Token freigeschaltet sind) `add_suppression`.
- Ergebnis für Excel: `uv run sellspecht export firmen.csv` (Semikolon, UTF-8).
