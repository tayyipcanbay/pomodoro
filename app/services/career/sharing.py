"""What the career tools may read of the study data.

**This is a scope, not a wall.** One Claude connection holds one OAuth grant with one scope, so any skill in
the same conversation can still call get_course or get_note directly, exactly as the study skills do. What
these switches decide is what the *career* tools return, and therefore what a career skill reads by default
and may cite in a document or an evaluation. See docs/security.md.

Every category is off until the user turns it on, on /career/sharing or through save_career_profile.
"""

from sqlalchemy.orm import Session as DB

from app.models import User
from app.services.common import Invalid

# category -> (the column on career_profiles, what the user sees)
CATEGORIES: dict[str, tuple[str, str]] = {
    "courses": ("share_courses", "Courses and grades"),
    "topics": ("share_topics", "Topics and how well you know them"),
    "notes": ("share_notes", "Notes"),
    "projects": ("share_projects", "Projects and papers"),
    "log": ("share_log", "Your work log"),
}


def allowed(db: DB, user: User) -> set[str]:
    """The categories the career tools may read right now."""
    from app.services.career import profile as career_profile
    p = career_profile.get(db, user)
    return {name for name, (column, _) in CATEGORIES.items() if getattr(p, column)}


def require(db: DB, user: User, category: str) -> None:
    """Refuse a career read of a category the user has not shared, with a message that says how to share it."""
    if category not in CATEGORIES:
        raise Invalid(f"Unknown category {category!r}.")
    if category not in allowed(db, user):
        label = CATEGORIES[category][1]
        raise Invalid(f"'{label}' is not shared with the career assistant. The user can turn it on under "
                      "Career → Sharing, or ask you to.")


def state(db: DB, user: User) -> list[dict]:
    """Every category with its label and whether it is on — for the page and for the tools' own answer."""
    on = allowed(db, user)
    return [{"category": name, "label": label, "shared": name in on}
            for name, (_, label) in CATEGORIES.items()]


def context(db: DB, user: User, categories: list[str] | None = None) -> dict:
    """The permitted study data, and an honest list of what was left out.

    Asking for a category that is off is not an error here: the answer says it is off, so Claude can tell the
    user what to switch on instead of failing the whole call.
    """
    from app.services import overview as O
    from app.services.lookup import log as log_entries, topics as list_topics

    wanted = set(categories) if categories else set(CATEGORIES)
    unknown = sorted(wanted - set(CATEGORIES))
    if unknown:
        raise Invalid(f"Unknown categories: {', '.join(unknown)}. "
                      f"Pick from: {', '.join(CATEGORIES)}.")
    on = allowed(db, user)
    give = wanted & on
    out: dict = {
        "shared": sorted(give),
        "not_shared": sorted(wanted - on),
        "note": ("Categories under not_shared are switched off by the user. Don't work around it: ask them to "
                 "turn it on under Career → Sharing if you need it."),
    }
    if "courses" in give:
        out["courses"] = O.curriculum(db, user)
    if "topics" in give:
        out["topics"] = list_topics(db, user)
    if "notes" in give:
        # The list, not the bodies: a career skill decides which notes are worth reading, then asks get_note.
        out["notes"] = O.notes_list(db, user)
    if "projects" in give:
        out["projects"] = O.projects(db, user)
        out["papers"] = O.papers(db, user)
    if "log" in give:
        out["log"] = log_entries(db, user, None, None, None, None, False, 50)
    return out
