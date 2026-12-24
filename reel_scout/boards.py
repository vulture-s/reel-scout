"""Shot boards -- "what I am going to shoot", built from frames in the library.

A board is an ordered list of slots. A slot points at a moment in someone
else's clip (``video_id`` + ``t_sec``) and carries the operator's own two
decisions: how long it should last and what they will shoot instead.

The still is resolved from ``t_sec`` when a board is read, not stored as a
keyframe id: re-extracting keyframes replaces every id, and a board must not
lose its pictures because an analysis was re-run.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from . import db

MAX_TITLE_LEN = 120
MAX_NOTE_LEN = 1000
MAX_SLOTS = 200
MAX_DUR_SEC = 3600.0


class BoardError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _text(value: Any, limit: int, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise BoardError("%s must be text" % what)
    if len(value) > limit:
        # Refused, not truncated: silently losing the end of what someone typed
        # is worse than asking them to shorten it.
        raise BoardError("%s is longer than %d characters" % (what, limit))
    return value


def _seconds(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BoardError("%s must be a number" % what)
    try:
        num = float(value)
    except OverflowError:
        raise BoardError("%s is out of range" % what)
    if not math.isfinite(num) or num < 0 or num > MAX_DUR_SEC * 24:
        raise BoardError("%s is out of range" % what)
    return num


def _clean_slot(conn: db.sqlite3.Connection, raw: Any) -> Tuple[str, float, float, str]:
    if not isinstance(raw, dict):
        raise BoardError("slot must be an object")
    video_id = raw.get("video_id")
    if not isinstance(video_id, str) or db.get_video(conn, video_id) is None:
        raise BoardError("no such video", status=404)
    dur = _seconds(raw.get("dur_sec"), "dur_sec")
    if dur > MAX_DUR_SEC:
        raise BoardError("dur_sec is out of range")
    return (video_id, _seconds(raw.get("t_sec"), "t_sec"), dur,
            _text(raw.get("note"), MAX_NOTE_LEN, "note"))


def list_boards(conn: db.sqlite3.Connection) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        """SELECT b.id, b.title, b.rev, b.updated_at, COUNT(s.id) AS slots
           FROM boards b LEFT JOIN board_slots s ON s.board_id = b.id
           GROUP BY b.id ORDER BY b.id DESC""")]


def _row(conn: db.sqlite3.Connection, board_id: int) -> Any:
    row = conn.execute("SELECT * FROM boards WHERE id = ?", (board_id,)).fetchone()
    if row is None:
        raise BoardError("no such board", status=404)
    return row


def get_board(conn: db.sqlite3.Connection, board_id: int) -> Dict[str, Any]:
    out = dict(_row(conn, board_id))
    slots = []
    frames = {}  # type: Dict[str, List[Dict[str, Any]]]
    for r in conn.execute(
            """SELECT s.id, s.video_id, s.t_sec, s.dur_sec, s.note, v.title, v.uploader, v.url
               FROM board_slots s JOIN videos v ON v.id = s.video_id
               WHERE s.board_id = ? ORDER BY s.position""", (board_id,)):
        slot = dict(r)
        vid = slot["video_id"]
        if vid not in frames:
            frames[vid] = [dict(k) for k in db.get_keyframes_with_descriptions(conn, vid)
                           if k["timestamp_sec"] is not None]
        near = min(frames[vid], key=lambda k: abs(k["timestamp_sec"] - slot["t_sec"]),
                   default=None)
        slot["keyframe_id"] = near["id"] if near else None
        slots.append(slot)
    out["slots"] = slots
    return out


def create_board(conn: db.sqlite3.Connection, title: Any = "") -> Dict[str, Any]:
    cur = conn.execute("INSERT INTO boards (title) VALUES (?)",
                       (_text(title, MAX_TITLE_LEN, "title"),))
    conn.commit()
    return get_board(conn, int(cur.lastrowid))


def save_board(conn: db.sqlite3.Connection, board_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Replace a board's title and slots.

    ``rev`` must be the one the caller read. Two open tabs would otherwise
    overwrite each other, and the losing tab would never know.
    """
    raw = payload.get("slots")
    if not isinstance(raw, list):
        raise BoardError("slots must be a list")
    if len(raw) > MAX_SLOTS:
        raise BoardError("more than %d slots" % MAX_SLOTS)
    title = _text(payload.get("title"), MAX_TITLE_LEN, "title")
    slots = [_clean_slot(conn, s) for s in raw]
    _row(conn, board_id)
    with conn:
        cur = conn.execute(
            """UPDATE boards SET title = ?, rev = rev + 1, updated_at = datetime('now')
               WHERE id = ? AND rev = ?""", (title, board_id, payload.get("rev")))
        if cur.rowcount != 1:
            raise BoardError("board changed somewhere else", status=409)
        conn.execute("DELETE FROM board_slots WHERE board_id = ?", (board_id,))
        conn.executemany(
            """INSERT INTO board_slots (board_id, position, video_id, t_sec, dur_sec, note)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [(board_id, i) + s for i, s in enumerate(slots)])
    return get_board(conn, board_id)


def add_slot(conn: db.sqlite3.Connection, board_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    slot = _clean_slot(conn, payload)
    _row(conn, board_id)
    with conn:
        # The write comes first so the count below is read under the write lock.
        conn.execute("UPDATE boards SET rev = rev + 1, updated_at = datetime('now') WHERE id = ?",
                     (board_id,))
        n, last = conn.execute("SELECT COUNT(*), COALESCE(MAX(position), -1) FROM board_slots "
                               "WHERE board_id = ?", (board_id,)).fetchone()
        if n >= MAX_SLOTS:
            raise BoardError("more than %d slots" % MAX_SLOTS)
        conn.execute(
            """INSERT INTO board_slots (board_id, position, video_id, t_sec, dur_sec, note)
               VALUES (?, ?, ?, ?, ?, ?)""", (board_id, last + 1) + slot)
    return get_board(conn, board_id)


def handle_api(conn: db.sqlite3.Connection, method: str, path: str,
               payload: Optional[Dict[str, Any]]) -> Tuple[int, Dict[str, Any]]:
    payload = payload or {}
    try:
        if path == "/api/boards":
            if method == "GET":
                return 200, {"boards": list_boards(conn)}
            return 200, {"board": create_board(conn, payload.get("title"))}
        raw, _, action = path[len("/api/boards/"):].partition("/")
        if not (raw.isascii() and raw.isdigit()) or len(raw) > 12 or action not in ("", "add"):
            return 404, {"error": "no such board"}
        if method == "GET":
            return 200, {"board": get_board(conn, int(raw))}
        fn = add_slot if action else save_board
        return 200, {"board": fn(conn, int(raw), payload)}
    except BoardError as exc:
        return exc.status, {"error": str(exc)}
