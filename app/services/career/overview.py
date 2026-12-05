"""One read to start career work from: how complete the profile is, the tracks, and what is shared."""

from sqlalchemy.orm import Session as DB

from app.models import User
from app.services.career import profile as career_profile, sharing, tracks as career_tracks
from app.services.common import today


def overview(db: DB, user: User) -> dict:
    p = career_profile.get(db, user)
    counts = career_profile.counts(db, user)
    active = career_tracks.listing(db, user, include_archived=False)
    return {
        "user": {"name": user.name, "email": user.email, "today": today(user).isoformat()},
        "profile": {**career_profile.as_dict(p), **counts},
        "profile_is_empty": counts["entries"] == 0,
        "tracks": active,
        "tracks_missing_preferences": career_tracks.missing_preferences(db, user),
        "sharing": sharing.state(db, user),
        "next_step": _next_step(counts, active),
    }


def _next_step(counts: dict, active: list[dict]) -> str:
    """One sentence for the Career page and for Claude: the single most useful thing to do next."""
    if counts["entries"] == 0:
        return "The profile is empty. Run career-onboarding: the user pastes or talks through their background."
    if not active:
        return "No career track yet. Agree on one to three with the user, then save them."
    if counts["entries_without_evidence"]:
        return (f"{counts['entries_without_evidence']} profile entries have no evidence noted. "
                "Ask about the ones a CV would lean on.")
    return "The profile and tracks are in place."
