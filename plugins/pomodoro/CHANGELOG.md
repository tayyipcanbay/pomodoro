# Changelog

## 1.4.0 — 2026-12-05

- New skill **career-setup**: builds the career profile from whatever the user already has (an old CV, a
  LinkedIn export, a list of projects), agrees the one to three directions they are applying in, and settles
  the preferences per track. It carries the two rules the rest of the career work is built on: only what the
  user actually said, and Claude prepares while the user sends.
- Covers the new connector tools `get_career_overview`, `get_career_profile`, `get_career_context`,
  `save_career_profile`, `save_career_sections`, `save_career_entries` and `save_career_tracks`.
- `work_permit` is always asked for, never inferred.

## 1.3.0 — 2026-12-03

- The plugin now lives in the main Pomodoro repository (`tayyipcanbay/pomodoro`) next to the website and the
  connector, and every change is checked in CI (Agent Skills format, connector tool names and arguments,
  NVIDIA SkillSpector).
- study-setup: checks which account the connector is signed in to (`get_overview` now returns its email) before
  saving anything.
- Figure syntax is described as "a `tikz` code block"; the exact syntax comes from the connector's instructions.

## 1.2.0

- Figures in notes (TikZ / pgfplots), drawn by the website.
