"""Create, update and delete for every kind of record (used by the Claude connector).

One rule set for all kinds:
- An item with an `id` updates that row; only the fields given change.
- An item without an `id` creates a row; its required fields must be there.
- Every id that points somewhere (course_id, project_id, topic_ids …) must be the user's own row.
- A call saves all its items or none of them.
"""

import json
import logging
import re
import uuid
from functools import lru_cache
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from decimal import Decimal
from typing import Annotated, Any, Callable, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete as sql_delete, func, inspect, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB

from app.models import (
    APPLICATION_CLOSED_STATUS, APPLICATION_CONTACT_ROLE, APPLICATION_STATUS, APPLICATION_TYPE, CAREER_ENTRY_TYPE,
    CAREER_VISIBILITY, COURSE_MODE, COURSE_STATUS, DEADLINE_STATUS, DEADLINE_TYPE, EXAM_TYPE, EXPERIMENT_STATUS,
    GRADE_SCALES, LEVEL, LOG_STATUS, LOG_TYPE, MILESTONE_STATUS, NOTE_KIND, NOTE_STATUS, PAPER_STATUS,
    PROJECT_KIND, PROJECT_STATUS, REMOTE_PREF, SALARY_PERIOD, TARGET_KIND, TARGET_PERIOD,
    Application, ApplicationContact, ApplicationEvent, CareerEntry, CareerSection, CareerTrack, Course, Deadline,
    Experiment, Goal, LogEntry, LogTopic, Milestone, Note, NoteTopic, Paper, Project, ProjectPaper, Requirement,
    Session, Target, Term, Topic, User,
)
from app.services.common import Invalid, iso, num, owned, today
from app.services.overview import profile as get_profile

log = logging.getLogger(__name__)
MAX_ITEMS = 50
REVIEW_GAP = {0: 1, 1: 2, 2: 5, 3: 12}   # mastery → days until the next review


# ---------- field types ----------

def _web_url(v: str | None) -> str | None:
    if v and not (v.startswith("https://") or v.startswith("http://")):
        raise ValueError("must start with https:// or http://")
    return v


def _color(v: str | None) -> str | None:
    if v and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
        raise ValueError("must look like #3b82f6")
    return v


Id = uuid.UUID
Name = Annotated[str, Field(min_length=1)]
Url = Annotated[str, Field(max_length=2000), AfterValidator(_web_url)]
Txt = Annotated[str, Field(max_length=50_000)]
LongTxt = Annotated[str, Field(max_length=200_000)]


def choice(values: tuple[str, ...]):
    return Literal[values]  # type: ignore[valid-type]


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: Id | None = Field(default=None, description="Give it to update that record; leave it out to create one.")


class TermIn(Item):
    name: Annotated[Name, Field(max_length=60)] | None = Field(None, description="e.g. 'WiSe 26/27'")
    starts_on: date | None = None
    ends_on: date | None = None
    lectures_start: date | None = None
    lectures_end: date | None = None
    break_start: date | None = None
    break_end: date | None = None
    notes: Txt | None = None


class RequirementIn(Item):
    name: Annotated[Name, Field(max_length=120)] | None = Field(None, description="A curriculum block, e.g. 'Mathematics electives'")
    required_credits: Annotated[Decimal, Field(ge=0, le=9999)] | None = None
    position: Annotated[int, Field(ge=0, le=100_000)] | None = None
    notes: Txt | None = None


class CourseIn(Item):
    name: Annotated[Name, Field(max_length=200)] | None = None
    term_id: Id | None = None
    requirement_id: Id | None = Field(None, description="Which curriculum block it counts toward")
    code: Annotated[str, Field(max_length=60)] | None = None
    credits: Annotated[Decimal, Field(ge=0, le=999)] | None = None
    status: choice(COURSE_STATUS) | None = None
    mode: choice(COURSE_MODE) | None = None
    exam_type: choice(EXAM_TYPE) | None = None
    exam_date: date | None = None
    grade: Annotated[Decimal, Field(ge=0, le=9999)] | None = None
    counts_for_gpa: bool | None = None
    attempt: Annotated[int, Field(ge=1, le=10)] | None = None
    risk: choice(LEVEL) | None = None
    lecturer: Annotated[str, Field(max_length=200)] | None = None
    materials_url: Url | None = Field(None, description="Link to the course folder (Drive, Moodle …)")
    color: Annotated[str, Field(max_length=7), AfterValidator(_color)] | None = None
    notes: Txt | None = None
    archived: bool | None = None


class TopicIn(Item):
    course_id: Id | None = Field(None, description="Required when creating")
    name: Annotated[Name, Field(max_length=300)] | None = None
    week: Annotated[int, Field(ge=0, le=100)] | None = None
    exam_weight: choice(LEVEL) | None = None
    mastery: Annotated[int, Field(ge=0, le=3)] | None = Field(None, description="0 not seen · 1 seen · 2 can explain · 3 exam-ready")
    last_reviewed: date | None = None
    next_review: date | None = None
    weak_points: Txt | None = None
    source: Annotated[str, Field(max_length=2000)] | None = Field(None, description="Where it is in the material, e.g. 'Script ch. 3, p. 41–48'")
    position: Annotated[int, Field(ge=0, le=100_000)] | None = None


