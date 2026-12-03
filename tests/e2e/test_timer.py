"""The Today timer as a student uses it: quick start, +5, keep adding, pause, other pages, finish, the log.

The browser clock is under the test's control (Playwright's clock), so 20 minutes of focus take a moment.
It starts 40 minutes in the past, so the intervals the timer reports still end before the server's "now".
"""

import re
from datetime import datetime, timedelta, timezone

from playwright.sync_api import expect

from tests.e2e.conftest import sign_in

MIN = 60_000


def clock_seconds(page) -> int:
    m, s = page.text_content("#clock").split(":")
    return int(m) * 60 + int(s)


def test_quick_focus_plus_five_keep_adding_pause_finish(page):
    page.clock.install(time=datetime.now(timezone.utc) - timedelta(minutes=40))
    sign_in(page)
    assert "Getting started" in page.text_content("main")

    page.select_option("#qlen", "15")
    page.click("#start")                                         # "Start focusing"
    expect(page.locator("#phase")).to_contain_text("15 minutes of focus")
    assert "Round" not in page.text_content("#phase")            # one round of the length picked

    page.click("#plus5")
    expect(page.locator("#phase")).to_contain_text("+ 5 extra")
    assert 19 * 60 <= clock_seconds(page) <= 20 * 60

    page.check("#extend")                                        # keep adding 5 min until I finish

    page.click("#start")                                         # pause
    paused = page.text_content("#clock")
    page.clock.run_for(2 * MIN)
    assert page.text_content("#clock") == paused                 # a paused clock doesn't move
    page.click("#start")                                         # resume
    page.clock.run_for(3 * MIN)

    # Another page and back: the clock must show the real time left at once, not the time from the last pause.
    page.goto("/plan")
    assert "15 minutes of focus" in page.text_content(".summary")
    page.goto("/")
    expect(page.locator("#clock")).not_to_have_text("--:--")
    left = clock_seconds(page)
    assert 16 * 60 - 5 <= left <= 17 * 60, left                 # 20 min - 3 min run - a few seconds

    page.clock.run_for(18 * MIN)                                  # past the end: 5 more minutes are added
    expect(page.locator("#phase")).to_contain_text("+ 10 extra")
    assert clock_seconds(page) > 0

    page.fill("#notes", "E2E: worked through the sheet.")
    page.click("#finish")
    expect(page.locator("#finish")).to_have_text("Reopen session")
    minutes = int(re.search(r"(\d+) min", page.text_content("#donelist")).group(1))
    assert 20 <= minutes <= 22, minutes                          # 3 + ~18 min of focus, the pause not counted

    # The getting-started card ticks "Run the timer and press Finish" without a reload.
    page.clock.run_for(1000)                                     # let the page's own timers run
    expect(page.locator("#start-h")).to_contain_text("2 of 5 done", timeout=10_000)

    page.goto("/log")
    assert f"{minutes} minutes of focus" in page.text_content(".summary")
    assert "E2E: worked through the sheet." in page.text_content("main")
