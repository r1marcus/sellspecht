---
name: profil-schaerfen
description: Bewertung von Sellspecht mit der Person prüfen und das Profil (profiles/*.yaml) verbessern – per Blindprobe, eval und Ausreißer-Analyse. Nutzen bei „die Bewertung passt nicht“, „falsche Firmen oben“ oder vor dem Start der Ansprache.
---

# Profil schärfen

1. Aktuelle Ergebnisse holen: `uv run sellspecht export /tmp/sellspecht-top.csv --min-priority 0`
   und die besten und schlechtesten 5 mit Begründung zeigen.
2. Fragt die Person nach einer gründlichen Prüfung: `uv run sellspecht sample --n 30 --out blind.csv`,
   die Person trägt in der Spalte `urteil` 0–100 oder ja/eher ja/eher nein/nein ein, dann
   `uv run sellspecht labels import blind.csv --source blind` und `uv run sellspecht eval --source blind`.
3. Aus den Ausreißern und Hinweisen konkrete Änderungen ableiten (Punkte einer Zeile, neue Zeile,
   Signalgewicht, Abzug) und **in Klartext** vorschlagen. Erst nach Zustimmung die YAML-Datei ändern.
4. `uv run sellspecht doctor` (Profil gültig?), dann neu bewerten lassen: `uv run sellspecht run --once`.
5. Nach Antworten und Terminen: `uv run sellspecht learn` liefert Vorschläge – auch die nur nach
   Zustimmung übernehmen, nie automatisch.