class ProjectIn(Item):
    title: Annotated[Name, Field(max_length=300)] | None = None
    course_id: Id | None = Field(None, description="The course it counts as, if any")
    kind: choice(PROJECT_KIND) | None = None
    status: choice(PROJECT_STATUS) | None = None
    question: Txt | None = Field(None, description="The research question")
    supervisor: Annotated[str, Field(max_length=200)] | None = None
    collaborators: Txt | None = None
    starts_on: date | None = None
    target_on: date | None = None
    links: Annotated[list["LinkIn"], Field(max_length=30)] | None = None


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: Annotated[str, Field(max_length=200)] = ""
    url: Annotated[str, Field(min_length=1, max_length=2000), AfterValidator(_web_url)]


ProjectIn.model_rebuild()


class MilestoneIn(Item):
    project_id: Id | None = Field(None, description="Required when creating")
    title: Annotated[Name, Field(max_length=300)] | None = None
    description: Txt | None = None
    position: Annotated[int, Field(ge=0, le=100_000)] | None = None
    target_on: date | None = None
    status: choice(MILESTONE_STATUS) | None = None
    done_on: date | None = None


class PaperIn(Item):
    title: Annotated[Name, Field(max_length=2000)] | None = None
    authors: Annotated[str, Field(max_length=5000)] | None = None
    year: Annotated[int, Field(ge=1000, le=2200)] | None = None
    venue: Annotated[str, Field(max_length=300)] | None = None
    url: Url | None = None
    doi: Annotated[str, Field(max_length=200)] | None = None
    status: choice(PAPER_STATUS) | None = None
    rating: Annotated[int, Field(ge=1, le=5)] | None = None
    summary: Txt | None = None
    notes: Txt | None = None
    tags: Annotated[list[Annotated[str, Field(min_length=1, max_length=60)]], Field(max_length=30)] | None = None
    link_project_id: Id | None = Field(None, description="Link the paper to this project")
    why_relevant: Annotated[str, Field(max_length=2000)] | None = Field(None, description="Why it matters for link_project_id")
    unlink_project_id: Id | None = Field(None, description="Remove the paper's link to this project")


class ExperimentIn(Item):
    project_id: Id | None = Field(None, description="Required when creating")
    title: Annotated[Name, Field(max_length=300)] | None = None
    hypothesis: Txt | None = None
    setup: Txt | None = None
    status: choice(EXPERIMENT_STATUS) | None = None
    result: Txt | None = None
    results_url: Url | None = None
    started_on: date | None = None
    finished_on: date | None = None


class NoteIn(Item):
    title: Annotated[Name, Field(max_length=300)] | None = None
    course_id: Id | None = Field(None, description="A note belongs to a course or a project (or neither), never both")
    project_id: Id | None = None
    kind: choice(NOTE_KIND) | None = None
    number: Annotated[int, Field(ge=0, le=10_000)] | None = Field(None, description="Lecture or chapter number")
    note_date: date | None = None
    source_url: Url | None = None
    status: choice(NOTE_STATUS) | None = None
    body: LongTxt | None = Field(None, description=(
        "Markdown. Maths: $…$ inline, $$…$$ display (LaTeX). Code: ```python fences. "
        "Foldable: '::: solution [title]' / '::: hint' … ':::'. Boxes: ::: definition / theorem / example / note / warning. "
        "Figures: ```tikz [caption] fence with a TikZ/pgfplots picture (no \\documentclass); drawn on save."))
    topic_ids: Annotated[list[Id], Field(max_length=50)] | None = Field(None, description="Replaces the note's topics")


class DeadlineIn(Item):
    title: Annotated[Name, Field(max_length=300)] | None = None
    course_id: Id | None = None
    project_id: Id | None = None
    type: choice(DEADLINE_TYPE) | None = None
    due_on: date | None = Field(None, description="Required when creating")
    due_time: time | None = None
    confirmed: bool | None = Field(None, description="False = an estimate, not from an official source")
    status: choice(DEADLINE_STATUS) | None = None
    notes: Txt | None = None
    calendar_event_id: Annotated[str, Field(max_length=200)] | None = None


