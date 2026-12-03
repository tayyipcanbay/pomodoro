"""Long lists: tabs, filters and pages stay short, keep filters in links, and only show the user's own data."""

import re
from datetime import date, timedelta

from app.db import SessionLocal
from app.models import User
from app.services import records as R


def seed(c, papers=0, logs=0, notes=0, topics=0):
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        [course] = R.save(s, u, "course", [R.CourseIn(name="Numerical ODEs")])
        [proj] = R.save(s, u, "project", [R.ProjectIn(title="k-SAT")])
        if papers:
            R.save(s, u, "paper", [R.PaperIn(title=f"Paper {i:02d}", status="to_read" if i % 2 else "reading",
                                             link_project_id=proj["id"] if i < 5 else None) for i in range(papers)])
        if logs:
            R.save(s, u, "log_entry", [R.LogIn(title=f"Entry {i:02d}", occurred_on=date.today() - timedelta(days=i % 10),
                                               course_id=course["id"] if i % 2 else None, type="exercise" if i % 3 else "reading")
                                       for i in range(logs)])
        if notes:
            R.save(s, u, "note", [R.NoteIn(title=f"Note {i:02d}", course_id=course["id"]) for i in range(notes)])
        if topics:
            R.save(s, u, "topic", [R.TopicIn(course_id=course["id"], name=f"Topic {i:02d}", mastery=i % 4) for i in range(topics)])
        return course["id"], proj["id"]


def titles(html, word):
    return re.findall(rf">\s*({word} \d\d)\s*<", html)


def test_papers_are_paged_filtered_and_searchable(make_user):
    c = make_user()
    _, pid = seed(c, papers=40)
    page1 = c.get("/research/papers").get_data(as_text=True)
    assert len(titles(page1, "Paper")) == 15 and "Page 1 of 3, 40 papers" in page1
    assert 'href="/research/papers?page=2"' in page1
    assert len(titles(c.get("/research/papers?page=3").get_data(as_text=True), "Paper")) == 10
    assert len(titles(c.get("/research/papers?page=99").get_data(as_text=True), "Paper")) == 10   # clamped to the last page
    reading = c.get("/research/papers?status=reading&q=Paper 1").get_data(as_text=True)
    assert sorted(titles(reading, "Paper")) == ["Paper 10", "Paper 12", "Paper 14", "Paper 16", "Paper 18"]
    assert 'href="/research/papers?q=Paper+1&amp;status=to_read"' in reading                      # tabs keep the search
    by_project = c.get(f"/research/papers?project={pid}").get_data(as_text=True)
    assert len(titles(by_project, "Paper")) == 5


def test_other_users_project_filter_shows_nothing_of_theirs(make_user):
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    _, a_pid = seed(a, papers=6)
    seed(b, papers=3)
    html = b.get(f"/research/papers?project={a_pid}").get_data(as_text=True)
    assert len(titles(html, "Paper")) == 3                         # filter ignored, only b's own papers


def test_log_is_paged_and_filtered(make_user):
    c = make_user()
    cid, _ = seed(c, logs=45)
    page1 = c.get("/log").get_data(as_text=True)
    assert len(titles(page1, "Entry")) == 20 and "Page 1 of 3, 45 entries" in page1
    course_only = c.get(f"/log?parent=c:{cid}").get_data(as_text=True)
    assert "Page 1 of 2, 22 entries" in course_only and "Clear filters" in course_only
    reading = c.get("/log?type=reading").get_data(as_text=True)
    assert len(titles(reading, "Entry")) == 15
    assert c.get("/log?parent=c:not-a-uuid&type=nonsense").status_code == 200


def test_course_tabs_and_topic_filters(make_user):
    c = make_user()
    cid, _ = seed(c, logs=30, notes=35, topics=12)
    base = f"/study/courses/{cid}"
    topics = c.get(base).get_data(as_text=True)
    assert len(titles(topics, "Topic")) == 12 and 'aria-current="page">Topics' in topics
    weak = c.get(base + "?show=weak").get_data(as_text=True)
    assert len(titles(weak, "Topic")) == 6                             # mastery 0 and 1
    notes = c.get(base + "?tab=notes").get_data(as_text=True)
    assert len(titles(notes, "Note")) == 30 and "All 35 notes, with search" in notes
    log = c.get(base + "?tab=log").get_data(as_text=True)
    assert len(titles(log, "Entry")) == 10 and "All 15 entries in the log" in log


def test_research_shelves_and_folded_sidebars(make_user):
    c = make_user()
    seed(c, papers=20)
    html = c.get("/research").get_data(as_text=True)
    assert len(titles(html, "Paper")) == 6 and "All 10 papers you are reading" in html
    to_read = c.get("/research?shelf=to_read").get_data(as_text=True)
    assert 'aria-current="page">To read' in to_read and "All 10 papers to read" in to_read
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        R.save(s, u, "deadline", [R.DeadlineIn(title=f"Due {i:02d}", due_on=date.today() + timedelta(days=i + 1)) for i in range(9)])
    today = c.get("/").get_data(as_text=True)
    assert "Show 5 more" in today                                      # 4 shown, the rest folded
