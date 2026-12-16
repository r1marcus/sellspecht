---
name: feedback
description: Feedback zu Sellspecht sammeln und an die Entwickler zurückspielen – als GitHub-Issue oder als Datei FEEDBACK.md zum Mailen. Nutzen, wenn die Person sagt „Feedback geben“, „das hat nicht geklappt, meld das“ oder am Ende eines Tests.
---

# Feedback zurückspielen

1. Frag die Person kurz (eine Frage nach der anderen):
   - Was wollten Sie erreichen, und hat es geklappt?
   - Was war unklar, langsam oder falsch? (Beispiele: schlechte Firmen, falsche Bewertung, Fehlermeldung)
   - Was fehlt Ihnen am meisten?
   - Wie zufrieden insgesamt, 1–10?
2. Sammle still die Technik dazu:
   - `uv run sellspecht doctor --json` (nur `ready`, `checks.*.ok`, `search_backend`, `llm`, `counts`, `next_step`)
   - `uv run sellspecht status` (nur die letzten roten Läufe)
   - Betriebssystem, `uv --version`, `git rev-parse --short HEAD`
   - Welcher Agent (Claude Code, Codex, OpenCode …) und welche Schritte aus AGENTS.md gemacht wurden
3. **Niemals mitschicken:** Inhalt von `.env`, API-Schlüssel, Passwörter, Firmen-, Personen- oder
   E-Mail-Daten aus `data/`, das eigene Profil im Wortlaut. Firmen nur anonym beschreiben
   („ein Wörterbuch tauchte als Firma auf“). Zeig der Person den fertigen Text und frag, ob er so raus darf.
4. Schreibe alles nach `FEEDBACK.md` (Abschnitte: Ziel, Was geklappt hat, Probleme, Wünsche, Note, Technik).
5. Zurückspielen – nur nach Zustimmung der Person:
   - Ist `gh` angemeldet (`gh auth status`): `gh issue create -R r1marcus/sellspecht --title "Feedback: <kurz>" --body-file FEEDBACK.md --label feedback`
     (fehlt das Label, ohne `--label` erneut)
   - Sonst: Die Person schickt `FEEDBACK.md` per Mail an ihren Ansprechpartner.
