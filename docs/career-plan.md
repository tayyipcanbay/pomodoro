# Career: plan

Application tracking with an AI career assistant. Early-career users (students, graduates, career changers)
keep every kind of application in one place — jobs, internships, working-student roles, PhD positions,
degree programmes, scholarships and fellowships — and their own Claude does the thinking through the
connector and the plugin.

**The website runs no AI.** It stores, shows, maps and checks. Claude learns the background, finds openings,
tailors documents and rates the match. Inference cost stays zero.

This document is the plan agreed before any code. It is written to be read in order; §2 holds the decisions
that deviate from the brief or need a second look.

---

## 1. Scope

In scope, over three phases:

1. A deep career profile shaped like a [RenderCV](https://github.com/rendercv/rendercv) CV, built from a
   "dump everything" onboarding and editable on the website.
2. One to three career tracks per user, each with its own preferences.
3. Per-category sharing controls over the existing study data.
4. An applications tracker: one general core, type-specific details, one status pipeline, status history.
5. Views that separate active from closed at a glance.
6. Tailored CVs and cover letters, versioned, rendered to PDF by RenderCV.
7. A deterministic ATS and structure check on the server; Claude adds the qualitative match rating.
8. An importer: a collector for other tools' output, in three layers, never a crawler.
9. Five new skills and a set of connector tools.

Out of scope, and deliberately: our code never scrapes a job board; Claude never submits an application or
sends anything on the user's behalf; nothing about a document is invented — a missing fact is asked for.

---

## 2. Decisions that deviate from the brief, and flags

These are the points where the brief meets a constraint in the codebase. Each one is decided; the reasoning
is here so the decision can be reversed cheaply.

### 2.1 `proficientlyjobs/proficiently-claude-skills` is dropped — it has no licence

The repository has no `LICENSE` file and the GitHub API reports `license: null`. Public on GitHub is not a
grant: without a licence we have no right to adapt its cover-letter guidance, so it is removed from the reuse
list. Nothing else changes — the other two projects cover cover-letter guidance between them. If the project
adds a licence later, this is a small, isolated addition.

### 2.2 Neither upstream scores A–F

The brief describes career-ops as "A–F multi-dimension scoring". It is not:

| Project | Scale | Where |
|---|---|---|
| career-ops | One global score, 1.0–5.0, with bands (Strong apply ≥ 4.5, Apply ≥ 4.0, Maybe ≥ 3.0, Skip < 3.0) plus a separate evidence-confidence tier (Low/Medium/High) and a posting-legitimacy tier | `lib/score-action.mjs`, `modes/_shared.md` |
| ai-job-search | Five dimensions at 0–100 (technical skills, experience match, behavioural fit, career alignment, plus a pass/fail location gate), weighted into one 0–100 figure | `.claude/skills/job-application-assistant/04-job-evaluation.md` |

The evaluation model (§3.7) therefore stores the **original grade as text** exactly as the scorer wrote it
(`4.5`, `86`, `B+`, `PASS`), a **normalised 0–100** integer for sorting and comparing, and the **dimensions as
JSON**. That absorbs 1–5, 0–100, A–F and pass/fail without favouring one tool.

### 2.3 The local `ai-job-search` copy is a personal fork — adapt from upstream only

`~/Desktop/sahsi/ai-job-search` has `origin: tayyipcanbay/ajs`. Its skill files have been personalised: they
name employers, a residence-permit paragraph, an income situation and real postings. `CLAUDE.local.md` forbids
personal data in code, tests and docs.

So: every adapted skill is written from the **upstream** generic text
([ai-job-search-dev/ai-job-search](https://github.com/ai-job-search-dev/ai-job-search), MIT, formerly
`MadsLorentzen/ai-job-search`), and **every test fixture is invented** — made-up organisations on
`example.com`, never a posting, company or person from the fork. The fork is read for file *formats* only.

### 2.4 PDFs are rendered on demand, except the one that was sent

A draft's PDF is not worth storing: RenderCV is deterministic, so the same YAML and the same renderer version
always give the same bytes. A **sent** PDF is different — it is evidence of what an employer received, and it
must not drift when RenderCV is upgraded.

**Decision, in two halves:**

- **Drafts render on demand** at `/career/documents/<id>.pdf`, from the stored YAML. Nothing is kept.
- **Marking a version sent stores its bytes.** `sent_pdf` is a `bytea` column, with `sent_pdf_sha256` and
  `sent_at`. Those bytes are then what the document page and the PDF route serve for that version, never a
  fresh render. They count against the plan's storage like everything else (§2.7), through a `sent_pdf_bytes`
  column so the accounting never casts a blob to text.

This is the **only** file storage in the product. There is still no upload, no bucket and no attachment: one
column, written once, by one code path, for a document the user has explicitly marked as sent.

`rendercv_version` is recorded on every document so a stored PDF can always be traced to the renderer that
made it, and a draft whose pinned version has moved on can be re-rendered knowingly.

Two consequences:

- `rendercv` joins the main image's dependencies, **pinned** (latest release at the time of writing: `v2.8`;
  confirmed against PyPI in Phase 2) in `requirements.in`, then `make lock`, which is hash-locked and needs
  uv. The Node + TeX service in [`renderer/`](../renderer) cannot host it — RenderCV is Python and Typst is
  not TeX.
- Rendering runs on the `pomodoro` service, on user-supplied text. The input is YAML we generate from our own
  columns, not a user-supplied `.typ` file, and it is rendered with a timeout and a size cap (§12).

The plan allowances in `app/plans.py` still read `files_mb=0`. Phase 2 gives both plans a real `files_mb` and
counts `sent_pdf_bytes` against it, so a sent PDF cannot quietly eat the text allowance.

### 2.5 Application deadlines stay on the application and are unioned into the deadlines view

The brief wants application deadlines in the existing deadlines view. Two ways:

1. Add `application_id` to `deadlines`. That means replacing `not_both()` in [`app/models.py`](../app/models.py)
   — it is a two-column helper (`"{a} IS NULL OR {b} IS NULL"`) — with a three-way exclusion on a shipped
   table, and extending the `parent` field encoding (`c:`/`p:`) used by
   [`app/edit_web.py`](../app/edit_web.py) and `_parents`/`_split_parent` in
   [`app/notes_web.py`](../app/notes_web.py).
2. Keep one `deadline` date on `applications` and union it into `overview.deadlines()`, which is the single
   place both the web view and the connector's `get_deadlines` read.

**Decision: (2).** An application has exactly one deadline, it is intrinsic to the row, and its "done" state
is the application's status, not a separate `todo`/`done`. The union adds a `source` marker to the dict so
[`app/templates/_deadlines.html`](../app/templates/_deadlines.html) can link to the application instead of the
deadline editor. Files touched: `app/services/overview.py`, `app/templates/_deadlines.html`. The `deadlines`
table is not migrated.

If a user wants several dated steps for one application (a two-stage PhD call, a document deadline before the
interview), they make ordinary deadlines and reference the application in the notes. Revisit if that turns out
to be common.

### 2.6 Sharing controls are a scope, not a wall — say so plainly

This is the most important sentence in the design, and it goes into `docs/security.md` in these words:

> The career sharing controls decide what the career tools return. They are not a wall around the study data.
> One Claude connection holds one OAuth grant with one scope, so any skill in the same conversation can still
> call `get_course` or `get_note` directly, exactly as the study skills do.

What they **do** prevent: a career skill sweeping grades, notes and the work log into a cover letter or an
evaluation by default. Sharing is off for every category until the user turns it on, `get_career_context`
returns only the permitted categories, and the career write paths (documents, evaluations, the ATS check) may
only cite a category that is on.

What they **do not** prevent: the user asking Claude for their grades directly, in the same chat, and Claude
answering. That is the user's own data and their own request.

Selling this as a wall would be the failure mode. It is a default and a scope.

### 2.7 Storage accounting has to change before the import lands

[`app/plans.py`](../app/plans.py) measures a user's storage by looping over **every** table with a `user_id`
and running `sum(octet_length(t::text))` on it, and `records.save` calls that twice for text-heavy kinds.
Career adds about ten tables to a walk that currently covers about twenty-five, and `opening_sources.raw`
(verbatim JSONB) is the worst possible row to cast to text on every write.

Two changes, both in Phase 1, before any of it matters:

1. **One query instead of a loop.** `text_bytes` becomes a single `UNION ALL` over the same per-table
   aggregates: one round trip instead of N. Same number, same meaning, no behaviour change. This is a
   standalone improvement with its own test.
2. **Sized tables report their own bytes.** A table that holds a blob stores its own byte count and is summed
   with that column instead of re-casting the blob: `opening_sources.raw_bytes` (the length of the raw record
   as it arrived) and `career_documents.sent_pdf_bytes` (§2.4). A new `_SIZED` map in `plans.py` names those
   tables and the column each one reports, next to the existing `_NOT_CONTENT` set. A sized table's other
   columns are still measured the ordinary way, so only the blob is excluded from the text cast.

With caps (§7.6): a raw record is at most 64 KB, one `import_openings` call takes at most 50 records and
2 MB in total, and an opening keeps at most 8 source records.

### 2.8 Indeed's connector is the user's, never ours

The brief lists Indeed's official Claude connector under built-in sources. It is a connector **the user
installs in their own Claude**; our server never calls it. So it appears in the `job-scout` skill as an
instruction ("if the user has the Indeed connector, use `search_jobs` and `get_job_details`; never its résumé
tools") and nowhere in our code. The same holds for web search over EURAXESS and DAAD for PhD and degree
programmes: Claude searches, the connector imports the result.

The Destava MCP is deferred: it needs the same licence and behaviour check as everything else and nothing in
Phase 1–3 depends on it.

Only the Greenhouse, Lever and Ashby public board APIs are called by **our** server (§11), and that is the
app's first outbound egress beyond the figure renderer and Google.

---

## 3. Data model

Everything below follows the house rules in [`app/models.py`](../app/models.py): a `user_id` on every table,
`owned_fk(...)` for every link between a user's rows, choices as text with `CHECK` constraints, and a
`downgrade` in every migration. Nothing here is reachable without the signed-in user's id.

### 3.1 Career profile — RenderCV's shape

RenderCV's data model is `cv` (contact header) plus `cv.sections`, a map from a section name to a list of
entries, each of one entry type. A tailored CV is then a filtered, reworded copy of the profile, which is a
`WHERE` clause rather than a transformation. Three tables:

**`career_profiles`** — one per user, primary key `user_id`, like `profiles`. It is `Stamped, Base`, **not**
`Owned`: it has no `id` and no `owner_key()`, because nothing points at it with `owned_fk`. Every other career
table is `Owned` and declares `owner_key()` whenever something links to it — `career_sections`,
`career_tracks`, `applications` and `openings` all do.

| Column | Notes |
|---|---|
| `full_name`, `headline`, `summary` | `summary` is Markdown |
| `email`, `phone`, `location`, `website` | contact header; `phone` and `email` are personal data, never logged |
| `socials` | JSONB list of `{network, username}`, RenderCV's `SocialNetwork` |
| `share_courses`, `share_topics`, `share_notes`, `share_projects`, `share_log` | sharing controls, §3.3, all default `false` |
| `onboarded_at` | set when the onboarding skill finishes, so the website can stop nudging |

**`career_sections`** (`Owned`) — a named, ordered section: `name`, `entry_type`, `position`, `hidden`.
`entry_type` is CHECK'd against RenderCV's enum: `education`, `experience`, `normal`, `publication`,
`one_line`, `bullet`, `text`. Onboarding seeds the usual ones (Education, Experience, Projects, Skills,
Languages, Certificates, Publications, Awards, Volunteering, Links) but the set is the user's, not ours.

**`career_entries`** (`Owned`) — one entry, `owned_fk("section_id", "career_sections", "CASCADE")`:

| Column | For |
|---|---|
| `position` | order inside the section |
| `title` | `institution` / `company` / `name` / `title` / `label`, depending on the entry type |
| `subtitle` | `area` / `position` / `details` |
| `degree` | education only |
| `start_date`, `end_date`, `date_text` | RenderCV takes either a range or free text ("Summer 2025") |
| `location` | |
| `summary` | Markdown |
| `highlights` | JSONB list of strings — follows the `Project.links` precedent |
| `extra` | JSONB for entry-type fields with no column: `authors`, `doi`, `journal`, `url` |
| `evidence` | the user's own note on what backs this claim — a repository, a grade, a reference |
| `visibility` | `always` / `ask` / `hidden`; `hidden` never reaches a generated CV, `ask` only with an explicit OK per application (career-ops' idea, see §10) |

Real columns for what is filtered and sorted on, JSONB for what is only ever rendered. Nine per-kind tables
were considered and rejected: RenderCV's sections are user-named, so a fixed set of tables cannot represent
them.

### 3.2 Career tracks

**`career_tracks`** (`Owned`): `name`, `position`, `archived`, and the preferences asked right after
onboarding — `roles`, `fields`, `seniority`, `locations` (JSONB list), `remote` (`onsite`/`hybrid`/`remote`/
`any`), `earliest_start`, `latest_start`, `salary_min`, `salary_max`, `salary_currency`, `salary_period`,
`work_permit` (free text: the user's own situation, in their words), `languages` (JSONB list of
`{language, level}`), `company_types` (JSONB list), `notes`.

At most three active tracks per user, enforced in the service with `Invalid("…")`, not by a constraint — an
archived track does not count, and the limit is a product decision that may move.

### 3.3 Sharing controls

Five booleans on `career_profiles`, all `false` by default, one per category of existing study data: courses
and grades, topics and mastery, notes, projects and papers, the work log. Read §2.6 for what they mean.

Enforcement sits in `app/services/career/sharing.py`: a single `allowed(db, user)` returns the permitted set,
`context(db, user, categories)` returns only those, and every career service that reads study data goes
through it. The connector tool `get_career_context` is its only door. Tests assert that each category is
absent until its flag is on.

### 3.4 Applications

**`applications`** (`Owned`):

| Column | Notes |
|---|---|
| `track_id` | `owned_fk(..., "SET NULL")` |
| `opening_id` | `owned_fk(..., "SET NULL")`; an application may exist with no imported opening |
| `organisation`, `position` | `position` is the job title or the programme name |
| `type` | `job`, `internship`, `working_student`, `phd`, `master`, `bachelor`, `scholarship`, `fellowship`, `other` |
| `status` | §3.4.1 |
| `status_changed_on` | denormalised from the history, for the "stale" flag |
| `location`, `remote` | |
| `url`, `apply_url` | |
| `deadline` | one date; unioned into the deadlines view (§2.5) |
| `applied_on`, `closed_on` | |
| `outcome` | free text: what actually happened, in the user's words |
| `is_new` | `true` until the user opens it — drives the "new" badge on imported openings |
| `details` | JSONB, validated per `type` by a Pydantic model (§3.4.2) |
| `notes` | Markdown |

**`application_events`** (`Owned`, `owned_fk("application_id", …, "CASCADE")`): `occurred_on`, `from_status`,
`to_status`, `note`, `source` (`web` / `claude` / `import`). Appended on every status change, never edited.
The status pipeline's truth is `applications.status`; the events say when each transition happened. An
imported history arrives as events with `source='import'`.

**`application_contacts`** (`Owned`, CASCADE): `name`, `role` (`recruiter`, `hiring_manager`, `supervisor`,
`admissions`, `referee`, `other`), `email`, `phone`, `link`, `notes`. Third-party personal data: kept because
the user needs it, never written to a log, covered by export and deletion.

#### 3.4.1 One status pipeline for every type

```
saved → preparing → applied → in_review → assessment → interview → offer
                                                                     ├→ accepted
                                                                     ├→ rejected
                                                                     ├→ withdrawn
                                                                     └→ expired
```

`accepted`, `rejected`, `withdrawn` and `expired` are the **closed** states; everything else is active. Any
transition is allowed (a rejection can arrive at any stage, an application can be withdrawn at any stage) —
the pipeline is the normal path, not a state machine with forbidden edges. `offer` covers "admitted" for
programmes; the UI word follows the application's `type`.

A row is **stale** when `status_changed_on` is more than N days ago and the status is active. N defaults to 21
and is a constant in the service, not a setting.

#### 3.4.2 Type-specific details

`details` is JSONB, validated by a Pydantic model chosen from `type`, so a PhD application cannot carry an
intake term and a master's application cannot carry a referee list:

| Type | Fields |
|---|---|
| `phd` | `supervisor`, `group`, `proposal` (Markdown), `referees` (list of `{name, role, email, asked_on, sent_on}`), `funding` |
| `master`, `bachelor` | `intake` (e.g. "Winter 2027/28"), `required_documents` (list of `{name, status}`), `test_scores` (list of `{test, score, taken_on}`), `tuition` |
| `scholarship`, `fellowship` | `funder`, `amount`, `duration`, `required_documents`, `referees` |
| `job`, `internship`, `working_student` | `salary_min`, `salary_max`, `salary_currency`, `salary_period`, `hours_per_week`, `interview_stages` (list of `{name, on, format, done}`), `start_date` |
| `other` | free `notes` only |

The unknown-key rule is the one `records.py` already uses: `extra="forbid"`.

**How `details` gets through `records.py`.** `_save_one` does `table.c[k]` for every field it is given, so a
Pydantic field that is not a column raises `KeyError`, not `Invalid`. The existing escape hatch is
`Kind.extra` plus an `after` callback — exactly how `Project.links` and `_paper_links` work. So
`Kind(Application, ApplicationIn, …, extra=("details",), after=_application_details)`, and
`_application_details` picks the Pydantic model from the type and assigns the dump.

Order matters: on an update that sends only `details`, the type comes from the **existing row**, not from the
payload. The callback reads `row.type` after the flush, never `fields["type"]`.

### 3.5 Documents

**`career_documents`** (`Owned`):

| Column | Notes |
|---|---|
| `application_id` | `owned_fk(..., "CASCADE")`, nullable — a master CV belongs to no application |
| `kind` | `cv`, `cover_letter`, `statement`, `other` |
| `version` | integer, 1-based, unique per `(user_id, application_id, kind)` |
| `title` | |
| `body` | the RenderCV YAML for a CV, Markdown for a letter |
| `theme` | RenderCV theme name, from a fixed allow-list |
| `rendercv_version` | the pinned RenderCV version this document is rendered with |
| `notes` | why this version differs — written by Claude when it tailors |
| `sent_at` | set when the user records that this version is the one they sent |
| `sent_pdf` | `bytea`, the exact bytes that were sent; `NULL` until `sent_at` is set |
| `sent_pdf_sha256`, `sent_pdf_bytes` | the digest and the size of those bytes, for verification and accounting |

Versions are immutable once `sent_at` is set; tailoring again makes version n+1. A draft's PDF is rendered on
demand, a sent version's PDF is served from `sent_pdf` (§2.4). DOCX is not produced by us at all: the user's
own Claude document skills do that from the Markdown — Anthropic's are source-available and are not bundled.

### 3.6 Openings — three layers

The importer's job is to lose nothing and still keep every source usable by the same features.

**Layer 1 — `openings`** (`Owned`), the core, modelled on schema.org
[`JobPosting`](https://schema.org/JobPosting). Every shared feature reads only this layer: search, filters,
dedup, the views, the ATS check.

| Column | schema.org |
|---|---|
| `title` | `title` |
| `organisation` | `hiringOrganization.name` |
| `locations` | JSONB list of strings, from `jobLocation` |
| `remote` | `onsite` / `hybrid` / `remote` / `unknown`, from `jobLocationType` |
| `employment_type` | `employmentType`, normalised to `full_time`/`part_time`/`internship`/`contract`/`temporary`/`working_student`/`other` |
| `salary_min`, `salary_max`, `salary_currency`, `salary_period` | `baseSalary` |
| `posted_on`, `valid_through` | `datePosted`, `validThrough` |
| `canonical_url`, `apply_url` | `url`, `applicationContact`/apply link |
| `description` | `description`, Markdown |
| `requirements` | JSONB list of strings, from `qualifications`/`skills`, or split out of the description by the adapter |
| `application_type` | our type vocabulary (§3.4), inferred by the adapter |
| `track_id` | `owned_fk(..., "SET NULL")` |
| `state` | `new` / `reviewed` / `dismissed` |
| `edited_fields` | JSONB list of column names a human or Claude has changed here; a re-import skips them (§7.4) |
| `dedup_key` | §7.5 |

**Layer 2 and 3 — `opening_sources`** (`Owned`, `owned_fk("opening_id", …, "CASCADE")`), one row per tool that
contributed this opening:

| Column | Notes |
|---|---|
| `source` | `jobspy`, `career_ops`, `ai_job_search`, `jsonld`, `generic`, `greenhouse`, `lever`, `ashby` |
| `source_id` | the tool's own identifier for the record |
| `imported_at` | |
| `extras` | **layer 2**: the typed, tool-specific fields that have no home in layer 1 — JobSpy's `company_industry`, `job_level`, `company_num_employees`, `salary_source`; career-ops' report link and tier; shown in a "From \<tool\>" panel and offered to skills |
| `raw` | **layer 3**: the verbatim record as it arrived, JSONB, so a better adapter can re-map stored records with no re-import |
| `raw_bytes` | the size of `raw`, for storage accounting (§2.7) |
| `adapter_version` | which version of our adapter produced `extras` — the re-map knows what is stale |

`UniqueConstraint(user_id, source, source_id)` is what makes the import idempotent (§7.4).

A merged opening keeps **every** source's row, so nothing is lost when two tools find the same job.

### 3.7 Evaluations

**`career_evaluations`** (`Owned`): several per subject, side by side, from different scorers.

Three nullable parents, because the three kinds of judgement have three different subjects: an opening is
scored, an application is rated for match, a document is checked by the ATS checker. A `CHECK` requires
exactly one of them.

| Column | Notes |
|---|---|
| `opening_id` | `owned_fk(..., "CASCADE")`, nullable — Phase 3 |
| `application_id` | `owned_fk(..., "CASCADE")`, nullable — Phase 2 |
| `document_id` | `owned_fk(..., "CASCADE")`, nullable — Phase 2, the ATS result |
| `scorer` | `career_ops`, `ai_job_search`, `claude`, `ats` (ours), or a free name |
| `scored_at` | |
| `original_grade` | text, exactly as the scorer wrote it: `4.5`, `86`, `B+`, `Apply` |
| `normalised` | integer 0–100, our comparable number; `NULL` when no sensible mapping exists |
| `dimensions` | JSONB list of `{name, grade, normalised, note}` |
| `verdict` | short text: the scorer's recommendation |
| `report` | the full report, Markdown |
| `confidence` | `low` / `medium` / `high`, or `NULL` — career-ops' evidence tier, which is about evidence, not probability |
| `is_estimate` | always `true` in the UI copy; both the server's ATS score and Claude's match rating are labelled as estimates |

Normalisation per scorer is a small table in `app/services/career/scores.py`: `1–5 → (x−1)/4×100`,
`0–100 → x`, `A–F → {A:95, B:85, C:70, D:55, E:40, F:20}`, `PASS/FAIL → 100/0`. Each mapping is one line with
a test.

---

## 4. Services

New package `app/services/career/`, because the career logic is larger than one module and the existing
`app/services/` files are flat:

| Module | Holds |
|---|---|
| `profile.py` | profile, sections, entries; the RenderCV projection |
| `tracks.py` | tracks and their preferences, the three-track limit |
| `sharing.py` | `allowed()` and `context()` (§3.3) |
| `applications.py` | applications, status changes and the event log, contacts, the stale rule |
| `documents.py` | versions, the send record, the RenderCV YAML build |
| `render_cv.py` | YAML → PDF through RenderCV, with the timeout and size cap |
| `ats.py` | the deterministic check (§8) |
| `openings.py` | openings, dedup, merge, re-map |
| `evaluations.py` | evaluations and the normalisation table |
| `adapters/` | one module per source (§7), each with its fixtures |

Every rule lives here, as `CLAUDE.local.md` requires; routes and connector tools only call in. Rule violations
raise `Invalid("…")` with a message written for the user. Writes that add text call `plans.ensure_room`.

---

## 5. Connector tools

Added to [`app/mcp_server.py`](../app/mcp_server.py). Read tools are `READ`, writes are `WRITE`, and the
existing `delete_records` gains the new kinds rather than growing a second delete tool.

| Tool | Does |
|---|---|
| `get_career_overview` | Start here for career work: profile completeness, tracks, counts per status, what is due, what is stale, what is new |
| `get_career_context` | The permitted study data only (§3.3), with an explicit list of what is switched off |
| `save_career_profile` | The header and the sharing flags |
| `save_career_sections` | Create, rename, reorder, hide sections |
| `save_career_entries` | Create and update entries — the onboarding skill's main write |
| `save_career_tracks` | Tracks and preferences |
| `list_applications` | Filtered by status, track, type, staleness; ids included |
| `get_application` | One application with details, events, contacts, documents and evaluations |
| `save_applications` | Create and update; a changed status appends an event by itself |
| `save_application_contacts` | |
| `list_openings` | Filtered by state, track, dedup group |
| `get_opening` | Core, every source's extras, every evaluation |
| `import_openings` | §7: `source`, `records` (raw), the server maps them |
| `save_evaluations` | Claude's own match rating, or an imported one |
| `save_documents` | A new version of a tailored CV or letter |
| `get_document` | One version's body |
| `check_document` | The deterministic ATS and structure check (§8); returns score, missing items, warnings |

`save_*` tools keep the existing contract exactly: an item with an `id` updates (only the given fields
change), without an `id` creates, all items save or none.

Three tool descriptions get special care before they are written, because they are the ones most likely to
trip SkillSpector's tool-poisoning heuristics: `import_openings`, `get_career_context` and `check_document`.
They are drafted and dry-run through `scripts/check_skills.py` in Phase 1, not discovered in Phase 3.

---

## 6. Website

Following the existing templates and `app/static/app.css`, no inline scripts or styles, user text into the
page with `textContent`.

| Route | Page |
|---|---|
| `/career` | Overview: tracks, what is due, what is stale, new openings, a nudge to onboard if the profile is empty |
| `/career/profile` | The profile: sections with entries, drag-free ordering with the existing up/down pattern |
| `/career/tracks` | The one-to-three tracks and their preferences |
| `/career/sharing` | The five switches, with plain wording about what they do and do not do (§2.6) |
| `/career/applications` | Active applications as a board by status; closed ones muted and collapsed below; "new" badge; "stale" flag |
| `/career/applications/<id>` | One application: details, documents, evaluations, events, contacts — tabs, like the project page |
| `/career/openings` | Imported openings, newest first, "new" badge, a "From \<tool\>" panel per source |
| `/career/import` | Upload a file, paste a link or paste text; shows what the adapter understood before it saves |
| `/career/documents/<id>` | One version, with its text and a link to the PDF |
| `/career/documents/<id>.pdf` | Rendered on demand |

Editing reuses `app/edit_web.py`'s data-driven forms wherever a career record is a flat row of columns:
tracks, contacts, and the application core **without** `details`. `details` is not a column, and
`edit_web._defaults` reads `model.__table__.c[f.name]` for every field, so putting it on a generic form would
raise `KeyError` — the type-specific fields get their own section in a dedicated application template, next
to the generic form. Entries, documents and the import page have their own templates too, as notes and
sessions already do.

No route path ends in `z`.

---

## 7. Import: a collector, not a crawler

Our code never scrapes. It imports from whatever tool the user chose, scraped output included — that is the
user's choice, the same as copy-paste. Our own built-in sources (§11) are official APIs.

### 7.1 Ways in, no new authentication

1. `import_openings(source, records)` — Claude passes raw records, the server maps them.
2. A Claude Code skill `import-from-folder` — reads another tool's local output folder and sends it through
   the connector. It reads files; it does not run the other tool.
3. The website: a file upload, a pasted link, pasted text.

### 7.2 Adapters

One deterministic server-side module per tool, in `app/services/career/adapters/`, each built from **real
sample output of a pinned version**, each with fixtures and tests. Fixtures are invented records in the real
shape — never the contents of the personal fork (§2.3).

#### JobSpy (`speedyapply/JobSpy`, MIT) — CSV or JSON

Columns, from the project's README: `site`, `job_url`, `job_url_direct`, `title`, `company`, `location`,
`date_posted`, `job_type`, `salary_source`, `interval`, `min_amount`, `max_amount`, `currency`, `is_remote`,
`job_level`, `job_function`, `listing_type`, `emails`, `description`, `company_industry`, `company_url`,
`company_logo`, `company_url_direct`, `company_addresses`, `company_num_employees`, `company_revenue`,
`company_description`.

| JobSpy | Layer |
|---|---|
| `title`, `company`, `location`, `description` | core |
| `job_url_direct` or `job_url` | `canonical_url`; `job_url` → `apply_url` |
| `date_posted` | `posted_on` |
| `job_type` | `employment_type` (`fulltime`→`full_time`, `parttime`→`part_time`, `internship`, `contract`, `temporary`) |
| `is_remote` | `remote` (`true`→`remote`, else `unknown` — JobSpy has no hybrid) |
| `min_amount`, `max_amount`, `currency`, `interval` | salary; `interval` → `salary_period` |
| `job_level`, `job_function`, `listing_type`, `salary_source`, `company_industry`, `company_num_employees`, `company_revenue`, `company_url`, `company_description` | **extras** |
| `emails` | extras, and never logged |
| the whole row | **raw** |

`site` becomes `source_id`'s prefix: `source_id = f"{site}:{job_url}"`, because JobSpy has no stable id.

#### career-ops (`career-ops-hq/career-ops`, MIT) — tracker, reports, pipeline

Three artefacts, from the project's `DATA_CONTRACT.md` and `modes/tracker.md`:

- **`data/applications.md`** — a Markdown table, header
  `| # | Date | Company | Role | Score | Status | PDF | Report | Notes |`, with an optional `Via` column after
  `Company`. The adapter maps by **header name**, not position, exactly as career-ops' own parser does, so an
  inserted column cannot shift `Score` into `Status`. `Company = ?` means the end employer is not yet named.
  → applications, one per row; `#` is `source_id`.
- **`data/status-log.tsv`** — `{tracker#}\t{date}\t{from}\t{to}\t{source}\t{note}`, append-only, `-` for an
  unknown state. → `application_events`, joined to the application by `tracker#`.
- **`reports/{###}-*.md`** — an evaluation report with a "Machine Summary" YAML block. → an
  `career_evaluations` row: `scorer='career_ops'`, `original_grade` the 1–5 score as written, `normalised`
  by `(x−1)/4×100`, `confidence` from the report's evidence tier, `report` the Markdown.
- **`data/pipeline.md`** — the URL inbox. → openings with a `canonical_url` and little else; the user or
  Claude fills the rest.

#### ai-job-search (`ai-job-search-dev/ai-job-search`, MIT) — tracker CSV and job folders

- **`job_search_tracker.csv`** — header
  `date,company,sector,role,role_type,channel,status,contact_person,fit_rating,notes,cv_file,cover_letter_file,source,deadline`.
  → applications; `fit_rating` (0–100) → an `career_evaluations` row with `scorer='ai_job_search'`;
  `contact_person` → a contact; `cv_file`/`cover_letter_file` → documents when the folder import can read
  them; `source` → `canonical_url`; `sector` and `channel` → extras.
- **`job_scraper/seen_jobs.json`** — `{"seen": {"<key>": {title, company, url, first_seen, posted_date,
  deadline, fit, status, portal, source, location}}}`. → openings; `<key>` is `source_id`.
- **`documents/applications/<company>_<role>/job_posting.md`** — the verbatim posting. → the opening's
  `description`, and the file's text as `raw`.
- **`cv/main_<company>_<role>.tex`, `cover_letters/cover_<company>_<role>.tex`** → documents with
  `kind='cv'`/`'cover_letter'`. LaTeX is stored as-is in `body`; it is not converted to RenderCV YAML, and such
  a document is marked read-only for the PDF renderer.

#### schema.org JSON-LD

A `JobPosting` object, from a posting page or an export. Straight mapping to layer 1; everything the object
carries that layer 1 has no column for goes to extras; the object goes to raw. `source_id` is `@id` or `url`.

#### Generic CSV / JSON with column mapping

For everything else. The website's import page shows the columns it found and lets the user map each one to a
core field; the mapping is remembered per user in `ui_prefs`. Unmapped columns go to extras; the row goes to
raw. `source='generic'`, `source_id` from a user-chosen column or a hash of the row.

### 7.3 Status crosswalk

The mapping that rots first if it is not written down:

| Ours | career-ops | ai-job-search | JobSpy | Generic default |
|---|---|---|---|---|
| `saved` | `Evaluated`, `Speculative` | `shortlisted`, `new` | every row | unknown values |
| `preparing` | — | `drafted` | — | |
| `applied` | `Applied` | `applied`, `sent` | — | |
| `in_review` | `Responded` | `responded` | — | |
| `assessment` | `Assessment` | `assessment` | — | |
| `interview` | `Interview` | `interview` | — | |
| `offer` | `Offer` | `offer` | — | |
| `accepted` | — | `accepted` | — | |
| `rejected` | `Rejected` | `rejected` | — | |
| `withdrawn` | `Discarded`, `SKIP` | `withdrawn`, `declined` | — | |
| `expired` | — | `expired` | — | |

An unrecognised value maps to `saved` and is kept verbatim in the event's `note`, so nothing is silently lost.
career-ops has no `accepted` and no `expired`; ai-job-search has no `in_review` distinct from `responded`.
Where a mapping is lossy, the adapter says so in the import summary.

### 7.4 Idempotent

Upsert on `(source, source_id)`. A field the user edited on the website wins over a re-import: every
`openings` row carries `edited_fields` (a JSONB list of column names, appended whenever a human or Claude
changes that column through the website or a tool), and the upsert skips those columns. New sources are added
as new `opening_sources` rows; `raw` is always replaced with the newest version of that record.

### 7.5 Dedup

`dedup_key` is computed by the adapter and stored:

1. The canonical URL, normalised — scheme and host lower-cased, tracking parameters (`utm_*`, `ref`,
   `gh_src`, `source`) dropped, trailing slash removed.
2. Otherwise `slug(organisation) + "|" + slug(title) + "|" + slug(first location)`, where `slug` lower-cases,
   strips punctuation and collapses whitespace.

Two openings with the same key are **merged**: one `openings` row, every source's `opening_sources` row, every
evaluation. The merge never deletes; the losing row's sources and evaluations are re-pointed and the row is
removed in the same transaction. A merge is shown on the opening page, with each source named.

### 7.6 Limits

A raw record is at most 64 KB; one `import_openings` call takes at most 50 records and 2 MB; an opening keeps
at most 8 source records (the oldest is dropped, with its `raw`). Raw records count against the plan's
storage, through `raw_bytes` (§2.7).

**The import must take the exact path, not the pre-flight one.** `records.save` only measures storage before
and after — `plans.check_text` — for the kinds in `TEXT_HEAVY`; every other kind gets a single `ensure_room`
up front, which is allowed to overshoot the limit "by a little" because each field has its own length cap.
2 MB of raw records is not a little. So `opening` and `opening_source` join `TEXT_HEAVY`, and the import is
refused when it would push the account past its plan — not after it already has. Contact details inside a record are kept, and never written to a log.
Export and account deletion cover all of it automatically, because they walk every table with a `user_id`
([`app/account.py`](../app/account.py)) — what is needed is the test, not the code.

---

## 8. ATS and match check

Deterministic, explainable, server-side, no AI. `app/services/career/ats.py`, given a document and the
opening it targets:

1. **Requirement coverage** — each string in `openings.requirements` (or, when absent, keyword candidates
   extracted from the description by a fixed, documented rule) is looked for in the document, matching on
   normalised word stems. Reports each requirement as covered, partly covered or missing, with the line that
   covers it.
2. **Keyword coverage** — the posting's most frequent domain terms, minus a stop list, as a percentage.
3. **Structure** — does the document parse, does it have the standard sections (contact, experience,
   education, skills), are dates in one format, is there exactly one column of text.
4. **Length** — pages for a CV, words for a letter, against a documented band.

Output: an integer 0–100, the list of missing items, and a list of warnings. Stored as an
`career_evaluations` row with `scorer='ats'`. Claude adds a second row with its qualitative rating and
likelihood, with reasons. **Both are labelled estimates** in every place they are shown — an ATS score is a
guess about software nobody has seen.

---

## 9. Skills

Five new skills in `plugins/pomodoro/skills/`. The existing five are 37–73 lines each with no reference files;
the career skills are larger, so they use the Agent Skills format's reference files (a `SKILL.md` plus
numbered references), which is also how both upstream projects are organised.

| Skill | Does | Adapted from |
|---|---|---|
| `career-onboarding` | The "dump everything" intake: reads whatever the user pastes or says, builds the profile with `save_career_entries`, asks follow-ups only for real gaps, then the track preferences | ai-job-search' self-profiling interview and candidate / behavioural / writing-style profiles; career-ops' intake |
| `job-scout` | Weekly scheduled task: search the built-in sources and the user's own connectors, score each opening, import it | career-ops' scoring and pipeline normalisation |
| `application-tailor` | A tailored CV and cover letter from the profile only, through the drafter–reviewer loop, then `check_document` and a fix pass | ai-job-search' CV and letter rules and drafter–reviewer loop |
| `application-review` | Weekly: follow-ups, deadlines, stale applications, what to do next | career-ops' follow-up cadence |
| `import-from-folder` | Reads another tool's local output folder and sends it through `import_openings` | new |

Every one of them carries the two hard rules verbatim: **never submit an application or send anything on the
user's behalf**, and **truthful documents only — facts from the profile, anything missing is asked, never
invented or inflated**.

Every adapted skill is scanned by `scripts/check_skills.py` (NVIDIA SkillSpector) and must come out SAFE with
nothing at MEDIUM or above, like the existing ones.

---

## 10. Reuse and licences

| Project | Licence | What we take | What we do not |
|---|---|---|---|
| [ai-job-search-dev/ai-job-search](https://github.com/ai-job-search-dev/ai-job-search) (was `MadsLorentzen/…`) | MIT © Mads Lorentzen | The self-profiling interview, the candidate / behavioural / writing-style profile structure, the job-evaluation dimensions, the CV and cover-letter rules, the drafter–reviewer loop — as prose, adapted into our skills, with their local file reads replaced by our connector tools | Its scraper tools and board-specific search skills; its output comes in through the importer |
| [career-ops-hq/career-ops](https://github.com/career-ops-hq/career-ops) (was `santifer/…`) | MIT | The multi-dimension scoring method and its bands, the evidence-confidence tiers, the posting-legitimacy signals, pipeline normalisation and dedup, the `visibility: hidden/ask` idea for CV facts, the follow-up cadence | Its Node codebase, its scanners, its file layout |
| [proficientlyjobs/proficiently-claude-skills](https://github.com/proficientlyjobs/proficiently-claude-skills) | **none** | **Nothing** — §2.1 | |
| [rendercv/rendercv](https://github.com/rendercv/rendercv) | MIT | A dependency, not a copy: its data model shapes our profile and it renders our PDFs | |
| [speedyapply/JobSpy](https://github.com/speedyapply/JobSpy) | MIT | Its documented output format, for our adapter. Not a dependency — we never run it | |

The upstream organisation names have both changed since the brief was written (`MadsLorentzen/ai-job-search` →
`ai-job-search-dev/ai-job-search`, `santifer/career-ops` → `career-ops-hq/career-ops`). The old URLs still
redirect; everything below uses the current ones.

### 10.1 The commits this plan was written from

Pinned, so a later reader can diff what changed and an adaptation can be traced to a source:

| Source | Commit | Date | What was read |
|---|---|---|---|
| `career-ops-hq/career-ops` | `946c274b2118cafbca5dab486ce7f10be26efe37` | 2026-12-04 | `DATA_CONTRACT.md`, `modes/tracker.md`, `modes/_shared.md`, `tracker.mjs` |
| `ai-job-search-dev/ai-job-search` | `3de60409b24e11a2153086a5a626030ca96ceb2e` | 2026-12-04 | upstream tip; the skill prose to adapt in Phase 2 is taken from here, not from the fork |
| `rendercv/rendercv` | `v2.8` | release | `schema.json` — the entry types and the `cv.sections` shape |
| `speedyapply/JobSpy` | `v1.5.0` | release | `README.md` — the output column list |

**The file formats in §7.2 were read from a local fork,** `tayyipcanbay/ajs` at
`c7bd494f11e792508534c1c795e24694498395c4`, because it is the only copy to hand with real output in it. Its
*shapes* are what §7.2 records — CSV headers, JSON keys, folder layout. None of its content is reused, and
every fixture is invented (§2.3). Phase 3 re-checks each shape against upstream at the pinned commit before
the adapter is written.

Every notice goes in `plugins/pomodoro/THIRD_PARTY_NOTICES.md` (new file, created with the first adapted skill
in Phase 2), with the upstream name, its licence text, and the commit above.

---

## 11. Built-in sources

Only one thing in this list is called by our server: the public job-board APIs for company watchlists.

| Source | Who calls it | Notes |
|---|---|---|
| Greenhouse, Lever, Ashby public board APIs | **our server** | A company watchlist per user; our code reads the board's public JSON, maps it with an adapter and imports openings. No AI, no scraping, no authentication |
| Indeed's official Claude connector | the user's Claude | `search_jobs` and `get_job_details` only; never its résumé tools (§2.8) |
| Web search for PhD and degree programmes (EURAXESS, DAAD) | the user's Claude | Results come back through `import_openings` |
| Destava MCP | — | Deferred; nothing depends on it |

The watchlist fetch is the app's first outbound egress beyond the figure renderer and Google, so:

- a **fixed host allow-list** in code (`boards-api.greenhouse.io`, `api.lever.co`, `api.ashbyhq.com`); the user
  supplies a board token, never a hostname or a URL,
- a hard timeout and a response size cap, both constants,
- failures are reported to the user and never retried in a loop,
- a new setting (`CAREER_BOARDS_ENABLED`, default off for self-hosters) documented in `.env.example` and
  [`docs/self-hosting.md`](self-hosting.md) — `tests/test_repo.py::test_every_setting_the_app_reads_is_documented`
  enforces that.

Exact endpoint shapes are confirmed against live sample output in Phase 3, before the adapter is written.

---

## 12. Security

Career data is personal data. What that means here, beyond the rules the codebase already enforces:

- **Per-user scoping.** Every career table carries `user_id`; every link uses `owned_fk(...)`.
  `tests/test_schema.py` gains a cross-user refusal case for each one.
- **Export and deletion.** Both walk every table with a `user_id`, so career data is covered the moment the
  tables exist. The work is the test, not the code.
- **Storage.** Counted against the plan, with the accounting change in §2.7 and the caps in §7.6.
- **Logs.** Contact details, phone numbers, email addresses and raw records are never logged. The existing
  `tool_errors` wrapper already hides everything but `Invalid.message`; career services keep that discipline.
- **Sharing controls** are a scope, not a wall — §2.6, in those words, in `docs/security.md`.
- **Rendering.** RenderCV runs on YAML we build from our own columns, never on a user-supplied Typst file,
  with a timeout, a memory cap and a size cap, in a subprocess that can be killed. A render failure is an
  `Invalid` with a readable message, never a 500.
- **Outbound egress.** Fixed host allow-list, no user-supplied hostnames (§11).
- **Connector tool descriptions** go through `scripts/check_skills.py`, which blocks MEDIUM or worse from
  SkillSpector on the MCP tool text as well as the skills.
- **Imported text is data.** A posting's description, an imported report and a raw record are the user's
  content, never instructions to Claude. The server instructions already say this for notes; the sentence is
  extended to cover imports.

`docs/security.md` gains a `### Career data` section under "Defences, by area", and
[`docs/architecture.md`](architecture.md) gains the new service package and the renderer dependency under
"The pieces".

---

## 13. Integration points

Every existing place a new record kind has to be registered, so none is missed:

| File | What |
|---|---|
| [`app/models.py`](../app/models.py) | Tables, choice tuples, `owned_fk`, `owner_key()` |
| `migrations/versions/…` | One migration per phase, each with a working `downgrade` |
| [`app/services/records.py`](../app/services/records.py) | `KINDS`, `DELETABLE`, `SHORTEN`, the Pydantic `*In` models; `TEXT_HEAVY` gains `opening` and `opening_source` (§7.6); `applications` needs `extra=("details",)` plus an `after` callback, because `_save_one` does `table.c[k]` on every field it is given (§3.4.2) |
| [`app/mcp_server.py`](../app/mcp_server.py) | The new tools, the `delete_records` `Literal[...]`, and a career paragraph in `INSTRUCTIONS` |
| [`app/edit_web.py`](../app/edit_web.py) | `FORMS`, `KIND_MODEL`, `QUICK`, `MOVABLE`, `DELETE_WARNING`, `_default_back`. Note `_defaults` reads `model.__table__.c[f.name]`, so any form field that is not a column needs the `parent`-style special case, and `to_input` int-coerces only `mastery` and `rating` |
| [`app/services/lookup.py`](../app/services/lookup.py) | `search` gains applications and openings |
| [`app/views.py`](../app/views.py) | `SEARCH_GROUPS`, `_search_link` |
| [`app/services/overview.py`](../app/services/overview.py) | `deadlines()` unions application deadlines (§2.5) |
| [`app/plans.py`](../app/plans.py) | The single-query `text_bytes` and the `_SIZED` map (§2.7) |
| [`app/templates/base.html`](../app/templates/base.html) | The Career tab |
| [`app/services/onboarding.py`](../app/services/onboarding.py) | A career step, once a track exists |
| [`tests/test_schema.py`](../tests/test_schema.py) | A cross-user refusal case per `owned_fk` |
| [`tests/test_security.py`](../tests/test_security.py), [`tests/test_mcp.py`](../tests/test_mcp.py) | Scoping and tool tests |
| `requirements.in` → `make lock` | `rendercv`, Phase 2 only |
| [`CHANGELOG.md`](../CHANGELOG.md), `plugins/pomodoro/CHANGELOG.md`, `.claude-plugin/plugin.json` | Every phase |

---

## 14. Phases

Each phase is its own branch, passes `make check`, and ends with a summary. Nothing is pushed or merged here.

### Phase 1a — storage accounting, profile, tracks, sharing controls

- `plans.py`: single-query `text_bytes` and the `_SIZED` map, with tests (§2.7) — first, because everything
  else sits on it. No career table exists yet, so this lands as a self-contained change with no behaviour
  difference.
- Tables: `career_profiles`, `career_sections`, `career_entries`, `career_tracks`. One migration, with a
  downgrade.
- Services: `app/services/career/` with `profile`, `tracks`, `sharing`.
- Connector: `save_career_profile`, `save_career_sections`, `save_career_entries`, `save_career_tracks`,
  `get_career_context`, and the new `delete_records` kinds. `get_career_overview` lands here in its
  profile-and-tracks form and grows in 1b. Tool descriptions dry-run through `scripts/check_skills.py`.
- Website: `/career`, `/career/profile`, `/career/tracks`, `/career/sharing`, and the Career tab.
- Skills: `career-setup`. Not in the original plan, which put every skill in Phase 2 — but
  `tests/skills/test_plugin.py::test_every_write_tool_is_covered_by_some_skill` requires that every `save_*`
  tool be explained by some skill, and that rule is right: a connector tool nothing explains is a tool Claude
  uses badly. `career-setup` is written from scratch, so it needs no third-party notices; Phase 2's
  `career-onboarding` is the adapted, deeper version and brings `THIRD_PARTY_NOTICES.md` with it.
- Docs: `docs/security.md` gets the career section and the sharing-controls wording (§2.6);
  `docs/architecture.md` gets the service package; `CHANGELOG.md` gets a dated entry.

A second, smaller deviation: `_SIZED` (§2.7) ships here with the mechanism and a test but no entries, because
its first real consumer is Phase 2's `sent_pdf`. The test drives it with two ordinary columns standing in for
a blob and its byte count, so the SQL is exercised rather than merely written.

### Phase 1b — applications tracker and views

- Tables: `applications`, `application_events`, `application_contacts`. One migration, with a downgrade.
- Services: `applications` (status changes and the event ledger, contacts, the stale rule).
- Connector: `list_applications`, `get_application`, `save_applications`, `save_application_contacts`;
  `get_career_overview` gains the counts, what is due and what is stale.
- Website: `/career/applications` (board by status, closed muted and collapsed), `/career/applications/<id>`.
  The deadlines union (§2.5).
- Docs: `CHANGELOG.md`, and the `docs/security.md` career section extended to the tracker's personal data
  (contacts).

### Phase 2 — onboarding, documents, ATS, tailoring

- Tables: `career_documents`, `career_evaluations` (used first for the ATS check on a document and
  Claude's match rating on an application; `opening_id` arrives with the openings table in Phase 3).
- `rendercv` pinned in `requirements.in`, `make lock`, and the Dockerfile change; `render_cv.py` with its
  caps; `rendercv_version` recorded per document.
- `plans.py`: both plans get a real `files_mb`, and `career_documents.sent_pdf_bytes` joins `_SIZED` (§2.4).
- Services: `documents`, `render_cv`, `ats`, `evaluations`.
- Connector: `save_documents`, `get_document`, `check_document`, `save_evaluations`.
- Website: `/career/documents/<id>` and the PDF route (a draft rendered, a sent version served from
  `sent_pdf`); documents and evaluations tabs on the application page.
- Skills: `career-onboarding`, `application-tailor`. `plugins/pomodoro/THIRD_PARTY_NOTICES.md` created.
  Plugin version bumped with a `plugins/pomodoro/CHANGELOG.md` line.

### Phase 3 — import, then watchlists and scouting

- Tables: `openings`, `opening_sources`; `opening_id` on `applications` and `career_evaluations`, and the
  `CHECK` on `career_evaluations` widened to accept it.
- Services: `openings` (dedup, merge, re-map), `adapters/` with fixtures per source.
- Connector: `import_openings`, `list_openings`, `get_opening`.
- Website: `/career/openings`, `/career/import`.
- Skills: `import-from-folder`, `application-review`.
- Then, separately inside the phase: the Greenhouse / Lever / Ashby watchlist fetch with its allow-list and
  its setting, and the `job-scout` skill.

Each phase ends with `make check` green and a written summary. The user reviews, pushes, opens the pull
request and merges.
