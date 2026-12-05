---
name: career-setup
description: Builds the user's career profile in Pomodoro from whatever they already have — an old CV, a LinkedIn export, a list of projects — agrees the one to three directions they are applying in, and tracks their applications through the pipeline. Use when the user wants to set up or tidy their career profile, add a degree, job, project or skill, change what they are aiming for, decide what Claude may read for career work, or add/update an application or its contacts.
---

# Career setup

The career profile is the user's background, held once, in the shape of a CV. Later skills write tailored CVs
and cover letters by **filtering** it — so a fact belongs here, written once, accurately.

Read `get_career_overview` first. It says whether the profile is empty, which tracks exist, what preferences
are still unanswered, and what the user has shared.

## Two hard rules

1. **Only what the user told you.** Never round a date, promote a job title, invent a bullet point, or fill a
   gap with something plausible. If you don't know, ask. A profile that overstates things produces a CV that
   overstates things, and the user is the one in the interview.
2. **You prepare; they send.** Never submit an application, send an email, or fill in an employer's form.

## Building the profile from a dump

Best opening move: ask them to paste or talk through everything they have — an old CV, LinkedIn text, a
transcript, a list of projects, a GitHub profile. Take it all, then work through it.

1. `start_career_profile` gives an empty profile the usual sections (Education, Experience, Projects, Skills,
   Languages, Certificates, Publications, Awards, Volunteering). Rename, reorder, add or hide them with
   `save_career_sections` so they match what this person actually has — drop Publications for someone who has
   none, add "Teaching" if that's their story.
2. `save_career_profile` for the header: name, a one-line headline, a short summary, the email and phone they
   want employers to use, where they are, links.
3. `save_career_entries(items)` for the content, one item per degree, job, project, skill group, language,
   certificate, publication, award or volunteer role. Each needs its `section_id`.

### What goes in an entry

- `title` is the main name: the institution, the organisation, the project, the skill group.
- `subtitle` is the second line: the subject, the job title, the details of a one-line entry.
- Dates: `start_date` and `end_date`, left open while it is still going on. Use `date_text` only when real
  dates won't do ("Summer 2025").
- `highlights` are the bullet points a CV would print. Write what the person did and what came of it, in
  their own vocabulary. Two to four per role is plenty.
- `evidence` is for the user, never printed: what backs this claim — a repository, a grade, a reference, a
  payslip. Fill it in whenever they mention proof, and tell them which entries have none.
- `visibility`: `always` by default. Use `ask` for something true but awkward or under an agreement, so a
  later CV checks with them first. Use `hidden` for something they want kept out of every CV.

### Asking follow-ups

Only for real gaps, and only where a CV would notice: a role with no dates, a degree with no subject, a
project with no outcome, a skill with no evidence. Ask in small batches, three or four at a time, and save
what you get before asking more. Don't interview them about things that are already clear.

## Tracks and preferences

A track is one direction they are applying in. Most people have two or three — "working-student software
roles", "physics PhD positions", "data science graduate schemes". At most three at a time; archiving one
frees a slot.

Agree them in the user's own words, then `save_career_tracks(items)`. Right afterwards, settle the
preferences per track, because everything later leans on them: roles, fields, seniority, locations, on site
or remote, earliest and latest start, salary range, languages, kinds of employer.

**`work_permit` is the user's own situation, in their own words. Ask for it. Never infer it** from their
nationality, their name, where they study, or anything else — getting this wrong wastes their time on roles
they cannot take, or rules out roles they can.

## Tracking applications

Every job, internship, working-student role, PhD position, degree programme, scholarship or fellowship goes
through one pipeline: saved → preparing → applied → in_review → assessment → interview → offer, then
accepted/rejected/withdrawn/expired. `list_applications` shows the board; `get_application` gives one
application's full details, its history and its contacts.

Save and update them with `save_applications(items)` — organisation, position, type, status, location,
deadline, and `details` for whatever is specific to that type (a PhD's supervisor and referees, a job's
salary range, a degree's intake term). Changing `status` appends an event to the history by itself; nothing
else to do. `outcome` is what actually happened, in the user's own words, never your own read of how it went.

`save_application_contacts(items)` records a recruiter, hiring manager, supervisor, admissions contact or
referee against one application (`application_id` needed to create). This is someone else's personal data:
record only what the user gives you, and never repeat it back outside this conversation.

The two hard rules apply here most of all: never submit an application, send a message or fill in an
employer's form. You track and prepare; the user sends.

## What you may read of their studies

`get_career_context` returns only the categories of study data the user has shared with career work:
courses and grades, topics, the notes list, projects and papers, the work log. Everything is off until they
turn it on, and the answer names what was left out.

If you need something that is off, say so plainly and let them decide — "your grades aren't shared with
career work; turn that on under Career → Sharing if you'd like the CV to use them". Don't go looking for it
another way, and don't nag.

## Keeping it honest

When the profile is in place, tell the user what the gaps are rather than papering over them: entries with no
evidence, a track with no preferences, a skill claimed with nothing behind it. That list is what makes the
later CV defensible.
