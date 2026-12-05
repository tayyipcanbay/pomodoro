"""Storage accounting: the single query that replaced the per-table loop, and how blobs are counted."""

from sqlalchemy import text

from app import plans
from app.db import SessionLocal
from app.models import Base, CareerEntry, CareerSection, User
from app.services import records as R


def _per_table_loop(db, user) -> int:
    """What text_bytes used to do: one query per table. The new one must agree with it exactly."""
    total = 0
    for table in Base.metadata.sorted_tables:
        if "user_id" not in table.c or table.name in plans._NOT_CONTENT:
            continue
        query = f"SELECT coalesce(sum(octet_length(t::text)), 0) FROM {table.name} t WHERE t.user_id = :uid"
        total += db.execute(text(query), {"uid": user.id}).scalar_one()
    return int(total)


def test_one_query_counts_the_same_as_a_query_per_table(make_user):
    c = make_user()
    with SessionLocal() as db:
        u = db.get(User, c.uid)
        assert plans.text_bytes(db, u) == _per_table_loop(db, u)
        course = R.save(db, u, "course", [R.CourseIn(name="Numerical ODEs", notes="x" * 5_000)])[0]
        R.save(db, u, "topic", [R.TopicIn(course_id=course["id"], name="Stability")])
        R.save(db, u, "career_track", [R.CareerTrackIn(name="Quantum software", roles="y" * 3_000)])
        assert plans.text_bytes(db, u) == _per_table_loop(db, u)
        assert plans.text_bytes(db, u) > 8_000


def test_one_users_rows_never_count_against_another(make_user):
    mine, theirs = make_user("mine@uni.de"), make_user("theirs@uni.de")
    with SessionLocal() as db:
        me, them = db.get(User, mine.uid), db.get(User, theirs.uid)
        before = plans.text_bytes(db, me)
        R.save(db, them, "course", [R.CourseIn(name="Theirs", notes="z" * 20_000)])
        assert plans.text_bytes(db, me) == before
        assert plans.text_bytes(db, them) > 20_000


def test_every_table_with_a_user_id_is_measured():
    """A new career table must not quietly escape the quota."""
    measured = {t.name for t in Base.metadata.sorted_tables
                if "user_id" in t.c and t.name not in plans._NOT_CONTENT}
    assert {"career_profiles", "career_sections", "career_entries", "career_tracks"} <= measured


def test_a_sized_table_reports_its_blob_instead_of_casting_it(make_user, monkeypatch):
    """The mechanism Phase 2's sent PDFs and Phase 3's raw import records use: the blob column is left out of
    the row cast and a column holding its real byte count is added instead.

    There is no blob column yet, so the test drives it with two ordinary columns: `summary` stands in for the
    blob (left out of the cast) and `position` for its recorded size (added in).
    """
    c = make_user()
    with SessionLocal() as db:
        u = db.get(User, c.uid)
        section = CareerSection(user_id=u.id, name="Projects", entry_type="normal")
        db.add(section); db.flush()
        db.add(CareerEntry(user_id=u.id, section_id=section.id, title="A project",
                           summary="s" * 10_000, position=777))
        db.commit()

        plain = plans.text_bytes(db, u)
        monkeypatch.setitem(plans._SIZED, "career_entries", ("summary", "position"))
        sized = plans.text_bytes(db, u)

        assert plain - sized > 9_000           # the 10 KB "blob" is no longer cast to text
        assert sized > 777                     # but its recorded size is counted
        monkeypatch.undo()
        assert plans.text_bytes(db, u) == plain
