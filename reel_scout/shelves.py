"""Shelves -- the operator's own groups, except a clip can be on several.

A shelf *is* an annotation group: same row, same name, same id, so the groups
made before this existed are already shelves and the older surfaces keep
working. What is new lives in two tables beside it: ``shelf_items`` (a clip may
be on any number of shelves) and ``shelf_queries`` (a shelf that remembers a
search, so clips saved later turn up on it by themselves).

Membership is the union of ``shelf_items`` and the one group a clip may be filed
under in ``video_annotations``. It is read that way rather than copied across,
so there is no second copy to drift when the older surfaces write a group.
Clips matched by a remembered search are worked out by the page, not stored.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from . import annotate, db

MAX_QUERY_LEN = 200


def list_shelves(conn: db.sqlite3.Connection) -> List[Dict[str, Any]]:
    out = [{"id": r["id"], "name": r["name"], "query": r["query"] or "", "video_ids": []}
           for r in conn.execute(
               """SELECT g.id, g.name, q.query FROM annotation_groups g
                  LEFT JOIN shelf_queries q ON q.group_id = g.id
                  ORDER BY g.sort_order, g.name""")]
    by_id = {s["id"]: s for s in out}
    for r in conn.execute(
            """SELECT group_id, video_id FROM shelf_items
               UNION SELECT group_id, video_id FROM video_annotations
                     WHERE group_id IS NOT NULL
               ORDER BY 1, 2"""):
        by_id[r["group_id"]]["video_ids"].append(r["video_id"])
    return out


def get_shelf(conn: db.sqlite3.Connection, shelf_id: int) -> Dict[str, Any]:
    for shelf in list_shelves(conn):
        if shelf["id"] == shelf_id:
            return shelf
    raise annotate.AnnotateError("no such shelf", status=404)


def create_shelf(conn: db.sqlite3.Connection, name: Any, query: Any = None) -> Dict[str, Any]:
    if query is not None and not isinstance(query, str):
        raise annotate.AnnotateError("query must be text")
    query = (query or "").strip()
    if len(query) > MAX_QUERY_LEN:
        raise annotate.AnnotateError("query is longer than %d characters" % MAX_QUERY_LEN)
    shelf_id = int(annotate.add_group(conn, name)["id"])
    if query:
        with conn:
            conn.execute("INSERT INTO shelf_queries (group_id, query) VALUES (?, ?)",
                         (shelf_id, query))
    return get_shelf(conn, shelf_id)


def _video(conn: db.sqlite3.Connection, video_id: Any) -> str:
    if not isinstance(video_id, str) or db.get_video(conn, video_id) is None:
        raise annotate.AnnotateError("no such video", status=404)
    return video_id


def add_item(conn: db.sqlite3.Connection, shelf_id: int, video_id: Any) -> Dict[str, Any]:
    get_shelf(conn, shelf_id)
    with conn:
        conn.execute("INSERT OR IGNORE INTO shelf_items (group_id, video_id) VALUES (?, ?)",
                     (shelf_id, _video(conn, video_id)))
    return get_shelf(conn, shelf_id)


def remove_item(conn: db.sqlite3.Connection, shelf_id: int, video_id: Any) -> Dict[str, Any]:
    get_shelf(conn, shelf_id)
    vid = _video(conn, video_id)
    with conn:
        conn.execute("DELETE FROM shelf_items WHERE group_id = ? AND video_id = ?",
                     (shelf_id, vid))
        # Otherwise a clip filed the older way could never be taken off.
        conn.execute("UPDATE video_annotations SET group_id = NULL, updated_at = datetime('now') "
                     "WHERE group_id = ? AND video_id = ?", (shelf_id, vid))
    return get_shelf(conn, shelf_id)


def handle_api(conn: db.sqlite3.Connection, method: str, path: str,
               payload: Optional[Dict[str, Any]]) -> Tuple[int, Dict[str, Any]]:
    """Renaming and removing a shelf go through ``/api/groups/<id>``: same row."""
    payload = payload or {}
    try:
        if path == "/api/shelves":
            if method == "GET":
                return 200, {"shelves": list_shelves(conn)}
            return 200, {"shelf": create_shelf(conn, payload.get("name"), payload.get("query"))}
        raw, _, action = path[len("/api/shelves/"):].partition("/")
        fn = {"add": add_item, "remove": remove_item}.get(action)
        if method != "POST" or fn is None or not (raw.isascii() and raw.isdigit()) or len(raw) > 12:
            return 404, {"error": "no such shelf"}
        return 200, {"shelf": fn(conn, int(raw), payload.get("video_id"))}
    except annotate.AnnotateError as exc:
        return exc.status, {"error": str(exc)}