class LogIn(Item):
    title: Annotated[Name, Field(max_length=300)] | None = None
    occurred_on: date | None = Field(None, description="Default: today")
    course_id: Id | None = None
    project_id: Id | None = None
    experiment_id: Id | None = None
    type: choice(LOG_TYPE) | None = None
    minutes: Annotated[int, Field(ge=0, le=100_000)] | None = None
    score_pct: Annotated[Decimal, Field(ge=0, le=100)] | None = Field(None, description="Mock exams only")
    takeaways: Txt | None = Field(None, description="1–2 lines: what clicked, what didn't")
    body: LongTxt | None = None
    next_actions: Txt | None = None
    status: choice(LOG_STATUS) | None = None
    reviewed: bool | None = Field(None, description="True once Claude has gone through it with the user")
    topic_ids: Annotated[list[Id], Field(max_length=50)] | None = Field(None, description="Replaces the entry's topics")


class TargetIn(Item):
    kind: choice(TARGET_KIND) | None = Field(None, description=(
        "focus_minutes: minutes of focus · active_days: days with any study (weekly, max 7) · sessions_done: finished sessions"))
    period: choice(TARGET_PERIOD) | None = Field(None, description="day or week (weeks start on Monday)")
    amount: Annotated[int, Field(ge=1, le=10_000)] | None = Field(None, description="e.g. 600 focus minutes a week")
    starts_on: date | None = Field(None, description="Default: today. Earlier periods aren't counted.")
    archived: bool | None = None


# ---------- career ----------

Highlights = Annotated[list[Annotated[str, Field(min_length=1, max_length=2000)]], Field(max_length=40)]
Words = Annotated[list[Annotated[str, Field(min_length=1, max_length=120)]], Field(max_length=30)]

MAX_EXTRA_CHARS = 4000


def _bounded_extra(v: dict | None) -> dict | None:
    """An entry's `extra` is open-ended by design (RenderCV's entry types don't share a field list), so it
    needs its own size limit: every other field has one, and /mcp doesn't go through Flask's body cap."""
    if v is not None and len(json.dumps(v, default=str)) > MAX_EXTRA_CHARS:
        raise ValueError(f"is too long (at most {MAX_EXTRA_CHARS} characters in total)")
    return v


ExtraValue = (Annotated[str, Field(max_length=1000)]
              | Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=20)])
Extra = Annotated[dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")], ExtraValue],
                  Field(max_length=10), AfterValidator(_bounded_extra)]


class CareerSectionIn(Item):
    name: Annotated[Name, Field(max_length=120)] | None = Field(None, description="e.g. 'Education', 'Projects'")
    entry_type: choice(CAREER_ENTRY_TYPE) | None = Field(None, description=(
        "RenderCV's entry type for every entry in this section: education · experience · normal (projects, "
        "awards, anything dated with a name) · publication · one_line (skills, languages) · bullet · text"))
    position: Annotated[int, Field(ge=0, le=100_000)] | None = None
    hidden: bool | None = Field(None, description="Hidden sections stay in the profile but never reach a CV")


class CareerEntryIn(Item):
    section_id: Id | None = Field(None, description="Required when creating")
    position: Annotated[int, Field(ge=0, le=100_000)] | None = Field(None, description="Order within the section")
    title: Annotated[Name, Field(max_length=300)] | None = Field(None, description=(
        "The entry's main name: the institution, the company, the project or paper title, or a skill group"))
    subtitle: Annotated[str, Field(max_length=300)] | None = Field(None, description=(
        "The second line: the field of study, the job title, or the details of a one-line entry"))
    degree: Annotated[str, Field(max_length=60)] | None = Field(None, description="Education only, e.g. 'BSc'")
    start_date: date | None = None
    end_date: date | None = Field(None, description="Leave out while it is still going on")
    date_text: Annotated[str, Field(max_length=100)] | None = Field(None, description=(
        "Instead of a date range when one won't do, e.g. 'Summer 2025'"))
    location: Annotated[str, Field(max_length=200)] | None = None
    summary: Txt | None = Field(None, description="Markdown")
    highlights: Highlights | None = Field(None, description="The bullet points, in order. Replaces the old list.")
    extra: Extra | None = Field(None, description=(
        "Entry-type fields with no column of their own: authors, doi, journal, url for a publication. "
        "Lower-case keys, strings or lists of strings."))
    evidence: Txt | None = Field(None, description=(
        "What backs this claim — a repository, a grade, a reference. For the user and for honesty checks; "
        "never printed on a CV."))
    visibility: choice(CAREER_VISIBILITY) | None = Field(None, description=(
        "always (default) · ask (only with the user's OK for that application) · hidden (never on a CV)"))


class CareerTrackIn(Item):
    name: Annotated[Name, Field(max_length=120)] | None = Field(None, description="e.g. 'Quantum software'")
    position: Annotated[int, Field(ge=0, le=100_000)] | None = None
    archived: bool | None = Field(None, description="Archived tracks don't count toward the limit of three")
    roles: Txt | None = Field(None, description="The job titles or programmes aimed at")
    fields: Txt | None = None
    seniority: Annotated[str, Field(max_length=120)] | None = None
    locations: Words | None = None
    remote: choice(REMOTE_PREF) | None = None
    earliest_start: date | None = None
    latest_start: date | None = None
    salary_min: Annotated[Decimal, Field(ge=0, le=99_999_999)] | None = None
    salary_max: Annotated[Decimal, Field(ge=0, le=99_999_999)] | None = None
    salary_currency: Annotated[str, Field(max_length=3)] | None = Field(None, description="ISO code, e.g. EUR")
    salary_period: choice(SALARY_PERIOD) | None = None
    work_permit: Txt | None = Field(None, description=(
        "The user's own situation in their own words. Never guessed, never inferred from anything else."))
    languages: Annotated[list["LanguageIn"], Field(max_length=20)] | None = None
    company_types: Words | None = None
    notes: Txt | None = None


class LanguageIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    language: Annotated[str, Field(min_length=1, max_length=60)]
    level: Annotated[str, Field(max_length=40)] = ""


CareerTrackIn.model_rebuild()

SHARING = ("share_courses", "share_topics", "share_notes", "share_projects", "share_log")


class CareerHeaderIn(BaseModel):
    """What goes at the top of a CV. This is the model the connector gets: it has no sharing switches, so a
    tool call cannot widen what the career tools may read. Only the website (/career/sharing) can."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    full_name: Annotated[str, Field(max_length=200)] | None = None
    headline: Annotated[str, Field(max_length=200)] | None = Field(None, description="One line, e.g. 'MSc student, computer science'")
    summary: Txt | None = Field(None, description="Markdown. Replaces the old text.")
    email: Annotated[str, Field(max_length=320)] | None = Field(None, description="The address to put on a CV")
    phone: Annotated[str, Field(max_length=40)] | None = None
    location: Annotated[str, Field(max_length=200)] | None = None
    website: Url | None = None
    socials: Annotated[list["SocialIn"], Field(max_length=10)] | None = None


class CareerProfileIn(CareerHeaderIn):
    """The header plus the sharing switches. The website's model; never a tool's."""
    share_courses: bool | None = Field(None, description="Let the career tools read courses and grades")
    share_topics: bool | None = Field(None, description="Let the career tools read topics and mastery")
    share_notes: bool | None = Field(None, description="Let the career tools read notes")
    share_projects: bool | None = Field(None, description="Let the career tools read projects and papers")
    share_log: bool | None = Field(None, description="Let the career tools read the work log")


class SocialIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    network: Annotated[str, Field(min_length=1, max_length=40)] = Field(description="e.g. GitHub, LinkedIn, ORCID")
    username: Annotated[str, Field(min_length=1, max_length=120)]


CareerHeaderIn.model_rebuild()
CareerProfileIn.model_rebuild()


# ---------- applications ----------

class RefereeIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Annotated[str, Field(min_length=1, max_length=200)]
    role: Annotated[str, Field(max_length=120)] = ""
    email: Annotated[str, Field(max_length=320)] = ""
    asked_on: date | None = None
    sent_on: date | None = None


class DocumentStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Annotated[str, Field(min_length=1, max_length=200)]
    status: Annotated[str, Field(max_length=60)] = ""


class TestScoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    test: Annotated[str, Field(min_length=1, max_length=120)]
    score: Annotated[str, Field(max_length=60)] = ""
    taken_on: date | None = None


class InterviewStageIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Annotated[str, Field(min_length=1, max_length=200)]
    on: date | None = None
    format: Annotated[str, Field(max_length=120)] = ""
    done: bool = False


class PhdDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    supervisor: Annotated[str, Field(max_length=200)] = ""
    group: Annotated[str, Field(max_length=200)] = ""
    proposal: Txt = ""
    referees: Annotated[list[RefereeIn], Field(max_length=10)] = []
    funding: Annotated[str, Field(max_length=300)] = ""


class DegreeDetails(BaseModel):
    """master and bachelor applications."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    intake: Annotated[str, Field(max_length=60)] = Field("", description="e.g. 'Winter 2027/28'")
    required_documents: Annotated[list[DocumentStatusIn], Field(max_length=20)] = []
    test_scores: Annotated[list[TestScoreIn], Field(max_length=10)] = []
    tuition: Annotated[str, Field(max_length=120)] = ""


class FundedDetails(BaseModel):
    """scholarship and fellowship applications."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    funder: Annotated[str, Field(max_length=200)] = ""
    amount: Annotated[str, Field(max_length=120)] = ""
    duration: Annotated[str, Field(max_length=120)] = ""
    required_documents: Annotated[list[DocumentStatusIn], Field(max_length=20)] = []
    referees: Annotated[list[RefereeIn], Field(max_length=10)] = []


class JobDetails(BaseModel):
    """job, internship and working_student applications."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    salary_min: Annotated[Decimal, Field(ge=0, le=99_999_999)] | None = None
    salary_max: Annotated[Decimal, Field(ge=0, le=99_999_999)] | None = None
    salary_currency: Annotated[str, Field(max_length=3)] = ""
    salary_period: choice(SALARY_PERIOD) | None = None
    hours_per_week: Annotated[Decimal, Field(ge=0, le=80)] | None = None
    interview_stages: Annotated[list[InterviewStageIn], Field(max_length=10)] = []
    start_date: date | None = None


class OtherDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    notes: Txt = ""


# type -> the Pydantic model that validates `details` for it (§3.4.2 of docs/career-plan.md)
DETAILS_MODEL: dict[str, type[BaseModel]] = {
    "phd": PhdDetails, "master": DegreeDetails, "bachelor": DegreeDetails,
    "scholarship": FundedDetails, "fellowship": FundedDetails,
    "job": JobDetails, "internship": JobDetails, "working_student": JobDetails,
    "other": OtherDetails,
}
assert set(DETAILS_MODEL) == set(APPLICATION_TYPE)


class ApplicationIn(Item):
    track_id: Id | None = None
    organisation: Annotated[Name, Field(max_length=300)] | None = None
    position: Annotated[Name, Field(max_length=300)] | None = Field(None, description="The job title or programme name")
    type: choice(APPLICATION_TYPE) | None = None
    status: choice(APPLICATION_STATUS) | None = Field(None, description=(
        "saved → preparing → applied → in_review → assessment → interview → offer, then accepted/rejected/"
        "withdrawn/expired. The usual order, not a state machine: any transition is allowed. Changing it "
        "appends an event to the application's history by itself."))
    location: Annotated[str, Field(max_length=200)] | None = None
    remote: choice(REMOTE_PREF) | None = None
    url: Url | None = Field(None, description="The posting")
    apply_url: Url | None = Field(None, description="Where to actually apply, if different")
    deadline: date | None = None
    applied_on: date | None = None
    closed_on: date | None = None
    outcome: Txt | None = Field(None, description="What actually happened, in the user's words")
    is_new: bool | None = None
    notes: Txt | None = None
    details: dict[str, Any] | None = Field(None, description=(
        "Fields specific to `type`, validated against it: phd (supervisor, group, proposal, referees, "
        "funding) · master/bachelor (intake, required_documents, test_scores, tuition) · scholarship/"
        "fellowship (funder, amount, duration, required_documents, referees) · job/internship/working_student "
        "(salary_min, salary_max, salary_currency, salary_period, hours_per_week, interview_stages, "
        "start_date) · other (notes). Replaces the whole object; the type comes from the existing row when "
        "only details is sent, so change type first if you need to change both."))


class ApplicationContactIn(Item):
    application_id: Id | None = Field(None, description="Required when creating")
    name: Annotated[Name, Field(max_length=200)] | None = None
    role: choice(APPLICATION_CONTACT_ROLE) | None = None
    email: Annotated[str, Field(max_length=320)] | None = None
    phone: Annotated[str, Field(max_length=40)] | None = None
    link: Url | None = None
    notes: Txt | None = None


def _application_details(db: DB, user: User, app: Application, extra: dict) -> None:
    """Validate `details` against `type` and store the normalised dump. `app.type` already reflects this
    call's own change (if any): _save_one sets real columns, including type, before calling `after`."""
    if "details" not in extra:
        return
    model = DETAILS_MODEL[app.type]
    try:
        validated = model(**(extra["details"] or {}))
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(x) for x in first["loc"])
        raise Invalid(f"details.{loc}: {first['msg']}" if loc else f"details: {first['msg']}") from None
    app.details = validated.model_dump(mode="json")


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    institution: Annotated[str, Field(max_length=200)] | None = None
    programme: Annotated[str, Field(max_length=200)] | None = None
    total_credits: Annotated[Decimal, Field(ge=0, le=9999)] | None = None
    grade_scale: choice(GRADE_SCALES) | None = None
    passing_grade: Annotated[Decimal, Field(ge=0, le=9999)] | None = None
    gpa_target: Annotated[Decimal, Field(ge=0, le=9999)] | None = None
    context: Annotated[str, Field(max_length=20_000)] | None = Field(None, description="Markdown: rules, goals, anything Claude should remember. Replaces the old text.")
    timezone: Annotated[str, Field(max_length=64)] | None = Field(None, description="IANA name, e.g. Europe/Berlin")


# ---------- kinds ----------

@dataclass
class Kind:
    model: type
    schema: type[Item]
    required: tuple[str, ...]
    refs: dict[str, type] = field(default_factory=dict)
    topic_link: tuple[type, str] | None = None           # (link model, its column for this row)
    after: Callable[[DB, User, Any, dict], None] | None = None
    extra: tuple[str, ...] = ()                          # input fields that are not columns


