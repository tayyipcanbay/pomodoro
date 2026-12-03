# Changelog

The Claude plugin has its own changelog: [plugins/pomodoro/CHANGELOG.md](plugins/pomodoro/CHANGELOG.md).

## Unreleased: first open-source release

- Website, Claude connector, figure renderer and Claude plugin in one repository, MIT licensed.
- Runs locally with `docker compose up` or `make dev`, with dev sign-in (no Google account needed on localhost).
- Every setting comes from the environment; no secrets or personal values in the code.
- Hash-locked dependencies; CI with unit, browser, renderer and plugin tests (NVIDIA SkillSpector), CodeQL,
  gitleaks, pip-audit, npm audit, bandit, Docker builds and a setup from zero; deploys to Cloud Run (staging and
  production) through Workload Identity Federation.
- `get_overview` returns the signed-in account's email.
- Maths: TeX spacing for operators (±, ∖) and function names (sin θ, det A), limits under lim/max in display maths.
- Save as PDF keeps real, searchable text (static print fonts, bundled STIX Two Math).
- Timer: a quick focus is one round of the length picked; the clock never shows a stale time on Today.
- Note editor: Write/Preview above the editor, progress while figures are drawn.
- Topics and other records: "Add and add another".
