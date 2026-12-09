---
name: einrichten
description: Sellspecht von null einrichten – Voraussetzungen, Installation, Websuche wählen, Profil erarbeiten, erster Lauf. Nutzen, wenn jemand Sellspecht neu einrichten will oder `doctor --json` zeigt, dass etwas fehlt.
---

# Sellspecht einrichten

1. Stand still prüfen: `uv run sellspecht doctor --json` (fehlt uv oder .venv: AGENTS.md Schritt 1–2).
2. Mit `next_step` aus der Ausgabe weitermachen und die Schritte aus **AGENTS.md → Einrichtung** der
   Reihe nach abarbeiten. Schon Erledigtes überspringen.
3. Bei der Websuche (Schritt 2b) die zwei bezahlten Varianten mit Preisen vorschlagen und fragen;
   wer nichts zahlen will, bekommt die kostenlose lokale Suche mit ehrlichem Hinweis.
4. Beim Profil (Schritt 3) mit `sellspecht train <website>` starten, dann in Klartext durchgehen –
   eine Frage nach der anderen.
5. Nach jedem Schritt `uv run sellspecht doctor` – erst weiter, wenn die Zeile grün ist.
6. Zum Schluss: erster Lauf (Schritt 4), die besten 5 Firmen mit Begründung zeigen, fragen ob sie passen.

Nie senden, nie freigeben, nichts überschreiben, keine Secrets anzeigen (Regeln in AGENTS.md).
