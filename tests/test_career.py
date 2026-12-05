"""Career: the profile and its RenderCV projection, the tracks, the sharing scope, applications, and the pages.

Every organisation and person here is invented; nothing is taken from a real posting or CV.
"""

import json
from datetime import timedelta

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Application, ApplicationContact, ApplicationEvent, CareerEntry, CareerProfile, CareerSection, CareerTrack, User
from app.services import records as R
from app.services import overview as O
from app.services.career import applications as CAP, overview as CO, profile as CP, sharing as CS, tracks as CT
from app.services.common import Invalid, NotFound, today
from tests.conftest import csrf_from


@pytest.fixture
def me(make_user):
    return make_user("me@uni.de")


def post_form(c, path, data):
    page = c.get(path)
    token = csrf_from(page.get_data(as_text=True)) if page.status_code == 200 else c.csrf
    return c.post(path, data={"csrf_token": token, **data})


def a_section(db, u, name="Experience", entry_type="experience"):
    [s] = R.save(db, u, "career_section", [R.CareerSectionIn(name=name, entry_type=entry_type)])
    return s["id"]


# ---------- profile ----------

def test_profile_is_created_empty_and_shares_nothing(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        p = CP.get(db, u)
        assert p.full_name == "" and p.socials == []
        assert CS.allowed(db, u) == set()
        assert CO.overview(db, u)["profile_is_empty"]


def test_starter_sections_appear_once(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        first = CP.ensure_starter_sections(db, u)
        assert [s.name for s in first][:2] == ["Education", "Experience"]
        assert CP.ensure_starter_sections(db, u) == []          # does nothing a second time
        assert len(CP.sections(db, u)) == len(CP.STARTER_SECTIONS)


def test_entries_keep_what_the_user_said_and_project_into_rendercv(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save_career_profile(db, u, R.CareerProfileIn(
            full_name="Alex Vega", headline="MSc student", email="alex@example.com",
            location="Bremen, Germany", socials=[{"network": "GitHub", "username": "alexvega"}]))
        edu = a_section(db, u, "Education", "education")
        skills = a_section(db, u, "Skills", "one_line")
        R.save(db, u, "career_entry", [
            R.CareerEntryIn(section_id=edu, title="Example University", subtitle="Computer science",
                            degree="MSc", start_date="2025-10-01",
                            highlights=["Thesis on graph partitioning"], evidence="Transcript"),
            R.CareerEntryIn(section_id=skills, title="Languages", subtitle="Python, Rust"),
        ])
        out = CP.for_cv(db, u)["cv"]
        assert out["name"] == "Alex Vega" and out["email"] == "alex@example.com"
        assert out["social_networks"] == [{"network": "GitHub", "username": "alexvega"}]
        assert out["sections"]["Education"] == [{
            "institution": "Example University", "area": "Computer science", "degree": "MSc",
            "highlights": ["Thesis on graph partitioning"], "start_date": "2025-10-01"}]
        assert out["sections"]["Skills"] == [{"label": "Languages", "details": "Python, Rust"}]


def test_hidden_and_ask_entries_stay_off_a_cv_until_allowed(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        sid = a_section(db, u)
        R.save(db, u, "career_entry", [
            R.CareerEntryIn(section_id=sid, title="Open role", visibility="always"),
            R.CareerEntryIn(section_id=sid, title="Under an agreement", visibility="ask"),
            R.CareerEntryIn(section_id=sid, title="Left out on purpose", visibility="hidden"),
        ])
        titles = [e["company"] for e in CP.for_cv(db, u)["cv"]["sections"]["Experience"]]
        assert titles == ["Open role"]
        with_ask = [e["company"] for e in CP.for_cv(db, u, include_ask=True)["cv"]["sections"]["Experience"]]
        assert with_ask == ["Open role", "Under an agreement"]
        assert "Left out on purpose" not in str(with_ask)


def test_a_hidden_section_never_reaches_a_cv(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        sid = a_section(db, u, "Drafts", "normal")
        R.save(db, u, "career_entry", [R.CareerEntryIn(section_id=sid, title="Half an idea")])
        assert "Drafts" in CP.for_cv(db, u)["cv"]["sections"]
        R.save(db, u, "career_section", [R.CareerSectionIn(id=sid, hidden=True)])
        assert "sections" not in CP.for_cv(db, u)["cv"]


def test_only_a_publications_extra_key_reaches_a_cv(me):
    """A stale key from an old import can't ride along onto a CV."""
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        sid = a_section(db, u, "Publications", "publication")
        R.save(db, u, "career_entry", [R.CareerEntryIn(
            section_id=sid, title="On graph partitioning",
            extra={"authors": "A. Vega", "doi": "10.0000/example", "scraped_from": "somewhere"})])
        [entry] = CP.for_cv(db, u)["cv"]["sections"]["Publications"]
        assert entry["authors"] == "A. Vega" and entry["doi"] == "10.0000/example"
        assert "scraped_from" not in entry
        # ...but the editor still shows everything the user has
        assert CP.sections(db, u)[0]["entries"][0]["extra"]["scraped_from"] == "somewhere"


# ---------- tracks ----------

def test_at_most_three_tracks_at_a_time(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        for name in ("Quantum software", "Data science", "Physics PhD"):
            R.save(db, u, "career_track", [R.CareerTrackIn(name=name)])
        with pytest.raises(Invalid, match="At most 3 career tracks"):
            R.save(db, u, "career_track", [R.CareerTrackIn(name="One too many")])
        # archiving one frees the slot
        first = db.scalar(select(CareerTrack).where(CareerTrack.user_id == u.id, CareerTrack.name == "Data science"))
        R.save(db, u, "career_track", [R.CareerTrackIn(id=first.id, archived=True)])
        R.save(db, u, "career_track", [R.CareerTrackIn(name="One too many")])
        assert len(CT.listing(db, u, include_archived=False)) == 3


def test_editing_a_track_does_not_count_it_twice(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [t] = R.save(db, u, "career_track", [R.CareerTrackIn(name="Quantum software")])
        R.save(db, u, "career_track", [R.CareerTrackIn(id=t["id"], seniority="working student")])
        assert CT.detail(db, u, t["id"])["seniority"] == "working student"


def test_track_preferences_round_trip_and_gaps_are_named(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [t] = R.save(db, u, "career_track", [R.CareerTrackIn(
            name="Working student, software", roles="Werkstudent software engineer",
            locations=["Bremen", "remote"], remote="hybrid", salary_min=18, salary_max=22,
            salary_currency="EUR", salary_period="hour",
            languages=[{"language": "German", "level": "B2"}, {"language": "English", "level": "C1"}],
            company_types=["startup", "research institute"], work_permit="Student permit, 20 h/week in term")])
        d = CT.detail(db, u, t["id"])
        assert d["locations"] == ["Bremen", "remote"] and d["remote"] == "hybrid"
        assert d["languages"][0] == {"language": "German", "level": "B2"}
        assert d["salary_min"] == 18.0 and d["salary_period"] == "hour"
        [gap] = CT.missing_preferences(db, u)
        assert gap["missing"] == ["start date"]                 # everything else was answered


# ---------- sharing ----------

def test_nothing_study_related_is_shared_until_it_is_turned_on(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save(db, u, "course", [R.CourseIn(name="Numerical ODEs", grade=2)])
        ctx = CS.context(db, u)
        assert ctx["shared"] == [] and set(ctx["not_shared"]) == set(CS.CATEGORIES)
        assert "courses" not in ctx and "log" not in ctx
        with pytest.raises(Invalid, match="not shared with the career assistant"):
            CS.require(db, u, "courses")

        R.save_career_profile(db, u, R.CareerProfileIn(share_courses=True))
        ctx = CS.context(db, u)
        assert ctx["shared"] == ["courses"] and "courses" in ctx
        assert "log" not in ctx and "log" in ctx["not_shared"]
        CS.require(db, u, "courses")


def test_asking_for_one_category_leaves_the_others_out(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save_career_profile(db, u, R.CareerProfileIn(share_courses=True, share_log=True))
        ctx = CS.context(db, u, ["log"])
        assert ctx["shared"] == ["log"] and "courses" not in ctx and ctx["not_shared"] == []
        with pytest.raises(Invalid, match="Unknown categories"):
            CS.context(db, u, ["secrets"])


def test_the_connector_cannot_turn_a_sharing_switch_on(me):
    """The brief wants this enforced in the services and the tools, not only in the UI. The tool takes a model
    with no switches on it, so there is nothing to set — not a rule in a description that Claude may ignore."""
    import asyncio

    from app.mcp_server import build

    tools = {t.name: (t.input_schema or {}) for t in asyncio.run(build("https://pomodoro.example.com").list_tools())}
    offered = json.dumps(tools["save_career_profile"])
    for column in R.SHARING:
        assert column not in offered, f"save_career_profile offers {column}"

    with pytest.raises(PydanticValidationError):
        R.CareerHeaderIn(share_courses=True)

    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save_career_profile(db, u, R.CareerHeaderIn(headline="MSc student"))
        assert CS.allowed(db, u) == set()                  # still nothing shared


def test_a_sharing_switch_is_never_turned_on_by_saving_something_else(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save_career_profile(db, u, R.CareerProfileIn(share_notes=True))
        R.save_career_profile(db, u, R.CareerProfileIn(headline="MSc student"))
        p = CP.get(db, u)
        assert p.share_notes is True and p.share_courses is False and p.headline == "MSc student"


# ---------- ownership ----------

def test_an_entrys_extra_is_bounded(me):
    """/mcp does not go through Flask's body cap, and `extra` is the one open-ended field on an entry, so it
    carries its own limit like every other field does."""
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        sid = a_section(db, u, "Publications", "publication")
        with pytest.raises(PydanticValidationError, match="too long"):
            R.CareerEntryIn(section_id=sid, title="Big", extra={"authors": "a" * 999, "journal": "b" * 999,
                                                                "url": "c" * 999, "doi": "d" * 999,
                                                                "note": "e" * 999})
        with pytest.raises(PydanticValidationError):
            R.CareerEntryIn(section_id=sid, title="Odd key", extra={"Not A Key": "x"})
        with pytest.raises(PydanticValidationError):
            R.CareerEntryIn(section_id=sid, title="Nested", extra={"authors": {"deep": "x"}})
        # a list of strings is fine: RenderCV's publication authors are a list
        R.save(db, u, "career_entry", [R.CareerEntryIn(section_id=sid, title="Fine",
                                                       extra={"authors": ["A. Vega", "B. Roth"]})])


def test_entries_cannot_be_hung_off_another_users_section(make_user):
    mine, theirs = make_user("mine@uni.de"), make_user("theirs@uni.de")
    with SessionLocal() as db:
        me_u, them = db.get(User, mine.uid), db.get(User, theirs.uid)
        their_section = a_section(db, them, "Experience")
        with pytest.raises(NotFound):
            R.save(db, me_u, "career_entry", [R.CareerEntryIn(section_id=their_section, title="Sneaky")])


def test_deleting_a_section_takes_its_entries(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        sid = a_section(db, u)
        R.save(db, u, "career_entry", [R.CareerEntryIn(section_id=sid, title="A role")])
        R.delete(db, u, "career_section", [sid])
        assert db.scalars(select(CareerEntry).where(CareerEntry.user_id == u.id)).all() == []


def test_career_data_is_in_the_export_and_goes_with_the_account(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        sid = a_section(db, u, "Projects", "normal")
        R.save(db, u, "career_entry", [R.CareerEntryIn(section_id=sid, title="Flight logger")])
        R.save(db, u, "career_track", [R.CareerTrackIn(name="Quantum software")])
        R.save_career_profile(db, u, R.CareerProfileIn(full_name="Alex Vega"))

    dump = me.get("/settings/export").get_json()
    for table in ("career_profiles", "career_sections", "career_entries", "career_tracks"):
        assert dump[table], f"{table} missing from the export"
    assert dump["career_entries"][0]["title"] == "Flight logger"
    assert "user_id" not in dump["career_entries"][0]

    page = me.get("/settings/delete").get_data(as_text=True)
    me.post("/settings/delete", data={"csrf_token": csrf_from(page), "email": "me@uni.de"})
    with SessionLocal() as db:
        for model in (CareerProfile, CareerSection, CareerEntry, CareerTrack):
            assert db.scalars(select(model)).all() == []


# ---------- applications ----------

def test_changing_status_appends_an_event_and_stamps_the_dates(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="Example GmbH", position="Werkstudent",
                                                             type="working_student")])
        assert a["status"] == "saved" and a["applied_on"] is None
        assert a["status_changed_on"] == today(u).isoformat()      # set on create, even with no explicit status
        # a create never gets an event: there is no prior state
        assert db.scalars(select(ApplicationEvent)).all() == []

        R.save(db, u, "application", [R.ApplicationIn(id=a["id"], status="applied")], source="claude")
        row = db.get(Application, a["id"])
        assert row.status == "applied" and row.applied_on == today(u) and row.status_changed_on == today(u)
        [ev] = db.scalars(select(ApplicationEvent).where(ApplicationEvent.application_id == row.id))
        assert ev.from_status == "saved" and ev.to_status == "applied" and ev.source == "claude"

        R.save(db, u, "application", [R.ApplicationIn(id=a["id"], status="rejected")])
        row = db.get(Application, a["id"])
        assert row.closed_on == today(u)
        events = db.scalars(select(ApplicationEvent).where(ApplicationEvent.application_id == row.id)).all()
        assert [e.to_status for e in events] == ["applied", "rejected"]
        assert events[-1].source == "web"              # the default, when the caller doesn't say "claude"


def test_resaving_the_same_status_appends_no_event(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="X", position="Y", status="preparing")])
        R.save(db, u, "application", [R.ApplicationIn(id=a["id"], status="preparing")])
        assert db.scalars(select(ApplicationEvent)).all() == []


def test_details_are_validated_against_type(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(
            organisation="Example University", position="PhD in Numerics", type="phd",
            details={"supervisor": "Prof. Vega", "referees": [{"name": "Dr. Roth", "role": "referee"}]})])
        assert a["details"]["supervisor"] == "Prof. Vega"
        assert a["details"]["referees"][0]["name"] == "Dr. Roth"

        with pytest.raises(Invalid, match="details"):
            R.save(db, u, "application", [R.ApplicationIn(id=a["id"], details={"not_a_phd_field": "x"})])

        # type comes from the existing row when only details is sent
        R.save(db, u, "application", [R.ApplicationIn(id=a["id"], details={"funding": "DAAD"})])
        row = db.get(Application, a["id"])
        assert row.type == "phd" and row.details["funding"] == "DAAD"
        assert row.details["supervisor"] == ""           # details replaces the whole object, not merges


def test_a_job_applications_details_reject_a_phd_field(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        with pytest.raises(Invalid, match="details"):
            R.save(db, u, "application", [R.ApplicationIn(organisation="X", position="Y", type="job",
                                                           details={"supervisor": "not a job field"})])


def test_stale_applications_are_flagged_after_three_weeks(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="X", position="Y", status="applied")])
        row = db.get(Application, a["id"])
        row.status_changed_on = today(u) - timedelta(days=CAP.STALE_DAYS + 1)
        db.commit()
        [stale] = CAP.stale(db, u)
        assert stale["id"] == a["id"]
        # closed applications are never stale, however old
        row.status = "rejected"
        row.closed_on = today(u)
        db.commit()
        assert CAP.stale(db, u) == []


def test_the_board_groups_by_status_and_separates_closed(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save(db, u, "application", [
            R.ApplicationIn(organisation="A", position="1", status="saved"),
            R.ApplicationIn(organisation="B", position="2", status="interview"),
            R.ApplicationIn(organisation="C", position="3", status="accepted"),
        ])
        b = CAP.board(db, u)
        by_status = {c["status"]: [a["organisation"] for a in c["applications"]] for c in b["columns"]}
        assert by_status["saved"] == ["A"] and by_status["interview"] == ["B"]
        assert [a["organisation"] for a in b["closed"]] == ["C"]
        assert b["counts"] == {"active": 2, "closed": 1, "stale": 0, "new": 3}


def test_contacts_are_tied_to_one_application_and_stay_inside_their_owner(make_user):
    mine, theirs = make_user("mine@uni.de"), make_user("theirs@uni.de")
    with SessionLocal() as db:
        me_u, them = db.get(User, mine.uid), db.get(User, theirs.uid)
        [their_app] = R.save(db, them, "application", [R.ApplicationIn(organisation="X", position="Y")])
        with pytest.raises(NotFound):
            R.save(db, me_u, "application_contact", [
                R.ApplicationContactIn(application_id=their_app["id"], name="Sneaky", role="recruiter")])

        [mine_app] = R.save(db, me_u, "application", [R.ApplicationIn(organisation="X", position="Y")])
        [contact] = R.save(db, me_u, "application_contact", [
            R.ApplicationContactIn(application_id=mine_app["id"], name="A. Recruiter", role="recruiter",
                                   email="a.recruiter@example.com")])
        detail = CAP.detail(db, me_u, mine_app["id"])
        assert detail["contacts"][0]["name"] == "A. Recruiter"
        assert len(detail["events"]) == 0


def test_deleting_an_application_is_covered_and_contacts_delete_is_not_a_tool(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="X", position="Y")])
        R.save(db, u, "application_contact", [R.ApplicationContactIn(application_id=a["id"], name="A contact")])
        assert "application_event" not in R.DELETABLE
        assert R.delete(db, u, "application", [a["id"]]) == 1
        assert db.scalars(select(ApplicationContact)).all() == []


def test_career_applications_are_in_the_export_and_go_with_the_account(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="Example GmbH", position="Werkstudent")])
        R.save(db, u, "application_contact", [R.ApplicationContactIn(application_id=a["id"], name="A. Recruiter")])
        R.save(db, u, "application", [R.ApplicationIn(id=a["id"], status="applied")])

    dump = me.get("/settings/export").get_json()
    for table in ("applications", "application_events", "application_contacts"):
        assert dump[table], f"{table} missing from the export"

    page = me.get("/settings/delete").get_data(as_text=True)
    me.post("/settings/delete", data={"csrf_token": csrf_from(page), "email": "me@uni.de"})
    with SessionLocal() as db:
        for model in (Application, ApplicationEvent, ApplicationContact):
            assert db.scalars(select(model)).all() == []


def test_an_applications_deadline_is_unioned_into_the_overview_deadlines(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(
            organisation="Example GmbH", position="Werkstudent", deadline=today(u) + timedelta(days=5))])
        rows = O.deadlines(db, u)
        [app_row] = [r for r in rows if r["source"] == "application"]
        assert app_row["id"] == a["id"] and app_row["title"] == "Example GmbH — Werkstudent"

        # a course/project-scoped read never pulls in an application's deadline
        assert O.deadlines(db, u, course_id="00000000-0000-0000-0000-000000000000") == []

        # closing the application drops its deadline from the list
        R.save(db, u, "application", [R.ApplicationIn(id=a["id"], status="rejected")])
        assert [r for r in O.deadlines(db, u) if r["source"] == "application"] == []


def test_a_same_day_all_day_application_deadline_sorts_before_a_timed_one(me):
    """O.deadlines used to read ORDER BY due_on, due_time NULLS FIRST straight from SQL; the union now sorts
    in Python and must keep that order, not NULLS LAST."""
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        due = today(u) + timedelta(days=3)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="X", position="Y", deadline=due)])
        R.save(db, u, "deadline", [R.DeadlineIn(title="Timed", due_on=due, due_time="14:00")])
        rows = [r for r in O.deadlines(db, u) if r["due_on"] == due.isoformat()]
        assert [r["source"] for r in rows] == ["application", "deadline"]
        assert rows[1]["id"] != a["id"]


