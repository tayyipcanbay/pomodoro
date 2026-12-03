# Security model

Pomodoro's source is public, so its security can't depend on anyone not knowing how it works. Everything below
assumes the attacker has read this repository. What protects a deployment is its **secrets** (kept only in its
environment) and the checks described here, each with a test.

Report problems privately: [SECURITY.md](../SECURITY.md).

## What we protect

- Each user's study data: notes, courses, sessions, log, projects, and their profile.
- Their accounts: Google sign-in, sessions, and the access they gave Claude.
- The server's secrets (`SECRET_KEY`, database password, Google client secret, renderer token) and its bill.

## Who might attack, and how

| Attacker | Can | Defences |
|---|---|---|
| Anyone on the internet | Reach every public URL, read this code, register OAuth clients | No secrets in the code; invite-only sign-up; strict input checks; rate limits; the renderer needs a token |
| A signed-in user | Send any input to every form, API and connector tool | Every query is scoped to the signed-in user, and the database refuses links across users |
| A malicious web page | Make the user's browser send requests | CSRF tokens, `SameSite=Lax` cookies, strict CSP, no framing |
| A malicious note, PDF or web page that Claude reads | Put instructions into Claude's context | Tools work only on the user's own data; deleting asks the user first; server instructions tell Claude that user text is data, not instructions |
| Someone who changes a dependency | Ship altered packages | Hash-locked Python packages, `npm ci` with integrity hashes and no install scripts, pinned GitHub Actions, Dependabot, audits |

## Defences, by area

### Sign-in and sessions (`app/auth.py`)

- Google OpenID Connect only; no passwords are stored. The ID token's signature, `state` and `nonce` are checked
  (Authlib), and the email must be verified. Accounts are tied to Google's stable `sub`, not the email.
- New accounts need an invite code: 16 characters from a 31-letter alphabet (about 79 bits), single use (atomic
  update), expiring, stored only as a SHA-256 hash, 10 wrong tries per 15 minutes per account and per IP.
- Session cookie: signed with `SECRET_KEY` (32+ characters, checked at start), `__Host-` prefix, `Secure`,
  `HttpOnly`, `SameSite=Lax`, 30 days. A per-user `session_epoch` signs a user out everywhere when bumped.
- After sign-in, redirects go only to same-site paths (`safe_next` rejects `//host`, backslashes, control
  characters). Sign-in starts a fresh session (no session fixation).
- **Dev sign-in** (`DEV_LOGIN=1`) signs in as any email without Google. The app refuses to start with it unless
  `PUBLIC_URL` is `http://localhost`/`127.0.0.1` and `SECURE_COOKIES=0`, so it can't be on for a site others reach.

### The website

- CSRF token on every form and every state-changing `/api` call (Flask-WTF).
- Content-Security-Policy: `default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none';
  base-uri 'none'; frame-ancestors 'none'` and `form-action 'self'`. No inline scripts or styles exist.
  Also `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`, HSTS on https,
  `Cache-Control: no-store` on private pages.
- Notes: Markdown is rendered on the server with raw HTML escaped, every formula converted and sanitized on its
  own, `javascript:` and other unsafe link schemes refused, and the whole result passed through an allow-list
  sanitizer (nh3). Very large or numerous formulas fall back to plain code, so one note can't tie up the server.
