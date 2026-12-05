# Changelog

`main` is released continuously: every merged pull request is deployed, and the deployed version is its git
commit. Changes are listed here by date, newest first. Fixed vulnerabilities go under **Security**, with their
CVE or advisory ID. The Claude plugin has its own changelog with SemVer versions:
[plugins/pomodoro/CHANGELOG.md](plugins/pomodoro/CHANGELOG.md).

## 2026-12-05

### Added

- [docs/career-plan.md](docs/career-plan.md): the plan for Career, a tracker for every kind of application
  (jobs, internships, PhD positions, degree programmes, scholarships) with an AI career assistant that runs
  in the user's own Claude, not on the server. Nothing is built yet.

## 2026-12-03

### Security

- Redirect targets are built on a fixed `/`, so a link can never send people to another site (hardening; no
  known way around the earlier check). Error replies from quick edits show only their user-facing message.
- Test tooling: pytest 9.0.3 (PYSEC-2026-1845, temporary-folder handling; not part of the running site).
  `pip-audit` now checks the development dependencies too.
- The secret scan runs the gitleaks CLI over every commit (the GitHub action skipped a repository's first push).
- `SECURITY.md` links the private report form directly.

### Changed

- Every merge to `main` deploys production; staging is optional and deployed by hand. Images are built in
  GitHub, pushed to the environment's own registry and deployed by digest; Workload Identity binds the deploy
  account to the GitHub environment (with GitHub's ID-based token subjects).
- Health check at `/health` (Cloud Run answers some paths ending in "z" itself).

## 2026-12-03: first open-source release

- Website, Claude connector, figure renderer and Claude plugin in one repository, MIT licensed.
- Runs locally with `docker compose up` or `make dev`, with dev sign-in (no Google account needed on localhost).
- Every setting comes from the environment; no secrets or personal values in the code.
- Hash-locked dependencies; CI with unit, browser, renderer and plugin tests (NVIDIA SkillSpector), CodeQL,
  gitleaks, pip-audit, npm audit, bandit, Docker builds and a setup from zero; deploys to Cloud Run through
  Workload Identity Federation.
- `get_overview` returns the signed-in account's email.
- Maths: TeX spacing for operators (±, ∖) and function names (sin θ, det A), limits under lim/max in display maths.
- Save as PDF keeps real, searchable text (static print fonts, bundled STIX Two Math).
- Timer: a quick focus is one round of the length picked; the clock never shows a stale time on Today.
- Note editor: Write/Preview above the editor, progress while figures are drawn.
- Topics and other records: "Add and add another".
