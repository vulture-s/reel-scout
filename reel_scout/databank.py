"""The databank surface (``/scout``): find a clip, take it apart, build a board.

One static page plus the read API it needs. Annotations keep going through
``annotate`` and boards through ``boards``; this module only reads.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs

from . import db

ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "databank")
_ASSETS = {"": ("index.html", "text/html; charset=utf-8"),
           "app.css": ("app.css", "text/css; charset=utf-8"),
           "app.js": ("app.js", "text/javascript; charset=utf-8"),
           "tv-red.webp": ("tv-red.webp", "image/webp"),
           "tv-orange.webp": ("tv-orange.webp", "image/webp"),
           "tv-trinitron.webp": ("tv-trinitron.webp", "image/webp")}

# yt-dlp's placeholder for an Instagram post without a caption title.
_PLACEHOLDER = re.compile(r"^(Video|Reel|Photo|Post) by \S+$")
# "This video shows X" as a title should read "X". Without the opening verb the
# rest stands on its own; when the verb is not one we know, keep the sentence.
_LEAD_IN = re.compile(
    r"^(?:(?:這|一)(?:段|支|部|則)(?:影片|短片)(?:主要)?"
    r"(?:(?:講述|展示|介紹|探討|討論|描述|分享|說明|呈現|提供|記錄|分析|解釋|示範|強調)了?"
    r"(?![的者性和與並及、，]))"
    r"|(?:This|The) (?:video|clip|reel) (?:provides|discusses|demonstrates|features|"
    r"showcases|explores|illustrates|explains|introduces|details|shows|presents|"
    r"highlights|describes|covers|compares|captures)\s+)(?=.)")


def asset(name: str) -> Optional[Tuple[bytes, str]]:
    if name not in _ASSETS:
        return None
    filename, ctype = _ASSETS[name]
    with open(os.path.join(ASSET_DIR, filename), "rb") as f:
        return f.read(), ctype


def _display_title(title: Optional[str], summary: Optional[str]) -> Tuple[str, bool]:
    """(text, is_model_written). A placeholder title says nothing, so the first
    sentence of the summary stands in -- flagged, because a model wrote it."""
    title = " ".join((title or "").split())
    if title and not _PLACEHOLDER.match(title):
        return title, False
    if summary:
        first = re.split(r"(?<=[。！？])|(?<=[.!?])\s", summary.strip(), maxsplit=1)[0]
        bare = _LEAD_IN.sub("", first)
        return bare[:1].upper() + bare[1:], True
    return title or "(untitled)", False


def list_clips(conn: db.sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT v.id, v.platform, v.title, v.uploader, v.duration_sec, v.created_at,
                  a.summary, a.opening_type, a.content_type,
                  n.note, n.starred,
                  EXISTS (SELECT 1 FROM board_slots b WHERE b.video_id = v.id) AS used,
                  (SELECT k.id FROM keyframes k WHERE k.video_id = v.id AND """ + db._CURRENT_RUN + """
                    ORDER BY k.timestamp_sec LIMIT 1) AS keyframe_id
             FROM videos v JOIN analyses a ON a.video_id = v.id
             LEFT JOIN video_annotations n ON n.video_id = v.id
            WHERE v.status = 'analyzed'
            ORDER BY v.created_at DESC, v.id""").fetchall()
    from . import translate as tr
    zh = {t["video_id"]: t for t in conn.execute(
        "SELECT * FROM translations WHERE kind = 'summary' AND ref = '' AND lang = ?", (tr.LANG,))}
    out = []
    for r in rows:
        d = dict(r)
        t = zh.get(d["id"])
        summary = d["summary"]
        if summary and t is not None and t["text"] and not tr.is_stale(t, summary):
            summary = t["text"]
        d["summary"] = summary or ""
        d["raw_title"] = d["title"] or ""
        d["title"], d["title_by_model"] = _display_title(d["title"], summary)
        out.append(d)
    return out


def find_words(conn: db.sqlite3.Connection, words: List[str]) -> Dict[str, Dict[str, List[str]]]:
    """Clips where each word was *said* or *seen*, for text too big to send to
    the page. Titles, notes and summaries are matched client-side."""
    seen_sql = ("SELECT DISTINCT k.video_id FROM keyframes k "
                "JOIN vision_descriptions d ON d.keyframe_id = k.id WHERE " + db._CURRENT_RUN +
                " AND (instr(lower(d.description), :w) OR instr(lower(d.text_in_frame), :w))")
    out = {}
    for word in words[:8]:
        w = {"w": word.lower()}
        out[word] = {
            "said": [r[0] for r in conn.execute(
                "SELECT video_id FROM transcripts WHERE instr(lower(text_full), :w) UNION "
                "SELECT video_id FROM translations WHERE kind = 'transcript_segment' "
                "AND instr(lower(text), :w)", w)],
            "seen": [r[0] for r in conn.execute(
                seen_sql + " UNION SELECT video_id FROM translations "
                "WHERE kind = 'description' AND instr(lower(text), :w)", w)],
        }
    return out


