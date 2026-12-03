# Contributing

Thanks for helping. Pomodoro is a small project; small, focused pull requests are easiest to review.

## Set up

```bash
make setup env db      # Python venv, renderer packages, .env with random secrets, PostgreSQL in Docker
make dev               # http://localhost:8080 → Dev sign-in
```

No Docker? Point `DATABASE_URL` and `TEST_DATABASE_URL` in your shell at your own PostgreSQL (the test database's
name must contain `test`: the tests drop every table in it).

## Before you open a pull request

```bash
make check             # lint, tests, browser tests, renderer, plugin checks, security scans
```

- **New behaviour needs a test.** Python logic: `tests/`. Something a person does in the browser: `tests/e2e`.
  A skill or connector tool: `tests/skills` (and `scripts/check_skills.py` must stay clean).
- **Database changes:** edit `app/models.py`, then `alembic revision --autogenerate -m "what changed"` (with
  `DATABASE_URL` set), and read the generated file. The tests run every migration down and up again.
- **Dependencies:** add them to `requirements.in` / `requirements-dev.in` and run `make lock` (needs
  [uv](https://docs.astral.sh/uv/)). For the renderer, `npm install` in `renderer/` updates the lock file.
- **Skills:** keep them in the [Agent Skills](https://agentskills.io/) format, mention connector tools in
  backticks (`get_overview`), and bump the plugin version in `plugins/pomodoro/.claude-plugin/plugin.json` with a
  line in its CHANGELOG.
- **Something users notice?** Add a line to [CHANGELOG.md](CHANGELOG.md) under today's date. A fixed
  vulnerability goes under *Security* with its CVE or advisory ID.
- **No secrets, personal data or real deployment addresses** in code, tests or docs. Use `example.com`.

## Style

- Python: ruff (`make lint`); clear names over comments; comments say *why*.
- JavaScript: plain, no build step, no inline scripts (the CSP forbids them). Insert user text with
  `textContent`, never `innerHTML`.
- User-facing text: short, plain sentences.

## Code of conduct

Be kind and assume good intent. See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
