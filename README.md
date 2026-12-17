# Sellspecht

[![CI](https://github.com/r1marcus/sellspecht/actions/workflows/ci.yml/badge.svg)](https://github.com/r1marcus/sellspecht/actions/workflows/ci.yml)
[![Lizenz: AGPL-3.0-or-later](https://img.shields.io/badge/Lizenz-AGPL--3.0--or--later-blue.svg)](LICENSE)

**Deutsch** · [English](README.en.md)

**Deutsche Open-Source-Pipeline für B2B-Akquise:** Sellspecht findet Firmen, die zu deinem Angebot passen,
liest ihre Website und ihr Impressum, erkennt Anlässe wie Stellenanzeigen, News oder Stellenabbau
und bewertet jede Firma nachvollziehbar: Passt sie? Gibt es gerade einen Grund für ein Gespräch?
Später spricht es die Entscheider per LinkedIn und E-Mail an. Gesendet wird nur, was du freigibst.

> Status: Version 0.1.0, frühe Entwicklung. Finden, Bewerten und Entscheider-Suche sind im Echtbetrieb geprüft,
> der E-Mail-Weg (Entwurf → Prüfung → Freigabe → Versand) gegen einen Test-Mailserver. LinkedIn, Antworten
> und Dashboard sind gebaut, aber noch experimentell (siehe [Roadmap](docs/ROADMAP.md)).
> Feedback: in Claude Code `/feedback` eintippen oder ein [Issue](https://github.com/r1marcus/sellspecht/issues) öffnen.

## Was es anders macht

- **Bewertung als prüfbares Profil statt Prompt.** Die Punkte rechnet Code aus einem YAML-Profil.
  Das Sprachmodell ordnet nur ein und muss jede Einordnung belegen.
- **Zwei Achsen.** *Fit* sagt, ob die Firma passt. *Anlass* sagt, ob sie gerade einen Grund hat:
  Signale mit Beleg-URL, die mit der Zeit an Gewicht verlieren.
- **Deutschland zuerst.** Das Impressum liefert Geschäftsführer, Handelsregister und Sitz.
  Sie-Form, Herr/Frau Nachname.
- **Läuft bei dir.** SQLite und lokale Suche (SearXNG). Als Sprachmodell dient dein Claude-Abo
  oder ein beliebiger OpenAI-kompatibler Endpunkt, auch ein lokales Modell.

## Architektur

```mermaid
flowchart TD
    Quellen["Quellen: SearXNG, CSV"] --> DB[("SQLite / Postgres")]
    subgraph Daemon["Daemon: Prioritätsleiter, alle 15 Minuten"]
        direction TB
        A1["bewerten (50)"] --> A2["Signale sammeln (60)"] --> A3["anreichern (70)"] --> A4["nachsuchen (90)"]
    end
    DB <--> Daemon
    Daemon --> Fit["Fit: passt die Firma?"]
    Daemon --> Anlass["Anlass: gibt es gerade einen Grund?"]
    Fit --> Prio["Priorität = Fit × Anlass"]
    Anlass --> Prio
    Plugins["Plugins: sellspecht/&lt;paket&gt;/register.py"] -. Aktionen und Befehle .-> Daemon
    Prio --> Export["CSV-Export / spätere Kanäle"]
```

Weiter oben auf der Leiter stehen später Senden (10), Antworten prüfen (15), Qualitätsprüfung (20),
Schreiben (25), Entscheider finden (40) und E-Mail-Prüfung (45). Erweiterungen hängen sich über
`register.py` ein, siehe [CONTRIBUTING.md](CONTRIBUTING.md) und [docs/design/vertraege.md](docs/design/vertraege.md).

## In 2 Minuten starten: mit Claude Code, Codex oder OpenCode

```bash
git clone https://github.com/r1marcus/sellspecht.git && cd sellspecht
claude          # oder: codex, opencode, cursor …
```

Dann schreiben: **„Richte Sellspecht für mich ein.“** (in Claude Code auch `/einrichten`)

Der Agent folgt [AGENTS.md](AGENTS.md): prüft den Stand, installiert alles, fragt nach der
Websuche, erarbeitet mit dir dein Profil aus deiner Website und macht den ersten Lauf. Danach reicht
„Was gibt's Neues?“ (`/tagesgeschaeft`). Alles läuft lokal: SQLite-Datei, dein Claude-Abo als
Sprachmodell, Websuche über Serper/Brave oder kostenlos per SearXNG.

Von Hand:
```bash
uv sync && uv run sellspecht setup     # .env + profiles/mein-profil.yaml anlegen
uv run sellspecht train https://deine-firma.de --out profiles/entwurf.yaml   # Profil-Entwurf
uv run sellspecht doctor               # prüft Profil, Datenbank, Suche, Sprachmodell
```

## Schnellstart

Du brauchst:
- Python 3.12 und [uv](https://docs.astral.sh/uv/)
- eine **SearXNG-Instanz** mit aktiviertem JSON-Format (`search.formats: [html, json]`),
  z. B. per Docker auf `127.0.0.1:8888`
- ein **Sprachmodell**: die angemeldete [Claude Code CLI](https://claude.com/claude-code), die über dein
  Abo läuft, oder einen OpenAI-kompatiblen Endpunkt, z. B. Ollama oder LiteLLM

```bash
uv sync
cp profiles/beispiel.yaml profiles/mein-profil.yaml   # an dein Angebot anpassen
export SELLSPECHT_PROFILE_PATH=profiles/mein-profil.yaml
uv run sellspecht init

uv run sellspecht import-csv messe-aussteller.csv      # eigene Liste …
uv run sellspecht discover                              # … oder über die Suchanfragen im Profil finden

uv run sellspecht run --once      # einen Zyklus: Website + Impressum lesen, Signale sammeln, bewerten
uv run sellspecht status          # was lief, was ist rot, wie groß ist der Vorrat
uv run sellspecht export firmen.csv --min-priority 50
```

`uv run sellspecht run` ohne `--once` startet den Daemon. Er arbeitet alle 15 Minuten die
Prioritätsleiter ab: bewerten → Signale sammeln → anreichern → nachsuchen. Nachgesucht wird
nur, wenn der Vorrat an passenden Firmen knapp wird.

**Lokales Modell statt Claude:**
```bash
export SELLSPECHT_LLM=openai SELLSPECHT_OPENAI_BASE_URL=http://localhost:11434/v1 SELLSPECHT_LLM_MODEL=qwen3:32b
```

Alle Einstellungen laufen über Umgebungsvariablen mit dem Präfix `SELLSPECHT_` oder eine `.env`-Datei
(siehe `src/sellspecht/config.py`).

## Roadmap

Was fertig ist und was als Nächstes kommt, steht in [docs/ROADMAP.md](docs/ROADMAP.md).
Änderungen je Version: [CHANGELOG.md](CHANGELOG.md).

## FAQ

**Was kostet der Betrieb?**
Die Software ist kostenlos. Als Sprachmodell läuft sie über dein eigenes Claude-Abo (angemeldete Claude Code CLI),
es entstehen also keine zusätzlichen API-Kosten für Sellspecht. Alternativ nutzt du einen
OpenAI-kompatiblen Endpunkt, auch ein lokales Modell. Dann gelten die Kosten dieses Anbieters beziehungsweise deiner Hardware.

**Wie steht es um den Datenschutz?**
Alles läuft lokal bei dir: SQLite-Datei, Suchmaschine im Docker-Container, Auswertung auf deinem Rechner.
Es gibt keinen Server des Projekts, an den Daten gehen. Zu beachten: Texte aus Websites gehen für die
Einordnung an das von dir gewählte Sprachmodell (Claude-Abo oder dein Endpunkt). Mit einem lokalen
Modell bleibt auch das auf deinem Gerät. Die DSGVO-Pflichten als Verantwortlicher bleiben bei dir (siehe Haftungshinweis).

**Wird automatisch etwas gesendet?**
Nein. Gesendet wird nur, was du freigibst. Die Versandkanäle folgen in späteren Stufen.

## Unterstützung / Einrichtung durch Rüb Studio

Sellspecht ist frei nutzbar. Wer Hilfe möchte, kann bei Rüb Studio (Rueb Holding UG) die Einrichtung
und Betreuung beauftragen: Profil erarbeiten, Installation, Abnahme und laufende Betreuung. Kontakt über die
[ruebstudio.de](https://ruebstudio.de).

## Danksagung

Architektur-Ideen inspiriert von Sellbird (github.com/ethanplusai/sellbird).

## Mitwirken

Siehe [CONTRIBUTING.md](CONTRIBUTING.md), [Verhaltenskodex](CODE_OF_CONDUCT.md) und [SECURITY.md](SECURITY.md).

## Haftungshinweis

Du betreibst Sellspecht **auf eigene Verantwortung**. Insbesondere bist du selbst dafür verantwortlich,

- die **Nutzungsbedingungen von LinkedIn** und anderen Plattformen einzuhalten. Die
  Browser-Automatisierung kann gegen diese Bedingungen verstoßen und zur Sperrung deines Kontos führen.
- beim Versand von E-Mails das **Gesetz gegen den unlauteren Wettbewerb (UWG, insbesondere § 7)**
  einzuhalten. Unaufgeforderte Werbe-E-Mails sind in Deutschland ohne Einwilligung grundsätzlich unzulässig.
- personenbezogene Daten nach der **DSGVO** zu verarbeiten: Rechtsgrundlage, Informationspflichten,
  Löschung.

Die Software wird ohne jede Gewährleistung bereitgestellt (siehe LICENSE).

## Lizenz

AGPL-3.0-or-later. Beiträge erfordern die Zustimmung zur [CLA](CLA.md).
© 2026 Rueb Holding UG (haftungsbeschränkt)