def _anatomy(view: Dict[str, Any], shots: List[Dict[str, Any]]) -> Dict[str, Any]:
    """How the clip is put together, in the words the page shows.

    Same rows as ``/inspect``; only the wording is settled here, because this
    page has one language.
    """
    from . import config, i18n
    from .inspector import _SCORE_DIMS, _family, _zh_for
    zh = i18n.STRINGS["zh"]

    def word(value: Any) -> str:
        return zh.get(i18n.value_key(value) or "", str(value))

    def told(kind: str, text: Any) -> str:
        return _zh_for(view, kind, "", text or "") or (text or "")

    hook, style = view.get("hook") or {}, view.get("style") or {}
    facts = [("段落結構", word(view.get("content_structure") or "")),
             ("內容類型", word(view.get("content_type") or "")),
             ("形式", word(style.get("format") or "")),
             ("節奏", word(style.get("pacing") or "")),
             ("開場方式", word(hook.get("opening_type") or "")),
             ("開場文字", told("opening_text", hook.get("opening_text"))),
             ("行動呼籲", word(hook.get("cta_type") or "")),
             ("呼籲文字", told("cta_text", hook.get("cta_text")))]

    grammar = view.get("shot_grammar") or {}
    read = {r["idx"]: r for r in grammar.get("rows") or []}
    out = []
    for s in shots:
        r = read.get(s["idx"]) or {}
        size, move = r.get("size"), r.get("movement")
        out.append({"start": s["start_sec"], "end": s["end_sec"], "family": _family(size),
                    "size": word(size) if size and size != "UNKNOWN" else "",
                    "move": word(move) if move and move not in ("unknown", "unsupported") else ""})

    score = view.get("score") or {}
    dims = [{"key": k, "label": zh.get("dim." + k, label), "value": score[k],
             "weight": config.SCORE_WEIGHTS[k]}
            for k, label in _SCORE_DIMS if k in config.SCORE_WEIGHTS and score.get(k) is not None]
    return {"facts": [[k, v] for k, v in facts if v],
            "shots": out,
            "families": {f: zh["sgf." + f] for f in ("close", "mcu", "mid", "wide")},
            "sized": [grammar.get("scaled") or 0, grammar.get("labelled") or 0],
            "score": {"overall": score.get("overall"), "dims": dims,
                      "reasoning": told("reasoning", score.get("reasoning")),
                      "model": score.get("model_used") or ""} if dims else None,
            "marks": [{"t": m["t_sec"], "label": m.get("label") or "", "note": m.get("note") or ""}
                      for m in view.get("marks") or []]}


def _post(view: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The post the clip came from: its text, its counts, what else was in it."""
    post = view.get("post")
    if not post:
        return None
    media = []
    for m in post.get("media") or []:
        media.append({"idx": m["idx"], "kind": m["kind"],
                      "image_id": m["id"] if m["kind"] == "image" and m.get("file_path") else None,
                      "clip_id": m.get("analyzed_video_id"), "request": m.get("request_status"),
                      "error": m.get("request_error") or ""})
    return {"id": post["video_id"], "caption": post.get("caption") or "",
            "thread": post.get("self_thread") or [], "fetched_at": post.get("fetched_at") or "",
            "counts": [[n, post[k]] for n, k in (("讚", "like_count"), ("回覆", "reply_count"),
                                                ("轉發", "repost_count"), ("引用", "quote_count"))
                       if post.get(k) is not None],
            "media": media}


def get_clip(conn: db.sqlite3.Connection, video_id: str) -> Optional[Dict[str, Any]]:
    from .inspector import _plain, _zh_for, build_inspect_view
    view = build_inspect_view(conn, video_id)
    if view is None:
        return None
    summary = view.get("summary") or ""
    summary = _zh_for(view, "summary", "", summary) or summary
    shots = [dict(s) for s in db.get_shots(conn, video_id)]
    frames = [dict(k) for k in view["keyframes"] if k["timestamp_sec"] is not None]
    frames.sort(key=lambda k: k["timestamp_sec"])
    dur = float(view.get("duration") or 0.0)
    how = _anatomy(view, shots)
    look = {s["start"]: s for s in how["shots"]}
    cells = []  # type: List[Dict[str, Any]]
    seen = set()
    for i, k in enumerate(frames):
        ts = float(k["timestamp_sec"])
        shot = next((s for s in shots if s["start_sec"] <= ts < s["end_sec"]), None)
        if shot is not None:
            if shot["idx"] in seen:
                continue  # one still per shot; the shot is the unit being borrowed
            seen.add(shot["idx"])
            start, end = shot["start_sec"], shot["end_sec"]
        else:
            start = ts
            end = float(frames[i + 1]["timestamp_sec"]) if i + 1 < len(frames) else max(dur, ts)
        desc = k.get("description") or ""
        desc = _zh_for(view, "description", str(k["id"]), desc) or desc
        cells.append({"keyframe_id": k["id"], "t_sec": round(ts, 3), "start_sec": round(start, 3),
                      "dur_sec": round(max(end - start, 0.0), 2), "measured": shot is not None,
                      "look": [w for w in (look[start]["size"], look[start]["move"]) if w]
                      if shot is not None else [],
                      "description": desc})
    row = db.get_video(conn, video_id)
    title, by_model = _display_title(row["title"], summary)
    from . import annotate
    return {"id": video_id, "title": title, "title_by_model": by_model,
            "platform": view["platform"], "uploader": view.get("uploader"), "url": view["url"],
            "duration_sec": dur, "summary": summary, "has_video": bool(view.get("has_video")),
            "shot_count": len(shots), "cells": cells,
            "how": how, "post": _post(view), "speech": view.get("transcript") or "",
            "segments": [{"start": s["start"], "end": s["end"], "text": _plain(s["text"]),
                          "zh": _plain(_zh_for(view, "transcript_segment", s["ref"], s["text"]))}
                         for s in view.get("segments") or []],
            "note": annotate.get(conn, video_id).get("note") or ""}


def read_api(conn: db.sqlite3.Connection, path: str, query: str = "") -> Tuple[int, Dict[str, Any]]:
    if path == "/api/find":
        words = parse_qs(query).get("q", [""])[0][:200].split()
        return 200, {"words": find_words(conn, words)}
    if path == "/api/clips":
        return 200, {"clips": list_clips(conn)}
    clip = get_clip(conn, path[len("/api/clips/"):])
    return (200, {"clip": clip}) if clip else (404, {"error": "no such clip"})
