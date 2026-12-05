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
  `HttpOnly`, `SameSite=Lax`, 30 days. *Log out* ends the session in that browser; *Settings → Sign out on every
  device* bumps the user's `session_epoch`, which invalidates every session cookie they have.
- After sign-in, redirects go only to same-site paths (`safe_next` rejects `//host`, backslashes, control
  characters). Sign-in starts a fresh session (no session fixation).
- **Dev sign-in** (`DEV_LOGIN=1`) signs in as any email without Google. The app refuses to start with it unless
  `PUBLIC_URL` is `http://localhost`/`127.0.0.1`, `SECURE_COOKIES=0` and `PROXY_HOPS=0`; the sign-in page then
  answers only visitors from loopback, and with the Host check below a DNS-rebinding page can't reach it either.
  Docker Compose sets `DEV_LOGIN_PRIVATE_NETWORKS=1` (you arrive from the bridge address, 172.x) and publishes the
  port on 127.0.0.1 only. With that flag, anyone whose traffic arrives from a private address can sign in, and
  Docker Desktop, rootless port forwarding and some load balancers make internet visitors look private, so never
  publish a dev server's port beyond 127.0.0.1.

### The website

- Only requests for `PUBLIC_URL`'s host (plus `ALLOWED_HOSTS`) are answered; any other `Host` gets 400, which stops
  DNS rebinding and Host header tricks. `/mcp` checks Host and Origin itself.
- CSRF token on every form and every state-changing `/api` call (Flask-WTF). No GET request changes anything.
- Content-Security-Policy: `default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self';
  object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` (the OAuth consent page also
  allows its form to go back to the app being connected). No inline scripts or styles exist.
  Also `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`, HSTS on https,
  `Cache-Control: no-store` on private pages.
- Notes: Markdown is rendered on the server with raw HTML escaped, every formula converted and sanitized on its
  own, `javascript:` and other unsafe link schemes refused, and the whole result passed through an allow-list
  sanitizer (nh3).
- Rendering has limits, so one note can't tie up or fill up the server: at most 3,000 formulas of up to 5,000
  characters are converted (the rest stay plain text); code is highlighted only for a fixed list of languages,
  in blocks up to 6 KB, 300 lines and 300 characters a line, at most 30 KB and 2,000 lines per note, and only
  until a note has spent 1 s highlighting (some highlighters are quadratic; C# is left out for that reason, and
  the tests time every allowed language on long and on many short lines); the rest shows as plain code. A
  hostile note previews in about a second. Rendered notes are cached within a fixed total size.