# ---------- pages ----------

def test_the_career_pages_render_and_need_login(client, me):
    for path in ("/career/", "/career/profile", "/career/tracks", "/career/sharing", "/career/profile/header"):
        assert client.get(path).status_code == 302, path            # signed out
        assert me.get(path).status_code == 200, path


def test_the_profile_can_be_built_on_the_website(me):
    assert "Add the usual sections" in me.get("/career/profile").get_data(as_text=True)
    r = post_form(me, "/career/profile/start", {})
    assert r.status_code == 302
    page = me.get("/career/profile").get_data(as_text=True)
    assert "Education" in page and "Volunteering" in page

    r = post_form(me, "/career/profile/header", {"full_name": "Alex Vega", "headline": "MSc student",
                                                 "email": "alex@example.com", "summary": "Short summary.",
                                                 "socials": "GitHub | alexvega"})
    assert r.status_code == 302
    with SessionLocal() as db:
        p = CP.get(db, db.get(User, me.uid))
        assert p.full_name == "Alex Vega" and p.socials == [{"network": "GitHub", "username": "alexvega"}]

    r = post_form(me, "/career/profile/header", {"full_name": "Alex Vega", "socials": "GitHub"})
    assert r.status_code == 400 and "one per line" in r.get_data(as_text=True).lower()


