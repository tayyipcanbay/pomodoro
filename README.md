# Pomodoro

Study sessions planned with Claude, run on the web. Invite-only, sign in with Google.

- **Web app:** Flask, in Docker on **Google Cloud Run** (`europe-west1`, Belgium). One uvicorn process serves
  the website and the **Claude connector** (MCP at `/mcp`).
- **Database:** **Neon Postgres** (Frankfurt), schema managed by Alembic.
- **Login:** Google only. New accounts need a single-use invite code; emails in `ADMIN_EMAILS` don't.

Done: login, invites, admin page (phase 1); database for study + research, Today timer, Study, Research and Log
pages (phase 2); Claude connector with its own OAuth server (phase 3). Next: importing Notion data, community skills.

## Project layout

| Path | What |
|---|---|
| `app/__init__.py` | `create_app()`: settings from env, security headers, cookie settings |
| `app/auth.py` | Google sign-in, invite step (`/join`), logout, `login_required` |
| `app/invites.py` | Invite codes: generate, hash, redeem atomically |
| `app/admin.py` | `/admin/invites` (admins only, 404 for everyone else) |
| `app/models.py` | All tables (account, study, research, shared). Change them, then make a migration (below) |
| `app/services/` | All reading and writing of user data. The website and the Claude connector both use it |
| `app/api.py` | JSON API for the timer page (`/api/…`) |
| `app/render.py` | Note Markdown → safe HTML (maths, code, solutions, figure slots) |
| `app/figures.py` | Figures in notes: draws ```` ```tikz ```` blocks via the renderer, caches them, daily limit, pruning |
| `renderer/` | The figure renderer: a small Node service (TikZ → SVG), deployed as its own Cloud Run service |
| `app/oauth.py` | OAuth 2.1 server for the connector: discovery, registration, consent, tokens, Connected apps |
| `app/mcp_server.py` | The MCP server: 27 tools on top of `app/services/` |
| `app/asgi.py` | One ASGI app: `/mcp` → MCP server, everything else → Flask |
| `app/views.py` + `templates/` | Pages: Today, Study, Research, Log, Settings |
| `scripts/seed_demo.py` | Demo data for local testing only. Never run it against the real database |
| `app/migrate.py` | `python -m app.migrate`: runs at container start |
| `migrations/` | Alembic migrations |
| `tests/` | `pytest` against a real Postgres |

## Security in short

- No passwords are stored. Google proves who you are; the app requires a **verified** email.
- Invite codes: 16 random characters, shown once, only a SHA-256 hash is stored. Single-use
  (atomic update, so two people can't both use one), expire after 1–60 days,
  10 wrong tries per 15 min per account and per IP.
- Session cookie: signed, `__Host-` prefix, `Secure`, `HttpOnly`, `SameSite=Lax`, 30 days.
  `session_epoch` on a user logs them out everywhere when bumped.
- Every form has a CSRF token. Strict CSP (no inline scripts), `frame-ancestors 'none'`, HSTS, `no-store` on private pages.
- Redirect after login only to same-site paths. Admin pages return 404 to non-admins.
- Every row has a `user_id`, and links between rows use composite keys `(user_id, x_id)`, so the database
  itself refuses a link to someone else's data. Every service function filters by the signed-in user.
- Note Markdown is rendered with raw HTML escaped and unsafe link schemes refused.
- Claude connector: OAuth 2.1 with PKCE S256 required. Apps may register only Claude's callback
  (`https://claude.ai/api/mcp/auth_callback`) or a loopback `/callback` (Claude Code), so a code can't be sent
  anywhere else. Codes: single use, 5 minutes. Access tokens 1 hour, refresh tokens 30 days and rotated on every
  use; a rotated token used again revokes the connection. Only hashes are stored. The consent page can't be framed,
  needs CSRF, and shows where you'll be sent. Users disconnect apps in Settings.
- `/mcp` checks the Host header (DNS-rebinding protection) and only accepts tokens from our own server.

## Run locally (optional)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # fill it in; use a Neon *branch* for local work, not the main one
python -m app.migrate
uvicorn --factory app.asgi:make_app --port 8080 --reload
```

For local Google login, add `http://localhost:8080/auth/google/callback` as a redirect URI (step 3 below).

Tests need a Postgres you don't mind wiping:

```bash
TEST_DATABASE_URL=postgresql://localhost/pomodoro_test pytest -q
cd renderer && npm install && npm test        # the figure renderer, with real TeX (about a minute)
```

## Change the database

1. Edit `app/models.py`.
2. `alembic revision --autogenerate -m "what changed"` (with `DATABASE_URL` set), then read the generated file in `migrations/versions/`.
3. Deploy. The container applies it on start.

## Deploy to Google Cloud (one time, ~30 min)

1. **Project + billing:** console.cloud.google.com → new project `pomodoro` → link a billing account.
2. **Spend cap first:** Billing → *Budgets & alerts* → *Create budget* → **Spend cap enforcement** →
   project `pomodoro`, service **Cloud Run**, €5. Then a second, alerts-only budget for the whole
   billing account at €1.
