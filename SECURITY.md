# Security policy

## Reporting a problem

Please **don't open a public issue** for a security problem. Report it privately instead:

- GitHub: [report a vulnerability privately](https://github.com/tayyipcanbay/pomodoro/security/advisories/new)
  (*Security → Report a vulnerability* on this repository), or
- email the maintainer at the address on [their GitHub profile](https://github.com/tayyipcanbay).

Say what you found, how to reproduce it, and what an attacker could do with it. You'll get an answer within a
week. Once it's fixed, we'll credit you in CHANGELOG.md if you like.

Please test against your own copy (see [docs/self-hosting.md](docs/self-hosting.md)), not against other people's
data on the hosted instance, and don't run load tests against it.

## What's in scope

The web app, the Claude connector (`/mcp` and the OAuth server), the figure renderer, the Claude plugin and its
skills, the Docker images and the CI/CD workflows in this repository.

## How it's protected

[docs/security.md](docs/security.md) describes the threat model, the defences and their known limits.

## Supported versions

Fixes go into `main`, which the hosted instance deploys automatically. Self-hosted servers should update to the
latest `main`.
