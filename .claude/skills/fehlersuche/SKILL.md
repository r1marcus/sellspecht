---
name: fehlersuche
description: Rote Meldungen von Sellspecht beheben – doctor, status, Daemon, Suche, Sprachmodell, Profil. Nutzen, wenn etwas ✗ zeigt oder „es läuft nicht“.
---

# Fehlersuche

1. `uv run sellspecht doctor` und `uv run sellspecht status` ausführen und die roten Zeilen lesen.
2. Ursache in `docs/fehlerbehebung.md` nachschlagen und beheben; nach jeder Änderung erneut `doctor`.
3. Ehrlich bleiben: Was rot ist, ist rot. Keine Werte aus `.env` anzeigen.
4. Kommst du nicht weiter: genaue Meldung und Schritte für ein Issue zusammenfassen (ohne Secrets und
   ohne echte Firmendaten), siehe `SUPPORT.md`.
