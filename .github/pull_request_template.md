## What and why

<!-- One or two sentences. Link the issue if there is one. -->

## Checks

- [ ] `make check` passes (or the CI jobs on this pull request do)
- [ ] New behaviour has a test (unit, browser, or tests/skills for the plugin)
- [ ] Users notice it? A line in `CHANGELOG.md` (security fixes under *Security*, with the CVE/advisory ID)
- [ ] No secrets, personal data or real deployment addresses in the diff
- [ ] Database change? A migration in `migrations/versions/` with a working downgrade
- [ ] Skill or connector tool change? `tests/skills` and `scripts/check_skills.py` still pass, and the plugin version is bumped
