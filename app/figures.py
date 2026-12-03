"""Figures in notes: ```tikz blocks, drawn to SVG by the figure renderer (renderer/, its own Cloud Run service).

- Drawing happens when a note is saved (website or Claude) or previewed, never while a page is shown.
- Each figure is stored once, keyed by a hash of its source (render.figure_key), and shared by every note that uses
  that source. TeX errors are stored too, so a broken figure isn't sent to the renderer again and again.
- Limits keep the bill small: at most FIGURE_DAILY_LIMIT new figures per user per day, MAX_PER_NOTE figures per note.
- note_figures records which note uses which figure; figures no note uses are deleted after a day.

Settings (environment): FIGURE_RENDERER_URL, FIGURE_RENDERER_TOKEN, FIGURE_DAILY_LIMIT (default 60).
Without a renderer URL, notes still save; their figures show as "not drawn yet".
"""

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as DB

from app.models import Figure, NoteFigure, User
from app.render import figure_blocks, figure_key

log = logging.getLogger(__name__)

MAX_PER_NOTE = 30
MAX_SOURCE = 20_000          # the renderer refuses longer sources too
PARALLEL = 3                 # figures drawn at once (the renderer runs one per instance, up to 3 instances)
CACHED_KINDS = {"tex", "input", "timeout", "too_big", "crash"}   # outcomes that depend on the figure, not on the moment


def _settings() -> tuple[str, str, int]:
    url = os.environ.get("FIGURE_RENDERER_URL", "").strip().rstrip("/")
    token = os.environ.get("FIGURE_RENDERER_TOKEN", "").strip()
    try:
        limit = max(0, int(os.environ.get("FIGURE_DAILY_LIMIT", "60")))
    except ValueError:
        limit = 60
    return url, token, limit


def _call_renderer(url: str, token: str, source: str) -> dict:
    """One figure → {"ok": True, "svg", "width", "height"} or {"ok": False, "kind", "error"}. Never raises."""
    try:
        r = requests.post(url + "/render", json={"source": source}, headers={"Authorization": "Bearer " + token},
                          timeout=(5, 60))
    except requests.RequestException:
        return {"ok": False, "kind": "unreachable", "error": "The figure renderer can't be reached."}
    if r.status_code == 503:
        return {"ok": False, "kind": "busy", "error": "The figure renderer is busy."}
    if r.status_code != 200:
        log.warning("figure renderer answered %s", r.status_code)
        return {"ok": False, "kind": "unreachable", "error": "The figure renderer isn't working right now."}
    try:
        data = r.json()
    except ValueError:
        return {"ok": False, "kind": "unreachable", "error": "The figure renderer sent a broken answer."}
    if data.get("ok"):
        svg, w, h = data.get("svg"), data.get("width"), data.get("height")
        if (not isinstance(svg, str) or not svg.startswith("<svg") or not isinstance(w, (int, float))
                or not isinstance(h, (int, float)) or not 0 < w < 100_000 or not 0 < h < 100_000):
            return {"ok": False, "kind": "unreachable", "error": "The figure renderer sent a broken answer."}
        return {"ok": True, "svg": svg, "width": round(w, 2), "height": round(h, 2)}
    kind = data.get("kind") if data.get("kind") in CACHED_KINDS else "unreachable"
    return {"ok": False, "kind": kind, "error": str(data.get("error") or "The figure couldn't be drawn.")[:380]}


def _prune(db: DB) -> None:
    """Delete figures no note uses, once they are a day old (fresh ones may belong to a preview)."""
    stale = (select(Figure.key)
             .where(Figure.created_at < func.now() - timedelta(days=1),
                    ~exists().where(NoteFigure.figure_key == Figure.key))
             .limit(200))
    db.execute(delete(Figure).where(Figure.key.in_(stale)))


