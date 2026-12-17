# Sellspecht (working title)

[![CI](https://github.com/r1marcus/sellspecht/actions/workflows/ci.yml/badge.svg)](https://github.com/r1marcus/sellspecht/actions/workflows/ci.yml)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-blue.svg)](LICENSE)

[Deutsch](README.md) · **English**

**Open-source B2B lead pipeline for the German market.** Sellspecht finds companies that fit your offer,
reads their website and legal notice (Impressum), detects triggers such as job ads, news or layoffs,
and scores every company transparently: does it fit, and is there a reason to talk right now?
Later stages will contact decision makers via LinkedIn and email. Only what you approve is ever sent.

> Status: version 0.1.0, early development. Finding, scoring and contact discovery are tested in production;
> email outreach (draft → QC → human approval → send) against a test mail server. LinkedIn, replies and the
> dashboard are experimental. The documentation is primarily in German.

## What is different

- **Scoring as an auditable profile, not a prompt.** Code computes the points from a YAML profile;
  the language model only classifies and must justify each classification.
- **Two axes.** *Fit* (does the company match) and *trigger* (does it have a reason right now: signals
  with evidence URLs that lose weight over time).
- **Germany first.** The Impressum yields managing directors, register entry and location.
- **Runs locally.** SQLite and a local SearXNG search. The language model is your own Claude
  subscription (Claude Code CLI) or any OpenAI-compatible endpoint, including local models.

## Start in 2 minutes with Claude Code, Codex or OpenCode

```bash
git clone https://github.com/r1marcus/sellspecht.git && cd sellspecht
claude          # or: codex, opencode, cursor …
```

Then say: **"Set up Sellspecht for me."** (in Claude Code also `/einrichten`). The agent follows
[AGENTS.md](AGENTS.md) (German): checks the state, installs everything, asks which web search to use,
drafts your scoring profile from your website and runs the first cycle.

## Quick start

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), Docker (for local search) and a language model.

```bash
uv sync && uv run sellspecht setup     # creates .env and profiles/mein-profil.yaml
docker compose up -d                # local search on 127.0.0.1:8888
uv run sellspecht doctor               # checks profile, database, search, model
uv run sellspecht discover             # find companies via the profile's search queries
uv run sellspecht run --once           # one cycle: read website + Impressum, collect signals, score
uv run sellspecht export firmen.csv --min-priority 50
```

Alternatively open the repo in an AI coding agent and ask it to set things up; it follows [AGENTS.md](AGENTS.md).
Settings: environment variables prefixed `SELLSPECHT_` (see [.env.example](.env.example)).

## FAQ

**Cost?** The software is free. It uses your own Claude subscription, so there are no extra API costs
for Sellspecht. With an OpenAI-compatible endpoint, that provider's costs apply.

**Privacy?** Everything runs locally; the project operates no server that receives your data. Website
text is sent to the language model you choose; with a local model it stays on your machine. GDPR
responsibilities remain yours.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md) (German) and [CHANGELOG.md](CHANGELOG.md).

## Support / setup by Rüb Studio

Sellspecht is free to use. Rüb Studio (Rueb Holding UG) offers commercial setup and support on request.

## Acknowledgements

Architecture ideas inspired by Sellbird (github.com/ethanplusai/sellbird).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), [SECURITY.md](SECURITY.md).

## Disclaimer

You operate Sellspecht at your own risk. You are responsible for complying with LinkedIn's terms of
service, German unfair-competition law (UWG § 7, unsolicited marketing emails) and GDPR. The software
is provided without warranty (see [LICENSE](LICENSE)).

## License

AGPL-3.0-or-later. Contributions require agreement to the [CLA](CLA.md).
© 2026 Rueb Holding UG (haftungsbeschränkt)
