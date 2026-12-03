# Pomodoro: common tasks. `make help` lists them. Needs Python 3.12+, Node 20+, and Docker for `make db`
# (or any PostgreSQL 14+ that DATABASE_URL in .env points at).

# Settings for `make dev`, `migrate`, `renderer` and `seed` come from .env (create it with `make env`), and only
# those tasks see them: tests and scanners never get your secrets. Plain KEY=value lines; a value can't contain
# # or $ here (`make env` writes them that way).
RUN_TASKS := dev migrate renderer seed
ifneq (,$(wildcard .env))
include .env
ENV_NAMES := $(shell sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' .env)
$(foreach v,$(ENV_NAMES),$(eval $(RUN_TASKS): export $(v) := $$($(v))))
endif

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
# Tests use their own database, which they wipe. Override for your own Postgres.
TEST_DATABASE_URL ?= postgresql://pomodoro:pomodoro@localhost:5432/pomodoro_test
export TEST_DATABASE_URL

.DEFAULT_GOAL := help
.PHONY: help setup env db db-stop dev renderer migrate seed test e2e renderer-test skills lint security lock \
        plugin-url docker check clean

help:  ## List the tasks
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  make %-14s %s\n", $$1, $$2}'

# ---------- set up ----------

setup: $(BIN)/activate renderer/node_modules  ## Install everything for development (Python venv, renderer packages)
	@echo "Done. Next: make env, make db, make dev"

$(BIN)/activate: requirements.txt requirements-dev.txt
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --quiet --require-hashes -r requirements.txt -r requirements-dev.txt
	@touch $@

renderer/node_modules: renderer/package-lock.json
	cd renderer && npm ci --ignore-scripts --no-audit --no-fund
	@touch $@

env:  ## Create .env with random secrets (never overwrites)
	$(PYTHON) scripts/make_env.py

db:  ## Start PostgreSQL in Docker (localhost:5432) and create the test database
	docker compose up -d --wait db
	docker compose exec -T db sh -c 'psql -U pomodoro -tc "SELECT 1 FROM pg_database WHERE datname = '"'"'pomodoro_test'"'"'" | grep -q 1 || createdb -U pomodoro pomodoro_test'

db-stop:  ## Stop the Docker database (data is kept)
	docker compose stop db

# ---------- run ----------

migrate: $(BIN)/activate  ## Update the database schema
	$(BIN)/python -m app.migrate

dev: $(BIN)/activate migrate  ## Run the site on http://localhost:8080 (reloads on changes)
	$(BIN)/uvicorn --factory app.asgi:make_app --port 8080 --reload

renderer: renderer/node_modules  ## Run the figure renderer on :8099 (reads RENDER_TOKEN from .env)
	cd renderer && PORT=8099 node server.js

seed: $(BIN)/activate  ## Fill an account with demo data:  make seed EMAIL=you@example.com
	$(BIN)/python scripts/seed_demo.py $(EMAIL)

# ---------- check ----------

test: $(BIN)/activate  ## Python tests (needs the test database: make db)
	$(BIN)/pytest -q

e2e: $(BIN)/activate renderer/node_modules  ## Browser tests (installs Playwright's Chromium unless PLAYWRIGHT_CHROMIUM_EXECUTABLE is set)
	@if [ -z "$$PLAYWRIGHT_CHROMIUM_EXECUTABLE" ]; then $(BIN)/python -m playwright install chromium; fi
	$(BIN)/pytest -q -m e2e tests/e2e

renderer-test: renderer/node_modules  ## Figure renderer tests (real TeX, about a minute)
	cd renderer && npm test

skills: $(BIN)/activate  ## Check the Claude plugin and its skills (structure, connector tools, SkillSpector)
	$(BIN)/pytest -q tests/skills
	$(BIN)/python scripts/check_skills.py

lint: $(BIN)/activate  ## Ruff lint for the Python code; syntax check for the scripts
	$(BIN)/ruff check .
	for f in app/static/*.js renderer/*.js; do node --check $$f || exit 1; done

security: $(BIN)/activate  ## Bandit, pip-audit, npm audit, and a scan for committed secrets
	$(BIN)/bandit -q -ll -c pyproject.toml -r app scripts
	$(BIN)/pip-audit --strict --require-hashes --disable-pip -r requirements.txt
	cd renderer && npm audit --omit=dev --audit-level=high
	$(BIN)/python scripts/check_secrets.py

check: lint test renderer-test skills security e2e  ## Everything CI runs (except the Docker builds)

lock:  ## Re-lock Python dependencies after editing requirements*.in (needs uv)
	uv pip compile -q --python-version 3.13 --generate-hashes --universal requirements.in -o requirements.txt
	uv pip compile -q --python-version 3.13 --generate-hashes --universal requirements-dev.in -o requirements-dev.txt

plugin-url:  ## Point the Claude plugin at your server:  make plugin-url URL=https://pomodoro.example.com
	$(PYTHON) scripts/plugin_url.py $(URL)

docker:  ## Build both images
	docker build -t pomodoro .
	docker build -t pomodoro-figures renderer

clean:  ## Remove the venv, node_modules and caches
	rm -rf $(VENV) renderer/node_modules .pytest_cache .ruff_cache test-results
