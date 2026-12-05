# Pomodoro

[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/17457/badge)](https://www.bestpractices.dev/projects/17457)
[![CI](https://github.com/tayyipcanbay/pomodoro/actions/workflows/ci.yml/badge.svg)](https://github.com/tayyipcanbay/pomodoro/actions/workflows/ci.yml)

A quiet study desk for university students, run together with Claude. You plan and review your studies in
chat; you focus on the website's timer. Courses, topics with spaced review, notes with real maths and figures,
deadlines, research projects and a log all live in one place, so the next conversation already knows where you are.

This repository holds all of it:

| Path | What |
|---|---|
| `app/` | The website (Flask) and the **Claude connector**: an MCP server at `/mcp` with its own OAuth 2.1 server |
| `renderer/` | The **figure renderer**: a small Node service that draws TikZ / pgfplots from notes as SVG |
| `plugins/pomodoro/` | The **Claude plugin**: the connector plus six skills (study setup, study coach, focus sessions, weekly review, research, career setup) |
| `.claude-plugin/` | The plugin marketplace, so Claude can install the plugin straight from this repository |
| `migrations/` | Database schema (Alembic) |
| `tests/` | Unit tests, browser tests (`tests/e2e`) and plugin checks (`tests/skills`) |
| `docs/` | [Self-hosting](docs/self-hosting.md), [deploying to Google Cloud](docs/deploy-gcp.md), [architecture](docs/architecture.md), [security model](docs/security.md) |

**Hosted instance:** [pomodoro.tayyipcanbay.dev](https://pomodoro.tayyipcanbay.dev) (invite-only).
**License:** MIT.

## Run it on your computer

You need **Docker**, or Python 3.13, Node 20+ and PostgreSQL 14+.

**Option A: everything in Docker**

```bash
git clone https://github.com/tayyipcanbay/pomodoro.git && cd pomodoro
make env                          # .env with fresh random secrets (python3.13 scripts/make_env.py without make)
docker compose up --build         # database, figure renderer and the site
```

Open <http://localhost:8080> and click **Dev sign-in**: on your own computer you can sign in as any email,
no Google account needed. Emails in `ADMIN_EMAILS` (in `.env`) become admins.

**Option B: run the code directly** (for working on it)

```bash
make setup                        # Python venv with hash-checked packages, renderer packages
make env                          # .env with fresh random secrets
make db                           # PostgreSQL in Docker on localhost:5432 (or point DATABASE_URL at your own)
make dev                          # the site on http://localhost:8080, reloads when you edit code
make renderer                     # in a second terminal: figures in notes
```

`make help` lists every task. `make seed EMAIL=you@example.com` fills an account with demo data.

## Connect Claude

The connector needs an address Claude can reach over https, so use the hosted instance or your own server
([self-hosting](docs/self-hosting.md)).

- **Plugin (connector and skills):** in Claude, *Customize → Plugins → Add marketplace* → `tayyipcanbay/pomodoro`
  → install **Pomodoro**. In Claude Code: `/plugin marketplace add tayyipcanbay/pomodoro`, then
  `/plugin install pomodoro@tayyipcanbay`.
- **Connector only:** *Settings → Connectors → Add custom connector* → `https://<your site>/mcp`.

The plugin's skills are described in [plugins/pomodoro/README.md](plugins/pomodoro/README.md).

## Tests and checks

```bash
make test           # Python tests (needs `make db`)
make e2e            # browser tests in Chromium: timer, notes, figures
make renderer-test  # the figure renderer with real TeX
make skills         # the Claude plugin: format, connector tools, NVIDIA SkillSpector
make lint security  # ruff, bandit, pip-audit, npm audit, secret scan
make check          # all of the above
```

CI runs the same on every pull request, plus CodeQL, gitleaks, Docker builds and a setup from zero that
follows this README ([.github/workflows](.github/workflows)).

## Security

Pomodoro is built to be safe with its source in the open: no secrets in the code, everything a deployment
needs comes from its environment. [docs/security.md](docs/security.md) describes the threat model and the defences;
[SECURITY.md](SECURITY.md) says how to report a problem privately.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).