- Figures are shown only through `<img>` (where SVG can't run scripts) and served with
  `Content-Security-Policy: default-src 'none'; sandbox`.
- Request bodies are limited to 1 MB on the website (the MCP SDK allows 4 MB on `/mcp`). Each account's storage
  is limited by plan: everything the user stores counts (every row of every table they own); notes and log
  entries are checked exactly, other writes are refused once the account is full. One write can overshoot by
  that write's own size (a few MB at most). The timer itself always works; each session holds at most 200
  focus/break periods, and a topic keeps the newest 20,000 characters of weak points.

### Data isolation (`app/models.py`, `app/services/`)

- Every user-owned row has `user_id`; every service function filters by the signed-in user (`owned()` raises
  "not found" for anyone else's id, so ids can't be probed).
- Links between rows use composite foreign keys `(user_id, id)`: even a bug in the code can't make the database
  store a link from one user's row to another's. `tests/test_schema.py` checks this at the database level.
- Deleting an account deletes every row the user owns (`ON DELETE CASCADE`) and their connector access.

### Career data (`app/services/career/`)

Career data is personal data, and some of it is about other people (an application's contacts). It follows the
same rules as everything else — `user_id` on every table, `owned_fk` on every link, covered by the export and
by account deletion, counted against the plan's storage, never written to a log — plus one of its own:

**The career sharing controls decide what the career tools return. They are not a wall around the study data.**
One Claude connection holds one OAuth grant with one scope, so any skill in the same conversation can still
call `get_course` or `get_note` directly, exactly as the study skills do.

What they do prevent: a career skill sweeping grades, notes and the work log into a cover letter or an
evaluation by default. Every category is off until the user turns it on, and only the website turns one on —
the connector's `save_career_profile` takes a model that has no switches on it (`CareerHeaderIn`), so a tool
call has nothing to set. `get_career_context` returns only the permitted categories and names the rest as
switched off, and the career write paths may cite only a category that is on.

What they do not prevent: the user asking Claude for their grades directly, in the same chat, and Claude
answering. That is their own data and their own request. The page says so in those words, so nobody mistakes
a default for a boundary.

A profile entry also carries a visibility: `hidden` never reaches a generated CV, and `ask` only with the
user's explicit OK for that application.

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

- Contains no code: a manifest with the connector's address and six Markdown skills.
- Every change is checked: Agent Skills format, every tool a skill mentions exists with the arguments it uses,
  and NVIDIA SkillSpector (static analysis: prompt injection, exfiltration, hidden instructions, Unicode tricks,
  YARA rules). The CI gate fails on any finding of medium severity or above, or anything short of full coverage.
- The skills tell Claude to ask before deleting, never to tick the user's goals, and (study-setup) to check which
  account the connector is signed in to before saving. The career skills carry two more: never submit an
  application or send anything on the user's behalf, and never invent, round or inflate a fact about them —
  a missing one is asked for.

### Figure renderer (`renderer/`)

- Only the web app may call it: a shared token, compared in constant time; `POST /render` without it is 401
  (only `/health` answers without the token).
- TeX runs as WebAssembly in a separate worker process with an in-memory file system and no network. A figure
  has 20 s; then the worker is killed. One figure at a time per instance, a short queue, then "busy".
- Input limited to 20,000 characters and 100 KB per request. The SVG output is rebuilt with an allow-list:
  no scripts, no event handlers, no links, no embedded HTML; text is turned into outlines.
- The web app stores each figure once by a hash of its source and caches TeX errors, so a broken figure isn't
  rendered again and again (a renderer that is down is not cached). It draws for one user at a time per server
  process and limits new figures per user per day; it gives its database connection back while TeX runs, so slow
  figures can't starve other requests.

### Secrets and configuration

- Nothing secret is in the repository or its history. `.env`, `env.yaml` and key files are git-ignored;
  `scripts/check_secrets.py` and gitleaks (whole history, in CI) look for anything that slips through.
  `make` hands `.env` only to the tasks that run the app (`dev`, `migrate`, `renderer`, `seed`), not to tests or scanners.
- The app refuses to start with missing secrets, a short `SECRET_KEY`, http with secure cookies, dev sign-in on a
  non-local address or behind a proxy, or an out-of-range `PROXY_HOPS`. The local example settings (`make env`)
  turn on dev sign-in, so they are for your own computer only: see [self-hosting](self-hosting.md#on-a-server)
  for a server.
- The tests refuse to run against a database whose name doesn't contain `test`, because they drop every table.

### Supply chain and CI

- Python packages are locked with hashes (`requirements*.txt`, generated by `make lock`); the Docker image installs
  with `--require-hashes`. The renderer uses `npm ci` (integrity hashes) with install scripts disabled.
- Docker images run as a non-root user with read-only code; Compose also runs them read-only with no capabilities.
- GitHub Actions are pinned to commit SHAs, workflows default to read-only permissions, checkouts don't keep
  credentials, and deploys use Workload Identity Federation (no stored keys): one deploy account per GitHub
  environment, which only jobs in that environment can become (production only from `main`, which changes only
  through pull requests whose checks passed). Images
  are built in GitHub, pushed to that environment's own registry and deployed by digest; the deploy accounts
  have no project-wide roles and can't start Cloud Build ([deploy-gcp.md](deploy-gcp.md#4-deploys-from-github-once)).
- CI runs CodeQL (Python, JavaScript, Actions), bandit, pip-audit, npm audit, gitleaks, dependency review on
  pull requests, and OpenSSF Scorecard; Dependabot proposes updates weekly.

## Known limits

- **Rate limits are per process.** Invite-code tries, OAuth client registrations and "one figure drawing per user"
  are counted in memory, so several instances each allow their own share (with N instances, parallel saves can
  draw up to N times the daily figure limit). Fine for one or two instances; behind many, add limits at your
  proxy or load balancer. IPv6 visitors are counted per /64.
- **Client registration can be filled up.** Anyone may register OAuth clients (that is how Claude connects), up
  to 20 per IP (IPv6: per /64) per hour and 2,000 in total; unused ones are removed after a day. Someone with many
  addresses could keep the table full and block new connections for a while. Existing connections keep working.
- **Figures are shared by content.** A figure is stored once and served to any signed-in user who asks for its
  hash. The hash is of the figure's full source, so this only confirms that someone drew a figure you already
  have the exact source of.
- **Admins** see every account's email, plan and storage use (not their content). Whoever runs the database
  sees everything; encryption at rest is up to the database provider.
- **Claude reads what users give it.** A note or document with hidden instructions could try to steer Claude.
  The connector limits the damage to the user's own Pomodoro data, and deleting asks the user, but Claude's
  own judgement and the user's review remain part of the defence.
- **Refresh token reuse** is detected for the token just before the current one; an older stolen refresh token
  simply fails without revoking the connection.
- **Docker base images** are pinned by tag, not digest; Dependabot keeps them current.
- **Storage is measured on every write** by reading the size of the user's rows (about 60 ms at 20 MB). Fine at
  this scale; a stored counter would be the next step for much larger plans.