def _paper_links(db: DB, user: User, paper: Paper, extra: dict) -> None:
    if extra.get("unlink_project_id"):
        pid = owned(db, Project, user, extra["unlink_project_id"]).id
        db.execute(sql_delete(ProjectPaper).where(ProjectPaper.user_id == user.id, ProjectPaper.project_id == pid,
                                                  ProjectPaper.paper_id == paper.id))
    if extra.get("link_project_id"):
        pid = owned(db, Project, user, extra["link_project_id"]).id
        link = db.get(ProjectPaper, (pid, paper.id))
        if link is None:
            db.add(ProjectPaper(user_id=user.id, project_id=pid, paper_id=paper.id, why_relevant=extra.get("why_relevant") or ""))
        elif extra.get("why_relevant") is not None:
            link.why_relevant = extra["why_relevant"]
    elif extra.get("why_relevant") is not None:
        raise Invalid("why_relevant needs link_project_id.")


def _links_to_json(db: DB, user: User, project: Project, extra: dict) -> None:
    if "links" in extra:
        project.links = [l.model_dump() if isinstance(l, BaseModel) else l for l in (extra["links"] or [])]


MAX_TRACKS = 3


def _track_rules(db: DB, user: User, track: CareerTrack, extra: dict) -> None:
    """At most three tracks going at once. A product limit, not a data one, so it lives here and not in a
    constraint: archiving a track frees a slot, and the number may well change."""
    if "languages" in extra:
        track.languages = [l.model_dump() if isinstance(l, BaseModel) else l for l in (extra["languages"] or [])]
    if track.archived:
        return
    active = db.scalar(select(func.count()).select_from(CareerTrack)
                       .where(CareerTrack.user_id == user.id, CareerTrack.archived.is_(False),
                              CareerTrack.id != track.id))
    if active + 1 > MAX_TRACKS:
        raise Invalid(f"At most {MAX_TRACKS} career tracks at a time. Archive one first.")


KINDS: dict[str, Kind] = {
    "term": Kind(Term, TermIn, ("name",)),
    "requirement": Kind(Requirement, RequirementIn, ("name",)),
    "course": Kind(Course, CourseIn, ("name",), refs={"term_id": Term, "requirement_id": Requirement}),
    "topic": Kind(Topic, TopicIn, ("course_id", "name"), refs={"course_id": Course}),
    "project": Kind(Project, ProjectIn, ("title",), refs={"course_id": Course}, after=_links_to_json, extra=("links",)),
    "milestone": Kind(Milestone, MilestoneIn, ("project_id", "title"), refs={"project_id": Project}),
    "paper": Kind(Paper, PaperIn, ("title",), after=_paper_links,
                  extra=("link_project_id", "why_relevant", "unlink_project_id")),
    "experiment": Kind(Experiment, ExperimentIn, ("project_id", "title"), refs={"project_id": Project}),
    "note": Kind(Note, NoteIn, ("title",), refs={"course_id": Course, "project_id": Project},
                 topic_link=(NoteTopic, "note_id")),
    "deadline": Kind(Deadline, DeadlineIn, ("title", "due_on"), refs={"course_id": Course, "project_id": Project}),
    "log_entry": Kind(LogEntry, LogIn, ("title",), refs={"course_id": Course, "project_id": Project, "experiment_id": Experiment},
                      topic_link=(LogTopic, "log_id")),
    "target": Kind(Target, TargetIn, ("kind", "period", "amount")),
    "career_section": Kind(CareerSection, CareerSectionIn, ("name",)),
    "career_entry": Kind(CareerEntry, CareerEntryIn, ("section_id", "title"), refs={"section_id": CareerSection}),
    "career_track": Kind(CareerTrack, CareerTrackIn, ("name",), after=_track_rules, extra=("languages",)),
    "application": Kind(Application, ApplicationIn, ("organisation", "position"), refs={"track_id": CareerTrack},
                        after=_application_details, extra=("details",)),
    "application_contact": Kind(ApplicationContact, ApplicationContactIn, ("application_id", "name"),
                               refs={"application_id": Application}),
}

# Deletable also: sessions and their goals. Not application_event: an append-only ledger has no delete tool.
DELETABLE = {**{k: v.model for k, v in KINDS.items()}, "session": Session, "goal": Goal}  # includes "target"
SHORTEN = ("body", "context")
TEXT_HEAVY = ("note", "log_entry")    # counted against the plan's storage


# ---------- helpers ----------

def dump(row) -> dict:
    out = {}
    for col in inspect(type(row)).columns:
        key = col.key
        if key == "user_id":
            continue
        v = getattr(row, key)
        if isinstance(v, uuid.UUID):
            v = str(v)
        elif isinstance(v, (date, time)):
            v = iso(v)
        elif isinstance(v, Decimal):
            v = num(v)
        elif key in ("created_at", "updated_at"):
            continue
        if key in SHORTEN and isinstance(v, str) and len(v) > 400:
            v = f"[{len(v)} characters]"
        out[key] = v
    return out


def _set_topics(db: DB, user: User, link: tuple[type, str], row_id, topic_ids) -> None:
    model, col = link
    db.execute(sql_delete(model).where(model.user_id == user.id, getattr(model, col) == row_id))
    for tid in dict.fromkeys(topic_ids or []):
        db.add(model(user_id=user.id, **{col: row_id}, topic_id=owned(db, Topic, user, tid).id))


