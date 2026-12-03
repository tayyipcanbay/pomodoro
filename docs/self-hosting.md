# Running your own Pomodoro server

Pomodoro is three pieces: the **web app** (website and Claude connector, one Python process), a **PostgreSQL**
database, and the optional **figure renderer** (Node) that draws TikZ figures in notes. Any host that runs a
Docker image and gives you https works. [deploy-gcp.md](deploy-gcp.md) walks through Google Cloud Run, which is
what the hosted instance uses.

- [On your computer](#on-your-computer)
- [On a server](#on-a-server)
- [Settings](#settings)
- [Google sign-in](#google-sign-in)
- [Invites and admins](#invites-and-admins)
- [Figures](#figures)
- [Claude plugin](#claude-plugin)
- [Backups, updates, deleting data](#backups-updates-deleting-data)
- [Before you go live](#before-you-go-live)

## On your computer

See the [README](../README.md#run-it-on-your-computer): `make env && docker compose up --build`, then **Dev sign-in**
on <http://localhost:8080>.

Dev sign-in (`DEV_LOGIN=1`) lets you sign in as any email without Google. The app refuses to start with it
unless the site runs on `http://localhost` (or `127.0.0.1`) with `SECURE_COOKIES=0` and `PROXY_HOPS=0`, and it
only accepts visitors from this computer. Docker Compose also lets in private addresses
(`DEV_LOGIN_PRIVATE_NETWORKS=1`, because you arrive from Docker's bridge) and publishes the port on 127.0.0.1
only; keep it that way. Never expose a dev server to other machines: anyone who reaches it can sign in as anyone.

Claude can't reach `localhost`, so to try the connector locally use **Claude Code** with a loopback client, or
expose your machine through an https tunnel and set `PUBLIC_URL` to the tunnel address (then dev sign-in is off;
set up Google sign-in).

## On a server

1. **Database:** PostgreSQL 14 or newer. Create an empty database and a user that owns it. The app creates and
   updates its tables itself on every start (`python -m app.migrate`).
2. **Images:** `docker build -t pomodoro .` and `docker build -t pomodoro-figures renderer` (or let your host
   build from the repository).
3. **Settings:** give the app container the settings below as environment variables. Keep `SECRET_KEY`,
   `GOOGLE_CLIENT_SECRET`, `DATABASE_URL` and `FIGURE_RENDERER_TOKEN` in your host's secret store, not in files.
   Don't reuse the local `.env` from `make env`: it turns on dev sign-in.
4. **https in front:** the app expects https (`PUBLIC_URL=https://…`, secure cookies). Put it behind your host's
   https front end or a reverse proxy, and set `PROXY_HOPS` to the number of proxies in front of it.
5. Open the site, sign in with an `ADMIN_EMAILS` account, and create invites under `/admin/invites`.

The app is one process (`uvicorn`, one worker) that serves the website, `/mcp` and the OAuth endpoints. It keeps no
state on disk, so you can run more than one instance; rate limits for invite codes and connector registration
are per instance (see [security.md](security.md#known-limits)).

## Settings

| Setting | Required | What |
|---|---|---|
| `SECRET_KEY` | yes | Signs session cookies. 32+ random characters: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. Changing it signs everyone out. |
| `DATABASE_URL` | yes | `postgresql://user:password@host:5432/dbname` (add `?sslmode=require` for a remote database) |
| `PUBLIC_URL` | yes | The address people use, no trailing slash, e.g. `https://pomodoro.example.com`. The connector is `PUBLIC_URL/mcp`; OAuth tokens are issued for it. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | yes, except locally | Google sign-in, see [below](#google-sign-in) |
| `ADMIN_EMAILS` | recommended | Comma-separated. These Google accounts can sign up without an invite and become admins. |
| `SECURE_COOKIES` | no (`1`) | `0` only for plain-http local development |
| `DEV_LOGIN` | no (`0`) | `1` for sign-in without Google, local only (refused unless `PUBLIC_URL` is `http://localhost…`) |
| `DEV_LOGIN_PRIVATE_NETWORKS` | no (`0`) | `1` lets dev sign-in answer private addresses too (Docker's bridge); Compose sets it. Only with the port published on 127.0.0.1 |
| `PROXY_HOPS` | no (`1`) | Reverse proxies in front of the app that set `X-Forwarded-For`/`-Proto`. `1` on Cloud Run, `0` when people reach uvicorn directly. Too high lets clients fake their IP. |
| `ALLOWED_HOSTS` | no | Other host names the site answers to (comma-separated), e.g. the `…run.app` address next to your domain. Requests for any other `Host` get 400, which also stops DNS-rebinding pages. |
| `FIGURE_RENDERER_URL`, `FIGURE_RENDERER_TOKEN` | no | The figure renderer and its shared secret, see [Figures](#figures) |
| `FIGURE_DAILY_LIMIT` | no (`60`) | New figures one user may draw per day |
| `REQUEST_EMAIL` | no | Address for "Request access" on the landing page; empty hides the button |
| `PLUGIN_MARKETPLACE`, `PLUGIN_MARKETPLACE_NAME` | no | The GitHub repository and marketplace name the site tells people to install the plugin from, see [Claude plugin](#claude-plugin) |
| `PORT` | no (`8080`) | Port inside the container |

The figure renderer reads `RENDER_TOKEN` (the same value as `FIGURE_RENDERER_TOKEN`), `PORT` and
`RENDER_TIMEOUT_MS` (default 20000).

## Google sign-in

1. In the Google Cloud console, open **Google Auth Platform** and set up the app: a name, your email, audience
   **External**. Under *Data access* add only the scopes `openid`, `email` and `profile`.
2. *Clients* → *Create client* → **Web application**. Authorized redirect URI: `https://<your site>/auth/google/callback`
   (add `http://localhost:8080/auth/google/callback` too if you want Google sign-in locally).
3. Put the client ID and secret into `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.
4. Under *Audience*, either publish the app or keep it in *Testing* and add each user's Google account as a test user.

Pomodoro only reads the name and the verified email address. Accounts are tied to Google's stable user id, not
to the email.

## Invites and admins

New accounts need a single-use invite code, except emails in `ADMIN_EMAILS`. Admins create codes under
`/admin/invites` (valid 1–60 days, with a storage plan) and see each account's storage there. An invite link
`https://<your site>/login?code=…` fills the code in after Google sign-in.

## Figures

Notes can hold ```` ```tikz ```` blocks (TikZ, pgfplots, tikz-cd, circuitikz, chemfig). The renderer runs TeX as
WebAssembly with no file system access and no network, turns text into outlines and cleans the SVG with an
allow-list. The app stores each figure once, keyed by a hash of its source.

1. Make a secret: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
2. Run the renderer image with `RENDER_TOKEN=<secret>`. It needs about 1 GB of memory and handles one figure at a
   time per instance; give it a 60 s request timeout.
3. Set `FIGURE_RENDERER_URL` (its address) and `FIGURE_RENDERER_TOKEN` (the same secret) on the app.

The renderer may be reachable from the internet: every request without the secret gets 401. Without a renderer,
notes still work and figures show as "not drawn yet".

## Claude plugin

The plugin in `plugins/pomodoro` holds the connector's address. The published plugin points at the hosted
instance, so for your own server:

1. Fork this repository.
2. `make plugin-url URL=https://pomodoro.example.com` and commit the change (it edits
   `plugins/pomodoro/.claude-plugin/plugin.json`).
3. Optionally rename the marketplace in `.claude-plugin/marketplace.json`.
4. On your server set `PLUGIN_MARKETPLACE=<you>/<fork>` and `PLUGIN_MARKETPLACE_NAME=<marketplace name>`, so the
   site's Guide and Settings tell people the right install commands.

Or skip the plugin: people add the connector by hand (*Settings → Connectors → Add custom connector* →
`https://<your site>/mcp`) and get the same tools without the skills.

The connector only lets Claude's own callback (`https://claude.ai/…`, `https://claude.com/…`) and loopback
addresses (Claude Code) register as OAuth clients; see [security.md](security.md#claude-connector).

## Backups, updates, deleting data

- **Backups:** everything is in PostgreSQL: back up the database (`pg_dump`, or your provider's snapshots).
  Figures can be redrawn from the notes, but they are in the database too.
- **Updates:** pull, rebuild, restart. Migrations run on start. Read [CHANGELOG](../plugins/pomodoro/CHANGELOG.md)
  for the plugin and the commit log for the app.
- **Users' own data:** each user can download everything as JSON or delete their account under *Settings*.
  Deleting removes all their rows (the database enforces this with foreign keys) and revokes Claude's access.

## Before you go live

- [ ] `PUBLIC_URL` is `https://…`, `SECURE_COOKIES` is unset (or `1`), `DEV_LOGIN` is unset
- [ ] `SECRET_KEY` and `FIGURE_RENDERER_TOKEN` are long, random and only in your secret store
- [ ] `PROXY_HOPS` matches your setup
- [ ] The database is not reachable from the internet, or only with TLS and a strong password
- [ ] The Google OAuth client allows only your site's callback
- [ ] Backups run, and you have restored one once
- [ ] A spending cap or budget alert on your cloud account