3. **Google login client:** *Google Auth Platform* → set up the app (name "Pomodoro", your email,
   audience **External**). Data access: scopes `openid`, `email`, `profile` only.
   *Clients* → *Create client* → **Web application** → Authorized redirect URIs:
   - `https://pomodoro.tayyipcanbay.dev/auth/google/callback`
   - `http://localhost:8080/auth/google/callback` (local only)
   - `https://pomodoro-xxxx.a.run.app/auth/google/callback` (the run.app address)

   Copy the client ID and secret. Under *Audience*, either publish the app, or keep it in Testing
   and add each friend's Gmail as a test user.
4. **Settings:** `cp env.yaml.example env.yaml` and fill it in. Make `SECRET_KEY` with
   `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. `DATABASE_URL` is Neon's
   **pooled** connection string.
5. **Deploy** (install the CLI with `brew install --cask google-cloud-sdk`, then `gcloud init`):

   ```bash
   gcloud run deploy pomodoro --source . --region europe-west1 --allow-unauthenticated \
     --env-vars-file env.yaml --min-instances 0 --max-instances 2 \
     --memory 512Mi --cpu 1 --concurrency 20
   ```

   Say yes when it asks to enable APIs. It prints a `…run.app` URL; open it and sign in with your
   `ADMIN_EMAILS` account.
6. **Domain:** Cloud Run → *Manage custom domains* → add `pomodoro.tayyipcanbay.dev` (verify the
   domain when asked) → add the DNS record it shows (a CNAME to `ghs.googlehosted.com`) at your DNS
   provider. The HTTPS certificate follows automatically, usually within an hour.

Invite a friend: `/admin/invites` → *Create code* → send them the code and the link.

## Figures (TikZ / pgfplots in notes)

A ```` ```tikz ```` block in a note is drawn as a picture by a second, small Cloud Run service built from
`renderer/`. It runs TeX as WebAssembly (node-tikzjax), turns all text into outlines and cleans the SVG with an
allow-list. The app stores each figure once (keyed by a hash of its source) and shows it as an
`<img src="/figures/<hash>.svg">`, so pages never wait for TeX.

**Set it up once** (after the app itself is deployed):

1. Make a secret: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`
2. Create `renderer/env.yaml` (git-ignored) with one line: `RENDER_TOKEN: "<the secret>"`
3. Deploy the renderer:

   ```bash
   gcloud run deploy pomodoro-figures --source renderer --region europe-west1 --allow-unauthenticated \
     --env-vars-file renderer/env.yaml --min-instances 0 --max-instances 3 \
     --memory 1Gi --cpu 1 --concurrency 1 --timeout 60
   ```

   `--allow-unauthenticated` only lets requests reach it; without the secret every request gets 401.
4. Add `FIGURE_RENDERER_URL` (the URL it printed) and `FIGURE_RENDERER_TOKEN` (the same secret) to `env.yaml`,
   then deploy the app again.

**Cost guards:** one figure per instance at a time, at most 3 instances, 20 s per figure, at most 60 new figures per
user per day (`FIGURE_DAILY_LIMIT`), 30 per note. Figures are drawn only when a note is saved or previewed; stored
figures cost nothing to show. Figures no note uses are deleted after a day. The renderer scales to zero when idle.

**Security:** TeX can't read or write files (its file system is an in-memory copy of the bundled TeX files) and
has no network. The SVG is cleaned of scripts, links and embedded HTML, and is only ever shown inside `<img>`
(where SVG can't run scripts). `/figures/…` responses carry `Content-Security-Policy: default-src 'none'; sandbox`.

## Notes and plans

- Notes are Markdown with LaTeX maths (`$…$`, `$$…$$`, shown as MathML), highlighted code (```` ```python ````),
  foldable solutions (`::: solution` … `:::`) and figures (```` ```tikz ````, see Figures above). All rendering happens on the server (`app/render.py`); the
  result passes an allow-list sanitizer, so the strict CSP needs no changes.
- Edit notes on the website (`/notes`) or let Claude write them. If both edit the same note, the website refuses to
  overwrite Claude's newer version until you choose to.
- Plans (`app/plans.py`): Basic 20 MB, Plus 100 MB of note text. Pick one when creating an invite; change it under
  Admin → Users. File uploads aren't built yet; each plan already has a file allowance (0 MB for now).

## Connect Claude

1. On the website: **Settings → Claude connector** shows the URL (`PUBLIC_URL` + `/mcp`).
2. In Claude: **Settings → Connectors → Add custom connector** → paste the URL → *Connect*.
3. A browser tab opens: sign in with Google if needed → **Allow**. Done; it works in every chat and project.

When `PUBLIC_URL` changes (e.g. after adding the domain), remove the connector in Claude and add it again with the new URL.
