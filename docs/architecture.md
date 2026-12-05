# Architecture

```
            browser                                   Claude (claude.ai, apps, Claude Code)
               │  https                                      │  https, OAuth 2.1 bearer token
               ▼                                             ▼
   ┌───────────────────────────────── web app (one uvicorn process) ─────────────────────────────────┐
   │  app/asgi.py routes:   /mcp, /.well-known/oauth-protected-resource  →  MCP server (app/mcp_server) │
   │                        everything else                               →  Flask (pages, /api, OAuth) │
   │                                                                                                   │
   │  app/services/  ← the only code that reads and writes user data; both sides call it               │
   └───────────────┬───────────────────────────────────────────────────────────────┬───────────────────┘
                   │ SQL (SQLAlchemy, psycopg 3)                                    │ https + shared secret
                   ▼                                                               ▼
              PostgreSQL                                              figure renderer (renderer/, Node)
                                                                      TikZ → SVG in a TeX WebAssembly worker
```

## The pieces

**Web app** (`app/`). Flask for the website, wrapped as ASGI (`a2wsgi`) next to the MCP server, so one process
serves both. Pages are server-rendered Jinja templates with small, dependency-free scripts in `app/static/`
(the timer, the note editor, live updates). There is no front-end build step.

- `auth.py`: Google sign-in (OpenID Connect via Authlib), invite codes, dev sign-in for local use.
- `oauth.py`: an OAuth 2.1 authorization server for the connector: dynamic client registration (RFC 7591)
  limited to Claude's callbacks and loopback, PKCE S256, single-use codes, rotating refresh tokens.
- `mcp_server.py`: 40 tools (read, save, plan, review, delete) on top of `app/services/`. Each call resolves the
  user from the bearer token and works only on that user's rows.
- `services/`: all reading and writing of user data (`records.py` saves and validates every kind of record,
  `sessions.py` the timer, `overview.py`/`lookup.py` the read models).
- `services/career/`: the career profile in RenderCV's shape and its projection onto a CV (`profile.py`), the
  career tracks (`tracks.py`), what the career tools may read of the study data (`sharing.py`), applications
  through their status pipeline with an event ledger and contacts (`applications.py`), and the career overview
  (`overview.py`). See [career-plan.md](career-plan.md).
- `render.py`: note Markdown → HTML on the server: LaTeX maths as MathML (latex2mathml, with TeX spacing fixes),
  highlighted code (Pygments), foldable solutions, figure slots; then an allow-list sanitizer (nh3).
- `figures.py`: sends new ```` ```tikz ```` blocks to the renderer when a note is saved or previewed, stores each
  figure once by a hash of its source, enforces the per-user daily limit.
- `api.py`: JSON endpoints for the timer page. `views.py`, `*_web.py`: pages and forms.

**Live pages.** Every change to a user's data bumps `users.data_version`. Open pages poll `/api/changes` (a single
indexed read) and, when it moved, fetch the page again and swap in what changed (`static/live.js`). So a session
Claude plans shows up on the open Today page within seconds.

**Timer.** Runs in the browser (`static/timer.js`) and keeps its state in `localStorage`, so it survives
reloads and other pages (the small header timer, `static/mini.js`). Each continuous stretch of focus or break is
sent to the server as an *interval*; finishing a session turns them into a log entry with the real minutes.

**Database** (`app/models.py`, `migrations/`). PostgreSQL. Every user-owned table has a `user_id`, and links
between rows use composite foreign keys `(user_id, id)`, so the database itself refuses a link to another
user's row. Deleting a user cascades to everything they own. Alembic migrations run at container start.

**Figure renderer** (`renderer/`). A small HTTP service (`server.js`) with one TeX worker process
(`worker.js`, node-tikzjax: TeX compiled to WebAssembly with an in-memory file system). A figure that runs too
long is stopped by killing the worker. `svg.js` turns text into outlines and cleans the SVG with an allow-list.
Only the web app calls it, with a shared secret.

**Claude plugin** (`plugins/pomodoro`, listed by `.claude-plugin/marketplace.json`). The connector's address plus
six skills: Markdown instructions that tell Claude how to use the tools for a task (setting up a semester,
tutoring, planning the day, the weekly review, research projects, building the career profile). No code runs on
the user's computer.

## Requests in a sentence each

- **Page:** cookie → `load_user` → view → `services` → template. Forms carry a CSRF token; the CSP allows only
  our own scripts and styles.
- **Connector call:** bearer token → `oauth.verify_access_token` (hash lookup) → tool → `services` with that user.
- **Note save with a figure:** `records.save` → `figures.ensure` → renderer (`POST /render`) → `figures` table →
  the page shows `<img src="/figures/<hash>.svg">`, served with a sandboxing CSP.

## Tests

- `tests/*.py`: against a real PostgreSQL (schema created from the migrations, downgrade checked too).
- `tests/e2e`: the real server in Chromium through Playwright, with the browser clock under control.
- `tests/skills` + `scripts/check_skills.py`: the plugin's format, tool names and arguments, and SkillSpector.
- `renderer/test`: the renderer with real TeX.