def test_an_entry_can_be_added_edited_and_deleted_on_the_website(me):
    with SessionLocal() as db:
        sid = a_section(db, db.get(User, me.uid), "Experience")
    r = post_form(me, f"/career/profile/sections/{sid}/entries/new",
                  {"title": "Example Robotics", "subtitle": "Working student", "start_date": "2026-03-01",
                   "highlights": "Built the flight logger\nCut the build time", "evidence": "Payslips",
                   "visibility": "always"})
    assert r.status_code == 302
    with SessionLocal() as db:
        e = db.scalars(select(CareerEntry).where(CareerEntry.user_id == db.get(User, me.uid).id)).one()
        assert e.highlights == ["Built the flight logger", "Cut the build time"]
        eid = str(e.id)

    page = me.get(f"/career/profile/entries/{eid}").get_data(as_text=True)
    assert "Example Robotics" in page and "Organisation" in page      # the experience wording, not "Institution"

    r = post_form(me, f"/career/profile/entries/{eid}", {"title": "Example Robotics GmbH",
                                                         "subtitle": "Working student", "visibility": "hidden"})
    assert r.status_code == 302
    with SessionLocal() as db:
        e = db.scalars(select(CareerEntry)).one()
        assert e.title == "Example Robotics GmbH" and e.visibility == "hidden"

    r = post_form(me, f"/career/profile/entries/{eid}/delete", {})
    assert r.status_code == 302
    with SessionLocal() as db:
        assert db.scalars(select(CareerEntry)).all() == []


