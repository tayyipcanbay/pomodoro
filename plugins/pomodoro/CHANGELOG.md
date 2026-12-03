# Changelog

## 1.3.0 — 2026-12-03

- The plugin now lives in the main Pomodoro repository (`tayyipcanbay/pomodoro`) next to the website and the
  connector, and every change is checked in CI (Agent Skills format, connector tool names and arguments,
  NVIDIA SkillSpector).
- study-setup: checks which account the connector is signed in to (`get_overview` now returns its email) before
  saving anything.
- Figure syntax is described as "a `tikz` code block"; the exact syntax comes from the connector's instructions.

## 1.2.0

- Figures in notes (TikZ / pgfplots), drawn by the website.
