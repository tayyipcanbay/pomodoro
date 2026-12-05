"""The career profile: its sections and entries, and the RenderCV projection.

The profile is shaped like a RenderCV CV on purpose (https://docs.rendercv.com): a header plus named
sections, each holding entries of one entry type. A tailored CV is then a filtered copy of the profile
rather than a translation of it.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DB

from app.models import CAREER_ENTRY_TYPE, CareerEntry, CareerProfile, CareerSection, User
from app.services.common import iso, owned

# What a new profile starts with: the sections almost every early-career CV has, in the usual order, with the
# RenderCV entry type that fits. The user renames, reorders, hides and adds; nothing here is fixed.
STARTER_SECTIONS = (
    ("Education", "education"),
    ("Experience", "experience"),
    ("Projects", "normal"),
    ("Skills", "one_line"),
    ("Languages", "one_line"),
    ("Certificates", "normal"),
    ("Publications", "publication"),
    ("Awards", "normal"),
    ("Volunteering", "experience"),
)

# Which fields each entry type actually uses, so the website shows the right ones and a CV is built from the
# right ones. RenderCV's own entry models, narrowed to the columns we keep.
ENTRY_FIELDS: dict[str, tuple[str, ...]] = {
    "education": ("title", "subtitle", "degree", "dates", "location", "summary", "highlights"),
    "experience": ("title", "subtitle", "dates", "location", "summary", "highlights"),
    "normal": ("title", "dates", "location", "summary", "highlights"),
    "publication": ("title", "dates", "summary", "extra"),
    "one_line": ("title", "subtitle"),
    "bullet": ("title",),
    "text": ("summary",),
}
assert set(ENTRY_FIELDS) == set(CAREER_ENTRY_TYPE)

# Which keys an entry's `extra` may carry, per entry type. Anything else is dropped on the way out, so a
# stale key from an old import can never reach a CV.
EXTRA_KEYS: dict[str, tuple[str, ...]] = {
    "publication": ("authors", "doi", "journal", "url"),
}

LABEL = {"education": "Education", "experience": "Experience", "normal": "Dated entries",
         "publication": "Publications", "one_line": "One line each", "bullet": "Bullet points",
         "text": "Free text"}


def get(db: DB, user: User) -> CareerProfile:
    """The user's career profile, created empty the first time it is asked for (like the study profile)."""
    p = db.get(CareerProfile, user.id)
    if p is None:
        p = CareerProfile(user_id=user.id)
        db.add(p)
        db.commit()
    return p


def as_dict(p: CareerProfile) -> dict:
    return {
        "full_name": p.full_name, "headline": p.headline, "summary": p.summary, "email": p.email,
        "phone": p.phone, "location": p.location, "website": p.website, "socials": p.socials or [],
        "sharing": {k.removeprefix("share_"): getattr(p, k)
                    for k in ("share_courses", "share_topics", "share_notes", "share_projects", "share_log")},
        "onboarded_at": iso(p.onboarded_at),
    }


def entry_dict(e: CareerEntry) -> dict:
    """One entry as stored. `extra` is narrowed to the keys its type uses only on the way to a CV
    (see _cv_entry), so nothing the user typed disappears from the editor."""
    return {
        "id": str(e.id), "section_id": str(e.section_id), "position": e.position, "title": e.title,
        "subtitle": e.subtitle, "degree": e.degree, "start_date": iso(e.start_date), "end_date": iso(e.end_date),
        "date_text": e.date_text, "location": e.location, "summary": e.summary,
        "highlights": e.highlights or [], "extra": e.extra or {}, "evidence": e.evidence,
        "visibility": e.visibility,
    }


def sections(db: DB, user: User, include_hidden: bool = True) -> list[dict]:
    """Every section with its entries, in display order."""
    q = select(CareerSection).where(CareerSection.user_id == user.id)
    if not include_hidden:
        q = q.where(CareerSection.hidden.is_(False))
    rows = db.scalars(q.order_by(CareerSection.position, CareerSection.name)).all()
    by_section: dict = {s.id: [] for s in rows}
    if rows:
        entries = db.scalars(select(CareerEntry)
                             .where(CareerEntry.user_id == user.id, CareerEntry.section_id.in_(by_section))
                             .order_by(CareerEntry.position, CareerEntry.title)).all()
        for e in entries:
            by_section[e.section_id].append(entry_dict(e))
    return [{"id": str(s.id), "name": s.name, "entry_type": s.entry_type, "position": s.position,
             "hidden": s.hidden, "fields": list(ENTRY_FIELDS[s.entry_type]), "entries": by_section[s.id]}
            for s in rows]