def _save_one(db: DB, user: User, spec: Kind, item: Item, source: str = "web") -> dict:
    fields = item.model_dump(exclude_unset=True)
    rid = fields.pop("id", None)
    topic_ids = fields.pop("topic_ids", None) if spec.topic_link else None
    has_topics = spec.topic_link and "topic_ids" in item.model_fields_set
    extra = {k: getattr(item, k) for k in spec.extra if k in item.model_fields_set}
    for k in spec.extra:
        fields.pop(k, None)

    if rid is not None:
        row = owned(db, spec.model, user, rid)
        old_app_status = row.status if spec.model is Application else None
    else:
        missing = [k for k in spec.required if fields.get(k) in (None, "")]
        if missing:
            raise Invalid(f"New {spec.model.__tablename__[:-1].replace('_', ' ')} needs: {', '.join(missing)}.")
        row = spec.model(user_id=user.id)
        old_app_status = None
        if spec.model is LogEntry and fields.get("occurred_on") is None:
            fields["occurred_on"] = today(user)
        if spec.model is Target and fields.get("starts_on") is None:
            fields["starts_on"] = today(user)
        if spec.model is Application:
            fields["status_changed_on"] = today(user)       # even when status itself keeps its column default

    table = spec.model.__table__
    for k, v in fields.items():
        if k in spec.refs:
            v = None if v is None else owned(db, spec.refs[k], user, v).id
        if v is None and not table.c[k].nullable:
            if k in spec.required:
                raise Invalid(f"{k} can't be empty.")
            if table.c[k].type.python_type is str:
                v = ""
            elif table.c[k].type.python_type is list:
                v = []
            elif isinstance(table.c[k].type, JSONB):
                # A JSON column's empty value is whatever its default builds: [] for a list, {} for an object.
                arg = table.c[k].default.arg if table.c[k].default is not None else None
                v = arg() if callable(arg) else {}
            elif rid is None:
                continue                      # keep the column default
            else:
                raise Invalid(f"{k} can't be empty.")
        setattr(row, k, v)

    if spec.model is Target and row.kind == "active_days" and (row.period != "week" or row.amount > 7):
        raise Invalid("Study days are counted per week, at most 7.")
    if getattr(row, "course_id", None) and getattr(row, "project_id", None):
        raise Invalid("It belongs to a course or a project, not both.")
    if spec.model is Topic and fields.get("mastery") and "next_review" not in fields:
        row.next_review = _next_review(user, row.mastery)
    if spec.model is Milestone and "status" in fields:            # done_on follows the status unless given
        if row.status == "done" and row.done_on is None:
            row.done_on = today(user)
        elif row.status != "done" and not fields.get("done_on"):
            row.done_on = None
    if spec.model is Experiment and "status" in fields:
        if row.status != "planned" and row.started_on is None:
            row.started_on = today(user)
        if row.status in ("done", "failed", "abandoned") and row.finished_on is None:
            row.finished_on = today(user)
    if spec.model is Application and "status" in fields:
        row.status_changed_on = today(user)
        if row.status == "applied" and row.applied_on is None:
            row.applied_on = today(user)
        if row.status in APPLICATION_CLOSED_STATUS and row.closed_on is None:
            row.closed_on = today(user)
        if old_app_status is not None and old_app_status != row.status:
            db.add(ApplicationEvent(user_id=user.id, application_id=row.id, occurred_on=today(user),
                                    from_status=old_app_status, to_status=row.status, source=source))

    db.add(row)
    db.flush()
    if has_topics:
        _set_topics(db, user, spec.topic_link, row.id, topic_ids)
    if spec.after:
        spec.after(db, user, row, extra)
    db.flush()
    return dump(row)


def _commit(db: DB, work: Callable[[], Any]):
    try:
        result = work()
        db.commit()
        return result
    except IntegrityError as e:
        db.rollback()
        msg = str(e.orig) if e.orig else ""
        if "unique" in msg.lower() or "duplicate" in msg.lower():
            raise Invalid("That would duplicate an existing record (same name?).") from None
        raise Invalid("That breaks a rule of the data (for example a date order or a link).") from None
    except Exception:
        db.rollback()
        raise


# ---------- public ----------

def save(db: DB, user: User, kind: str, items: list[Item], source: str = "web") -> list[dict]:
    """source names who is writing ('web' or 'claude'); only applications' status-change events use it."""
    spec = KINDS[kind]
    if not items:
        raise Invalid("Nothing to save.")
    if len(items) > MAX_ITEMS:
        raise Invalid(f"At most {MAX_ITEMS} items per call.")
    def work():
        from app import plans                          # here, to keep imports one-way
        tracked = kind in TEXT_HEAVY
        if not tracked:
            plans.ensure_room(db, user)
        before = plans.text_bytes(db, user) if tracked else 0
        out = [_save_one(db, user, spec, it, source) for it in items]
        if tracked:
            plans.check_text(db, user, before)
        return out
    out = _commit(db, work)
    if kind == "note":
        _draw_figures(db, user, items, out)
    return out