- Figures are shown only through `<img>` (where SVG can't run scripts) and served with
  `Content-Security-Policy: default-src 'none'; sandbox`.
- Request bodies are limited to 1 MB; each user's note storage is limited by plan.

### Data isolation (`app/models.py`, `app/services/`)

- Every user-owned row has `user_id`; every service function filters by the signed-in user (`owned()` raises
  "not found" for anyone else's id, so ids can't be probed).
- Links between rows use composite foreign keys `(user_id, id)`: even a bug in the code can't make the database
  store a link from one user's row to another's. `tests/test_schema.py` checks this at the database level.
- Deleting an account deletes every row the user owns (`ON DELETE CASCADE`) and their connector access.

### Claude connector (`app/oauth.py`, `app/mcp_server.py`)

- OAuth 2.1 authorization server with PKCE S256 required. Dynamic client registration accepts only Claude's
  callbacks (`https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback`) or a loopback
  `http://localhost|127.0.0.1:<port>/callback` (Claude Code), so an authorization code can't be sent anywhere else.
- The consent page shows where the user will be sent, needs CSRF, and can't be framed.
- Codes: single use, bound to client, redirect URI, user and PKCE challenge, 5 minutes. Access tokens: 1 hour;
  refresh tokens: 30 days, rotated on every use, and a rotated token used again (after a 60 s grace) revokes the
  connection. Only SHA-256 hashes of codes and tokens are stored.
- `/mcp` checks the `Host` header (DNS-rebinding protection) and the `Origin`, and accepts only tokens from this
  server. Each tool call loads the user behind the token and works only on their data, through the same services
  as the website. Errors are turned into short messages; internals are logged, not returned.
- Users see and revoke connections under *Settings → Connected apps*.
- The tool descriptions and server instructions are scanned by SkillSpector for tool poisoning and prompt
  injection patterns on every change (`scripts/check_skills.py`).

### Claude plugin (`plugins/pomodoro`)

- Contains no code: a manifest with the connector's address and five Markdown skills.
- Every change is checked: Agent Skills format, every tool a skill mentions exists with the arguments it uses,
  and NVIDIA SkillSpector (static analysis: prompt injection, exfiltration, hidden instructions, Unicode tricks,
  YARA rules). The CI gate fails on any finding of medium severity or above, or anything short of full coverage.
- The skills tell Claude to ask before deleting, never to tick the user's goals, and (study-setup) to check which
  account the connector is signed in to before saving.

### Figure renderer (`renderer/`)

- Only the web app may call it: a shared token, compared in constant time; without it every request is 401.
- TeX runs as WebAssembly in a separate worker process with an in-memory file system and no network. A figure
  has 20 s; then the worker is killed. One figure at a time per instance, a short queue, then "busy".
- Input limited to 20,000 characters and 100 KB per request. The SVG output is rebuilt with an allow-list:
  no scripts, no event handlers, no links, no embedded HTML; text is turned into outlines.
- The web app stores each figure once by a hash of its source, caches TeX errors so a broken figure isn't
  rendered again and again, and limits new figures per user per day.

### Secrets and configuration

- Nothing secret is in the repository. `.env`, `env.yaml` and key files are git-ignored; `scripts/check_secrets.py`
  and gitleaks (whole history, in CI) look for anything that slips through.
- Every setting has a safe default or the app refuses to start: missing secrets, a short `SECRET_KEY`, http with
  secure cookies, dev sign-in on a non-local address, an out-of-range `PROXY_HOPS`.
- The tests refuse to run against a database whose name doesn't contain `test`, because they drop every table.

### Supply chain and CI

- Python packages are locked with hashes (`requirements*.txt`, generated by `make lock`); the Docker image installs
  with `--require-hashes`. The renderer uses `npm ci` (integrity hashes) with install scripts disabled.
- Docker images run as a non-root user with read-only code; Compose also runs them read-only with no capabilities.
- GitHub Actions are pinned to commit SHAs, workflows default to read-only permissions, checkouts don't keep
  credentials, and deploys use Workload Identity Federation limited to this repository (no stored keys).
- CI runs CodeQL (Python, JavaScript, Actions), bandit, pip-audit, npm audit, gitleaks, dependency review on
  pull requests, and OpenSSF Scorecard; Dependabot proposes updates weekly.

## Known limits

- **Rate limits are per process.** Invite-code tries and OAuth client registrations are counted in memory, so
  several instances each allow their own share. Fine for one or two instances; behind many, add limits at your
  proxy or load balancer.
- **Client registration can be filled up.** Anyone may register OAuth clients (that is how Claude connects), up
  to 20 per IP per hour and 2,000 in total; unused ones are removed after a day. A large botnet could keep the
  table full and block new connections for a while. Existing connections keep working.
- **Figures are shared by content.** A figure is stored once and served to any signed-in user who asks for its
  hash. The hash is of the figure's full source, so this only confirms that someone drew a figure you already
  have the exact source of.
- **Admins** see every account's email, plan and storage use (not their content). Whoever runs the database
  sees everything; encryption at rest is up to the database provider.
- **Claude reads what users give it.** A note or document with hidden instructions could try to steer Claude.
  The connector limits the damage to the user's own Pomodoro data, and deleting asks the user, but Claude's
  own judgement and the user's review remain part of the defence.
- **Docker base images** are pinned by tag, not digest; Dependabot keeps them current.