def section_detail(db: DB, user: User, section_id) -> dict:
    s = owned(db, CareerSection, user, section_id)
    entries = db.scalars(select(CareerEntry)
                         .where(CareerEntry.user_id == user.id, CareerEntry.section_id == s.id)
                         .order_by(CareerEntry.position, CareerEntry.title)).all()
    return {"id": str(s.id), "name": s.name, "entry_type": s.entry_type, "hidden": s.hidden,
            "fields": list(ENTRY_FIELDS[s.entry_type]), "entries": [entry_dict(e) for e in entries]}


def counts(db: DB, user: User) -> dict:
    """How full the profile is, for the overview and the nudge on the Career page."""
    n_sections = db.scalar(select(func.count()).select_from(CareerSection).where(CareerSection.user_id == user.id))
    n_entries = db.scalar(select(func.count()).select_from(CareerEntry).where(CareerEntry.user_id == user.id))
    without_evidence = db.scalar(select(func.count()).select_from(CareerEntry)
                                 .where(CareerEntry.user_id == user.id, CareerEntry.evidence == ""))
    return {"sections": n_sections, "entries": n_entries, "entries_without_evidence": without_evidence}


def ensure_starter_sections(db: DB, user: User) -> list[CareerSection]:
    """Give an empty profile the usual sections, so onboarding has somewhere to put things. Does nothing once
    the user has any section of their own."""
    existing = db.scalar(select(func.count()).select_from(CareerSection).where(CareerSection.user_id == user.id))
    if existing:
        return []
    made = [CareerSection(user_id=user.id, name=name, entry_type=kind, position=i)
            for i, (name, kind) in enumerate(STARTER_SECTIONS)]
    db.add_all(made)
    db.commit()
    return made


def for_cv(db: DB, user: User, include_ask: bool = False) -> dict:
    """The profile as RenderCV's data model, with hidden entries and hidden sections left out.

    This is the only place that turns the profile into CV input, so there is one answer to "what would go on
    a CV". Phase 2 renders it; nothing here writes a file.
    """
    p = get(db, user)
    allowed = {"always"} | ({"ask"} if include_ask else set())
    out_sections = {}
    for s in sections(db, user, include_hidden=False):
        kept = [_cv_entry(s["entry_type"], e) for e in s["entries"] if e["visibility"] in allowed]
        if kept:
            out_sections[s["name"]] = kept
    cv = {"name": p.full_name, "location": p.location, "email": p.email, "phone": p.phone,
          "website": p.website,
          "social_networks": [{"network": x.get("network", ""), "username": x.get("username", "")}
                              for x in (p.socials or []) if x.get("network") and x.get("username")],
          "sections": out_sections}
    return {"cv": {k: v for k, v in cv.items() if v}}


def _cv_entry(entry_type: str, e: dict) -> dict:
    """One entry in RenderCV's shape for its type. Only the fields that type uses, only non-empty ones."""
    dates = {"start_date": e["start_date"], "end_date": e["end_date"]} if e["start_date"] else {}
    if e["date_text"]:
        dates = {"date": e["date_text"]}
    extra = {k: v for k, v in (e["extra"] or {}).items() if k in EXTRA_KEYS.get(entry_type, ())}
    shapes = {
        "education": {"institution": e["title"], "area": e["subtitle"], "degree": e["degree"],
                      "location": e["location"], "summary": e["summary"], "highlights": e["highlights"], **dates},
        "experience": {"company": e["title"], "position": e["subtitle"], "location": e["location"],
                       "summary": e["summary"], "highlights": e["highlights"], **dates},
        "normal": {"name": e["title"], "location": e["location"], "summary": e["summary"],
                   "highlights": e["highlights"], **dates},
        "publication": {"title": e["title"], "summary": e["summary"], **extra, **dates},
        "one_line": {"label": e["title"], "details": e["subtitle"]},
        "bullet": {"bullet": e["title"]},
        "text": e["summary"],
    }
    shape = shapes[entry_type]
    if isinstance(shape, str):
        return shape
    return {k: v for k, v in shape.items() if v not in (None, "", [], {})}