def _draw_figures(db: DB, user: User, items: list[Item], out: list[dict]) -> None:
    """After the notes are saved: draw their ```tikz figures and report problems under "figures" for Claude.
    A failure here never undoes the save."""
    from app import figures
    for item, saved in zip(items, out):
        if item.body is None:                          # body unchanged: its figures are as they were
            continue
        try:
            result = figures.ensure(db, user, item.body, note_id=uuid.UUID(saved["id"]))
        except Exception:
            db.rollback()
            log.exception("drawing figures failed")
            result = {"problems": ["The figures couldn't be drawn right now. Save the note again to retry."]}
        if result:
            saved["figures"] = result


def delete(db: DB, user: User, kind: str, ids: list) -> int:
    model = DELETABLE.get(kind)
    if model is None:
        raise Invalid(f"Unknown kind {kind!r}.")
    if not ids or len(ids) > MAX_ITEMS:
        raise Invalid(f"Give 1–{MAX_ITEMS} ids.")

    def work():
        rows = [owned(db, model, user, i) for i in ids]
        for r in rows:
            db.delete(r)
        return len(rows)
    return _commit(db, work)


MAX_WEAK_POINTS = 20_000


def _next_review(user: User, mastery: int) -> date:
    return today(user) + timedelta(days=REVIEW_GAP.get(mastery, 2))


def review_topic(db: DB, user: User, topic_id, mastery: int, weak_point: str | None = None,
                 clear_weak_points: bool = False) -> dict:
    """Record a practice result: sets mastery, last reviewed = today, and the next review date.

    Spacing: mastery 1 → 2 days, 2 → 5 days, 3 → 12 days. A drop in mastery → review tomorrow.
    """
    if not 0 <= mastery <= 3:
        raise Invalid("mastery is 0–3.")
    if weak_point and len(weak_point) > 2000:
        raise Invalid("weak_point is too long.")
    if weak_point:
        from app import plans                          # here, to keep imports one-way
        plans.ensure_room(db, user)                  # adding text counts against storage; a bare result doesn't

    def work():
        t = owned(db, Topic, user, topic_id)
        dropped = mastery < t.mastery
        t.mastery = mastery
        t.last_reviewed = today(user)
        t.next_review = today(user) + timedelta(days=1) if dropped else _next_review(user, mastery)
        if clear_weak_points:
            t.weak_points = ""
        if weak_point:
            line = f"- {today(user).isoformat()}: {weak_point.strip()}"
            t.weak_points = f"{t.weak_points.rstrip()}\n{line}".strip() if t.weak_points else line
            if len(t.weak_points) > MAX_WEAK_POINTS:     # keep the newest lines; older ones drop off the top
                t.weak_points = t.weak_points[-MAX_WEAK_POINTS:].split("\n", 1)[-1]
        db.flush()
        return dump(t)
    return _commit(db, work)


@lru_cache(maxsize=1)
def _timezones() -> frozenset:
    from zoneinfo import available_timezones
    return frozenset(available_timezones())


def save_career_profile(db: DB, user: User, data: CareerHeaderIn) -> dict:
    """The career header, and the sharing switches when the caller is allowed to set them.

    A CareerHeaderIn carries no switches at all, so the connector's tool simply cannot change them; the
    website passes a CareerProfileIn. The type is the enforcement, not a rule written in a description.
    """
    from app.services.career import profile as career_profile
    fields = data.model_dump(exclude_unset=True)
    socials = fields.pop("socials", None)

    def work():
        from app import plans
        plans.ensure_room(db, user)
        p = career_profile.get(db, user)
        for k, v in fields.items():
            if v is None and k not in SHARING:
                v = ""
            if v is None:
                raise Invalid(f"{k} is on or off, not empty.")
            setattr(p, k, v)
        if socials is not None:
            p.socials = [s.model_dump() if isinstance(s, BaseModel) else s for s in socials]
        db.flush()
        return career_profile.as_dict(p)
    return _commit(db, work)


def save_profile(db: DB, user: User, data: ProfileIn) -> dict:
    fields = data.model_dump(exclude_unset=True)
    if "timezone" in fields and fields["timezone"] not in _timezones():     # a fixed list: never a file path
        raise Invalid("Unknown timezone. Use an IANA name like Europe/Berlin.")

    def work():
        p = get_profile(db, user)
        for k, v in fields.items():
            if k == "timezone":
                user.timezone = v
                continue
            if v is None and k in ("institution", "programme", "context"):
                v = ""
            if v is None and k == "grade_scale":
                raise Invalid("grade_scale can't be empty.")
            setattr(p, k, v)
        db.flush()
        return {**dump(p), "timezone": user.timezone}
    return _commit(db, work)