def test_the_entry_form_only_shows_the_fields_its_type_uses(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        edu = a_section(db, u, "Education", "education")
        skills = a_section(db, u, "Skills", "one_line")
    education = me.get(f"/career/profile/sections/{edu}/entries/new").get_data(as_text=True)
    assert 'name="degree"' in education and 'name="start_date"' in education
    one_line = me.get(f"/career/profile/sections/{skills}/entries/new").get_data(as_text=True)
    assert 'name="degree"' not in one_line and 'name="start_date"' not in one_line


def test_another_users_entry_is_out_of_reach(make_user):
    mine, theirs = make_user("mine@uni.de"), make_user("theirs@uni.de")
    with SessionLocal() as db:
        them = db.get(User, theirs.uid)
        sid = a_section(db, them, "Experience")
        [e] = R.save(db, them, "career_entry", [R.CareerEntryIn(section_id=sid, title="Theirs")])
    assert mine.get(f"/career/profile/entries/{e['id']}").status_code == 404
    assert mine.get(f"/career/profile/sections/{sid}/entries/new").status_code == 404


def test_sharing_switches_are_set_from_the_page(me):
    r = post_form(me, "/career/sharing", {"share": ["courses", "log"]})
    assert r.status_code == 302
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        assert CS.allowed(db, u) == {"courses", "log"}
    r = post_form(me, "/career/sharing", {})                   # nothing ticked turns everything off
    assert r.status_code == 302
    with SessionLocal() as db:
        assert CS.allowed(db, db.get(User, me.uid)) == set()
    assert post_form(me, "/career/sharing", {"share": "not-a-category"}).status_code == 400


def test_the_sharing_page_says_what_it_does_not_do(me):
    page = me.get("/career/sharing").get_data(as_text=True)
    assert "not a wall" in page.lower()


def test_the_tracks_page_stops_offering_a_fourth(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        for name in ("Quantum software", "Data science", "Physics PhD"):
            R.save(db, u, "career_track", [R.CareerTrackIn(name=name)])
    page = me.get("/career/tracks").get_data(as_text=True)
    assert "Archive one to add another" in page and "Add a track" not in page


def test_tracks_are_edited_through_the_generic_form(me):
    r = post_form(me, "/edit/career_track/new", {"name": "Quantum software", "seniority": "working student",
                                                 "locations": "Bremen, remote", "remote": "hybrid",
                                                 "languages": "German | B2\nEnglish | C1",
                                                 "company_types": "startup", "salary_currency": "EUR"})
    assert r.status_code == 302
    with SessionLocal() as db:
        t = db.scalars(select(CareerTrack)).one()
        assert t.locations == ["Bremen", "remote"]
        assert t.languages == [{"language": "German", "level": "B2"}, {"language": "English", "level": "C1"}]
    page = me.get(f"/edit/career_track/{t.id}").get_data(as_text=True)
    assert "German | B2" in page and "Bremen, remote" in page


def test_the_career_tab_is_in_the_navigation(me):
    assert 'href="/career/"' in me.get("/").get_data(as_text=True)


# ---------- application pages ----------

def test_the_board_renders_and_needs_login(client, me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save(db, u, "application", [R.ApplicationIn(organisation="Example GmbH", position="Werkstudent")])
    assert client.get("/career/applications").status_code == 302
    page = me.get("/career/applications").get_data(as_text=True)
    assert "Example GmbH" in page and "Werkstudent" in page


def test_opening_an_application_clears_the_new_badge(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="Example GmbH", position="Werkstudent")])
        assert db.get(Application, a["id"]).is_new is True
    page = me.get("/career/applications").get_data(as_text=True)
    assert "tag good" in page                          # the badge shows before it's opened
    me.get(f"/career/applications/{a['id']}")
    with SessionLocal() as db:
        assert db.get(Application, a["id"]).is_new is False
    assert "tag good" not in me.get("/career/applications").get_data(as_text=True)


def test_an_application_can_be_added_edited_and_deleted_on_the_website(me):
    r = post_form(me, "/edit/application/new", {"organisation": "Example GmbH", "position": "Werkstudent",
                                                 "type": "working_student", "status": "preparing"})
    assert r.status_code == 302
    with SessionLocal() as db:
        a = db.scalars(select(Application)).one()
        assert a.organisation == "Example GmbH" and a.status == "preparing"
        aid = str(a.id)

    page = me.get(f"/edit/application/{aid}").get_data(as_text=True)
    assert "Example GmbH" in page

    r = post_form(me, f"/edit/application/{aid}", {"organisation": "Example GmbH", "position": "Werkstudent",
                                                    "type": "working_student", "status": "applied"})
    assert r.status_code == 302
    with SessionLocal() as db:
        a = db.get(Application, aid)
        assert a.status == "applied" and a.applied_on == today(db.get(User, me.uid))
        [ev] = db.scalars(select(ApplicationEvent))
        assert ev.from_status == "preparing" and ev.to_status == "applied" and ev.source == "web"

    detail = me.get(f"/career/applications/{aid}").get_data(as_text=True)
    assert "Applied" in detail

    r = post_form(me, f"/edit/application/{aid}/delete", {})
    assert r.status_code == 302
    with SessionLocal() as db:
        assert db.scalars(select(Application)).all() == []


def test_a_contact_is_added_through_the_detail_page(me):
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        [a] = R.save(db, u, "application", [R.ApplicationIn(organisation="Example GmbH", position="Werkstudent")])
    r = post_form(me, "/edit/application_contact/new", {"application_id": a["id"], "name": "A. Recruiter",
                                                         "role": "recruiter", "email": "a.recruiter@example.com"})
    assert r.status_code == 302
    page = me.get(f"/career/applications/{a['id']}?tab=contacts").get_data(as_text=True)
    assert "A. Recruiter" in page


def test_another_users_application_is_out_of_reach(make_user):
    mine, theirs = make_user("mine@uni.de"), make_user("theirs@uni.de")
    with SessionLocal() as db:
        them = db.get(User, theirs.uid)
        [a] = R.save(db, them, "application", [R.ApplicationIn(organisation="X", position="Y")])
    assert mine.get(f"/career/applications/{a['id']}").status_code == 404
    assert mine.get(f"/edit/application/{a['id']}").status_code == 404
