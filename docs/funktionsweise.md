# So funktioniert Sellspecht

**Kurz:** Ein Daemon wacht alle 15 Minuten auf, prüft ohne Sprachmodell, was zu tun ist, und arbeitet
die Prioritätsleiter von oben nach unten ab: Was näher am Ergebnis ist, kommt zuerst.

| Rang | Aktion | Was passiert |
|---|---|---|
| 5 | `check_replies` | Antworten im Postfach erkennen (IMAP); Abmeldung → Sperrliste, Follow-ups stoppen |
| 10 | `send` | Nur freigegebene Nachrichten senden: atomarer Claim, Sperrliste, Versandfenster, Tageslimit |
| 20 | `qc` | Entwürfe prüfen (Anrede, Länge, Platzhalter, verbotene Wörter …) |
| 25 | `write` | Entwürfe schreiben – nur mit belegtem Anlass als Aufhänger |
| 30 | `linkedin_sync` | Verbindungsstatus abgleichen (experimentell) |
| 40 | `find_people` | Entscheider finden: Impressum, Team-Seiten, Websuche – jede Person mit Beleg |
| 45 | `verify_email` | E-Mail: wörtlich gefunden, Muster, MX-Prüfung (kein SMTP-Probing) |
| 50 | `score` | Bewerten: Fit × Anlass |
| 60 | `signals` | Anlässe sammeln: Stellenanzeigen, News – jedes Signal mit wörtlichem Zitat und URL |
| 65 | `register_check` | Registerangaben aus dem Impressum auf Plausibilität prüfen |
| 70 | `enrich` | Website und Impressum lesen (Geschäftsführer, HRB, Sitz) |
| 90 | `discover` | Neue Firmen suchen – nur wenn der Vorrat knapp ist, mit Wochenquote |

Jede Aktion meldet ehrlich `ok`, `skipped` (mit Grund) oder `red` (mit Fehler). Fehlt eine
Voraussetzung (z. B. Suche gesperrt), wird die Aktion übersprungen statt halb ausgeführt.

## Bewertung: Fit und Anlass

- **Fit (0–100):** Das Profil legt Komponenten fest (Branche, Größe, Bedarf, Region …). Das
  Sprachmodell wählt pro Komponente nur eine Zeile aus dem Profil, die Punkte rechnet der Code.
  Abzüge (z. B. „keine Firma“, „insolvent“) und harte Regeln (z. B. außerhalb der Zielregion) kommen dazu.
- **Anlass (0–100):** Signale mit Gewicht, Sicherheit und Halbwertszeit – ein Anlass von vor einem
  Jahr zählt weniger als einer von letzter Woche.
- **Priorität** = Fit × (Sockel + Anteil Anlass). Gute Firmen ohne aktuellen Anlass bleiben sichtbar,
  gute Firmen mit Anlass kommen nach oben.

## Sicherheit

- Fremdtext (Websites, Antworten) steht im Prompt immer in einem Schutzbereich; das Modell soll ihn
  nur als Daten behandeln. Aufrufe der Claude CLI laufen ohne Werkzeuge und ohne Sitzungsspeicher.
- Abrufe fremder Websites nur zu öffentlichen Adressen (Schutz vor internen Zielen, DNS-Rebinding).
- Senden nur nach menschlicher Freigabe (Erstnachrichten und E-Mails immer); das Sprachmodell gibt nie frei.
- Eine Sperrliste (Domain, E-Mail, LinkedIn) gilt für jeden Kanal.

## Erweitern

Jedes Teilpaket `src/sellspecht/<paket>/register.py` kann Aktionen und Befehle anmelden – ohne
Daemon oder CLI anzufassen. Regeln: `docs/design/vertraege.md`.
