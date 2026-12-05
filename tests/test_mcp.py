"""The Claude connector end to end: real uvicorn server, real MCP client, tokens from our OAuth server."""

import json
import socket
import threading
import time

import anyio
import httpx2
import pytest
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app import create_app
from app.asgi import make_app
from tests.test_oauth import connect


@pytest.fixture
def server(app):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    flask_app = create_app({"PUBLIC_URL": base, "TESTING": True, "ALLOWED_HOSTS": ["localhost"]})   # + the test client
    srv = uvicorn.Server(uvicorn.Config(make_app(flask_app), host="127.0.0.1", port=port, log_level="warning",
                                        lifespan="on"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield base, flask_app
    srv.should_exit = True
    t.join(5)


def token_for(flask_app, make_user_client):
    """Run the OAuth flow against this server's Flask app and return an access token."""
    _, tokens = connect(make_user_client, flask_app.test_client())
    return tokens["access_token"]


def run(coro):
    return anyio.run(coro)


async def session_call(base, token, calls):
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=20) as http:
        async with streamable_http_client(base + "/mcp", http_client=http) as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                out = []
                for name, args in calls:
                    if name == "list_tools":
                        out.append(await s.list_tools())
                    else:
                        out.append(await s.call_tool(name, args))
                return out


def text(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


def test_unauthenticated_gets_401_with_metadata_pointer(server):
    base, _ = server
    r = httpx2.post(base + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    headers={"Accept": "application/json, text/event-stream"})
    assert r.status_code == 401
    assert f'resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"' in r.headers["www-authenticate"]
    prm = httpx2.get(base + "/.well-known/oauth-protected-resource/mcp").json()
    assert prm["resource"] == base + "/mcp" and prm["authorization_servers"] == [base]
    assert httpx2.get(base + "/.well-known/oauth-protected-resource").json() == prm
    asm = httpx2.get(base + "/.well-known/oauth-authorization-server").json()
    assert asm["issuer"] == base
    r = httpx2.post(base + "/mcp", json={}, headers={"Authorization": "Bearer pat_wrong"})
    assert r.status_code == 401
    assert httpx2.get(base + "/health").status_code == 200          # Flask still serves the site


def test_wrong_host_is_refused(server, make_user):
    base, flask_app = server
    token = token_for(flask_app, make_user())
    r = httpx2.post(base + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers={"Authorization": f"Bearer {token}", "Host": "evil.example",
                             "Accept": "application/json, text/event-stream"})
    assert r.status_code == 421
    r = httpx2.post(base + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers={"Authorization": f"Bearer {token}", "Origin": "https://evil.example",
                             "Accept": "application/json, text/event-stream"})
    assert r.status_code == 403


def test_oversized_body_on_mcp_is_rejected(server, make_user):
    """The pinned MCP SDK enforces this (DEFAULT_MAX_REQUEST_BODY_SIZE, mcp.server.transport_security), checking
    both Content-Length and the bytes actually streamed. This locks the behaviour in against an SDK bump."""
    base, flask_app = server
    token = token_for(flask_app, make_user())
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}

    big = b"x" * (4 * 1024 * 1024 + 1)
    assert httpx2.post(base + "/mcp", content=big, headers=headers).status_code == 413

    def chunks():
        for _ in range(4 * 1024 + 2):           # no Content-Length: only the streamed count can catch this
            yield b"x" * 1024

    assert httpx2.post(base + "/mcp", content=chunks(), headers=headers).status_code == 413


def test_full_study_flow(server, make_user):
    base, flask_app = server
    c = make_user()
    token = token_for(flask_app, c)

    [tools] = run(lambda: session_call(base, token, [("list_tools", None)]))
    names = {t.name for t in tools.tools}
    assert {"get_overview", "plan_sessions", "save_courses", "save_log_entries", "review_topic", "delete_records",
            "get_career_overview", "save_career_entries", "get_career_context"} <= names
    assert len(names) == 40
    delete_tool = next(t for t in tools.tools if t.name == "delete_records")
    assert delete_tool.annotations.destructive_hint is True

    # curriculum → course → topics
    r1, = run(lambda: session_call(base, token, [
        ("save_requirements", {"items": [{"name": "Mathematics", "required_credits": 18}]})]))
    req = text(r1)[0]
    r2, = run(lambda: session_call(base, token, [
        ("save_courses", {"items": [{"name": "Numerical ODEs", "credits": 6, "status": "active", "requirement_id": req["id"]}]})]))
    course = text(r2)[0]
    r3, r4 = run(lambda: session_call(base, token, [
        ("save_topics", {"items": [{"course_id": course["id"], "name": "Runge–Kutta methods", "mastery": 1, "exam_weight": "high"}]}),
        ("plan_sessions", {"sessions": [{"title": "Numerical ODEs — Sheet 3", "course_id": course["id"],
                                         "goals": ["Ex. 1 (a)–(c)", "Ex. 2"]}]}),
    ]))
    topic = text(r3)[0]
    sess = text(r4)[0]
    assert sess["source"] == "claude" and [g["text"] for g in sess["goals"]] == ["Ex. 1 (a)–(c)", "Ex. 2"]

    # the website shows it; the user finishes it there
    today = c.get("/api/today").get_json()
    assert today["sessions"][0]["id"] == sess["id"]
    goal = today["sessions"][0]["goals"][0]["id"]
    c.patch(f"/api/goals/{goal}", json={"done": True}, headers={"X-CSRFToken": c.csrf})
    c.post(f"/api/sessions/{sess['id']}/finish", headers={"X-CSRFToken": c.csrf})

    # Claude reviews it
    r5, r6, r7 = run(lambda: session_call(base, token, [
        ("get_log", {"unreviewed_only": True}),
        ("review_topic", {"topic_id": topic["id"], "mastery": 2}),
        ("get_overview", {}),
    ]))
    log = text(r5)
    assert log["entries"][0]["type"] == "focus" and "✓ Ex. 1 (a)–(c)" in log["entries"][0]["body"]
    entry_id = log["entries"][0]["id"]
    assert text(r6)["mastery"] == 2
    ov = text(r7)
    assert ov["active_courses"][0]["name"] == "Numerical ODEs" and ov["log_entries_to_review"] == 1
    assert ov["user"]["email"] == "u@uni.de"            # tells a test account from the real one with the same name

    r8, r9 = run(lambda: session_call(base, token, [
        ("save_log_entries", {"items": [{"id": entry_id, "takeaways": "RK4 clicked.", "reviewed": True, "topic_ids": [topic["id"]]}]}),
        ("get_curriculum", {}),
    ]))
    assert text(r8)[0]["reviewed"] is True
    cur = text(r9)
    assert cur["requirements"][0]["in_progress"] == 6.0


def test_career_applications_through_the_connector(server, make_user):
    base, flask_app = server
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    ta, tb = token_for(flask_app, a), token_for(flask_app, b)

    r1, = run(lambda: session_call(base, ta, [
        ("save_applications", {"items": [{"organisation": "Example GmbH", "position": "Werkstudent",
                                          "type": "working_student"}]})]))
    app = text(r1)[0]
    assert app["status"] == "saved"

    r2, = run(lambda: session_call(base, ta, [
        ("save_applications", {"items": [{"id": app["id"], "status": "applied"}]})]))
    assert text(r2)[0]["status"] == "applied"

    r3, = run(lambda: session_call(base, ta, [("get_application", {"application_id": app["id"]})]))
    detail = text(r3)
    assert detail["events"][0]["from_status"] == "saved" and detail["events"][0]["source"] == "claude"

    r4, = run(lambda: session_call(base, ta, [("list_applications", {})]))
    board = text(r4)
    applied_col = next(c for c in board["columns"] if c["status"] == "applied")
    assert applied_col["applications"][0]["organisation"] == "Example GmbH"

    results = run(lambda: session_call(base, tb, [
        ("get_application", {"application_id": app["id"]}),
        ("save_application_contacts", {"items": [{"application_id": app["id"], "name": "Sneaky"}]}),
    ]))
    for res in results:
        assert res.is_error and "Not found" in res.content[0].text


def test_errors_are_clear_and_users_are_separated(server, make_user):
    base, flask_app = server
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    ta, tb = token_for(flask_app, a), token_for(flask_app, b)
    r, = run(lambda: session_call(base, ta, [("save_courses", {"items": [{"name": "A's secret course"}]})]))
    course = text(r)[0]

    results = run(lambda: session_call(base, tb, [
        ("get_course", {"course_id": course["id"]}),
        ("save_topics", {"items": [{"course_id": course["id"], "name": "x"}]}),
        ("delete_records", {"kind": "course", "ids": [course["id"]]}),
        ("search", {"query": "secret"}),
        ("save_courses", {"items": [{"credits": 3}]}),
        ("save_courses", {"items": [{"name": "x", "materials_url": "javascript:alert(1)"}]}),
        ("get_course", {"course_id": "not-a-uuid"}),
        ("plan_sessions", {"sessions": [{"title": "fine"}, {"title": "uses A's course", "course_id": course["id"]}]}),
        ("get_sessions", {}),
    ]))
    for res in results[:3]:
        assert res.is_error and "Not found" in res.content[0].text
    assert text(results[3]) == {}
    assert results[4].is_error and "needs: name" in results[4].content[0].text
    assert results[5].is_error and "materials_url" in results[5].content[0].text
    assert results[6].is_error and "Not found" in results[6].content[0].text
    assert results[7].is_error and text(results[8])["sessions"] == []     # all or nothing

    r, = run(lambda: session_call(base, ta, [("get_course", {"course_id": course["id"]})]))
    assert text(r)["course"]["name"] == "A's secret course"