def ensure(db: DB, user: User, text: str | None, note_id=None) -> dict | None:
    """Draw the note's figures that aren't stored yet, and (with note_id) record which figures the note uses.

    Returns None when the text has no figures, else {"figures": n, "drawn": n, "problems": [...]}, where each
    problem is a sentence Claude or the user can act on. Commits its own work; the note itself is already saved.
    """
    blocks = figure_blocks(text)
    if not blocks and note_id is None:
        return None
    problems: list[str] = []
    if len(blocks) > MAX_PER_NOTE:
        problems.append(f"Only the first {MAX_PER_NOTE} figures of a note are drawn; this note has {len(blocks)}.")
        blocks = blocks[:MAX_PER_NOTE]
    sources = {figure_key(src): src for src, _ in blocks}          # same figure twice → drawn once
    keys = list(sources)
    known = {k: e for k, e in db.execute(select(Figure.key, Figure.error).where(Figure.key.in_(keys)))} if keys else {}
    missing = [k for k in keys if k not in known]
    too_long = [k for k in missing if len(sources[k]) > MAX_SOURCE]
    missing = [k for k in missing if k not in too_long]

    url, token, limit = _settings()
    if missing and not (url and token):
        problems.append("Figures can't be drawn yet: the figure renderer isn't set up on this server.")
        missing = []
    lock = None
    if missing:
        # One drawing per user at a time (per server process): parallel saves can't multiply the daily limit or
        # tie up the renderer. A second save while one draws reports "try again" instead of waiting.
        lock = _user_lock(user.id)
        if not lock.acquire(blocking=False):
            lock = None
            problems.append("Your other figures are still being drawn. Save the note again in a moment.")
            missing = []
    try:
        if missing:
            since = datetime.now(timezone.utc) - timedelta(days=1)
            used = db.scalar(select(func.count()).select_from(Figure)
                             .where(Figure.created_by == user.id, Figure.created_at >= since)) or 0
            allowed = max(0, limit - used)
            if len(missing) > allowed:
                problems.append(f"Daily limit reached ({limit} new figures a day): {len(missing) - allowed} figure(s) "
                                "will be drawn when the note is saved again tomorrow.")
                missing = missing[:allowed]
        if missing:
            # Give the database connection back before waiting on TeX (up to a minute): five slow saves must not
            # hold the whole connection pool while everyone else's pages wait.
            db.commit()
            with ThreadPoolExecutor(max_workers=min(PARALLEL, len(missing))) as pool:
                results = list(pool.map(lambda k: _call_renderer(url, token, sources[k]), missing))
            _store(db, user, missing, results, known, problems)
            db.commit()                              # before the lock goes: the next save must count these
    finally:
        if lock is not None:
            lock.release()

    for i, (src, _) in enumerate(blocks, 1):
        k = figure_key(src)
        if k in too_long:
            problems.append(f"Figure {i}: longer than {MAX_SOURCE} characters, so it isn't drawn.")
        elif known.get(k):
            problems.append(f"Figure {i}: {known[k]}")

    if note_id is not None:
        db.execute(delete(NoteFigure).where(NoteFigure.user_id == user.id, NoteFigure.note_id == note_id))
        for k in dict.fromkeys(k for k in keys if k in known):
            db.add(NoteFigure(user_id=user.id, note_id=note_id, figure_key=k))
    _prune(db)
    db.commit()
    if not blocks:
        return None
    drawn = sum(1 for src, _ in blocks if (k := figure_key(src)) in known and not known[k])
    return {"figures": len(blocks), "drawn": drawn, "problems": problems}


def _store(db: DB, user: User, missing: list[str], results: list[dict], known: dict, problems: list[str]) -> None:
    transient = 0
    for k, res in zip(missing, results):
        if res["ok"]:
            row = {"svg": res["svg"], "width": res["width"], "height": res["height"], "error": None}
        elif res["kind"] in CACHED_KINDS:
            row = {"svg": None, "width": None, "height": None, "error": res["error"]}
        else:
            transient += 1
            continue
        db.execute(insert(Figure).values(key=k, created_by=user.id, **row).on_conflict_do_nothing(index_elements=["key"]))
        known[k] = row["error"]
    if transient:
        problems.append(f"{transient} figure(s) couldn't be drawn right now (the renderer is busy or down). "
                        "Save the note again in a minute.")


_locks: dict = {}
_locks_guard = threading.Lock()


def _user_lock(user_id) -> threading.Lock:
    with _locks_guard:
        if len(_locks) > 10_000:                     # forget idle users' locks now and then
            for k in [k for k, v in _locks.items() if not v.locked()]:
                del _locks[k]
        return _locks.setdefault(user_id, threading.Lock())


def svg(db: DB, key: str) -> str | None:
    return db.scalar(select(Figure.svg).where(Figure.key == key))
