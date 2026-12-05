# Changelog

`main` is released continuously: every merged pull request is deployed, and the deployed version is its git
commit. Changes are listed here by date, newest first. Fixed vulnerabilities go under **Security**, with their
CVE or advisory ID. The Claude plugin has its own changelog with SemVer versions:
[plugins/pomodoro/CHANGELOG.md](plugins/pomodoro/CHANGELOG.md).

## 2026-12-05

### Added

- **Career, part one: your background and what you're aiming for.** A career profile shaped like a CV — named
  sections holding degrees, jobs, projects, skills, languages, publications and the rest, each entry with its
  dates, bullet points, a note on what backs it, and whether it may go on a CV at all. One to three *career
  tracks*, each with its own preferences (roles, places, start dates, pay, languages, work permit). New pages
  under **Career**, new connector tools, and a `career-setup` skill so Claude can build the profile from an old
  CV or a LinkedIn export instead of you typing it in.
- **Applications.** One status pipeline (saved → preparing → applied → in_review → assessment → interview →
  offer, then accepted/rejected/withdrawn/expired) for jobs, internships, working-student roles, PhD positions,
  degree programmes, scholarships and fellowships. The *Applications* board shows active ones by status, with
  closed ones muted and collapsed below; each one has its full status history, contacts (a recruiter, hiring
  manager, supervisor, admissions office, referee), and a deadline that shows up alongside your other
  deadlines everywhere they do. New connector tools (`list_applications`, `get_application`,
  `save_applications`, `save_application_contacts`), and `career-setup` now covers them too.
- **You decide what Claude reads for career work.** Five switches — courses and grades, topics, notes, projects
  and papers, the work log — all off until you turn them on, under *Career → Sharing*. The page is honest about
  what they are: they scope what the career tools hand over, not a wall around your study data.
- [docs/career-plan.md](docs/career-plan.md): the plan the whole feature is built from — data model, connector
  tools, skills, import adapters, reuse decisions with their licences, and the phases.

### Changed

- Storage is measured in one query instead of one per table. It was already measured twice on every save that
  adds text, and the career tables roughly double the number of tables involved; the single query keeps that
  cost flat. Tables that will hold a blob (a sent PDF, an imported raw record) now report their own byte count
  rather than having the blob cast to text.

- A regression test locks in the 4 MB request body limit on `/mcp` (checked against both a declared
  `Content-Length` and the bytes actually streamed), so an upgrade of the MCP SDK can't silently drop it. The
  limit itself already existed in the pinned SDK; nothing in the app changed.
- `make` now defaults to, and checks for, Python 3.13 — the version `requirements*.txt` are hash-locked
  against. A wrong interpreter now fails fast with a clear message instead of a confusing `pip install` error.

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
