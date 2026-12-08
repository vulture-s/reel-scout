"""`show_video` on a long video: read a window, or only some blocks.

A 15-140 minute talk returned everything at once -- the whole `text_full`,
every keyframe up to the cap (the *first* 12, so a window past minute two was
unreachable), the whole analysis timeline. Reading one stretch of the talk
cost the context of all of it. `start_sec` / `end_sec` cut transcript text,
segments, keyframes and timeline to a range; `fields` drops whole blocks.
Without either, the payload is unchanged.
"""
from __future__ import annotations

import json
import sqlite3

from reel_scout import db
from reel_scout.mcp import tools


def _seed(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        vid = db.upsert_video(conn, platform="youtube", platform_id="long1",
                              url="https://www.youtube.com/watch?v=long1",
                              title="Talk", duration_sec=3600.0)
        segs = [{"start": i * 60.0, "end": i * 60.0 + 50.0, "text": "seg%d" % i,
                 "confidence": 0.9} for i in range(60)]
        db.save_transcript(conn, vid, language="en",
                           text_full=" ".join(s["text"] for s in segs),
                           segments_json=json.dumps(segs), whisper_model="fake",
                           duration_sec=3600.0)
        db.save_keyframes(conn, vid, [
            {"frame_index": i, "timestamp_sec": i * 120.0,
             "file_path": "/nonexistent/%d.jpg" % i, "strategy": "interval"}
            for i in range(30)])
        full = {"summary": "s", "timeline": [
            {"timestamp": "0-60s", "event": "intro"},
            {"timestamp": "600-900s", "event": "middle"},
            {"timestamp": "3000-3600s", "event": "end"},
            {"timestamp": "around the end", "event": "unparsable"}]}
        db.save_analysis(conn, vid, "s", "[]", "{}", "{}", "[]", json.dumps(full))
        conn.commit()
        return vid
    finally:
        conn.close()


def _show(**args):
    res = tools.call_tool("show_video", args)
    assert not res.get("isError"), res
    return json.loads(res["content"][0]["text"])


def test_default_payload_is_unchanged(temp_db):
    vid = _seed(temp_db)
    out = _show(video_id=vid)
    assert out["transcript"]["text_full"].startswith("seg0 seg1")
    assert out["transcript"]["text_full"].endswith("seg59")
    assert "segments" not in out["transcript"]
    assert len(out["keyframes"]) == 12 and out["keyframes_total"] == 30
    assert len(out["analysis"]["full"]["timeline"]) == 4
    assert "window" not in out


def test_window_cuts_transcript_keyframes_and_timeline(temp_db):
    vid = _seed(temp_db)
    out = _show(video_id=vid, start_sec=600, end_sec=900, include_segments=True)
    assert out["window"] == {"start_sec": 600.0, "end_sec": 900.0}
    assert out["transcript"]["text_full"] == "seg10 seg11 seg12 seg13 seg14"
    assert [s["text"] for s in out["transcript"]["segments"]] == [
        "seg10", "seg11", "seg12", "seg13", "seg14"]
    assert out["transcript"]["segment_count"] == 60  # still the whole-video figure
    assert [k["timestamp_sec"] for k in out["keyframes"]] == [600.0, 720.0, 840.0]
    assert out["keyframes_total"] == 3
    assert [e["event"] for e in out["analysis"]["full"]["timeline"]] == [
        "middle", "unparsable"]


def test_open_ended_window(temp_db):
    vid = _seed(temp_db)
    out = _show(video_id=vid, start_sec=3300)
    assert out["window"]["end_sec"] is None
    assert out["transcript"]["text_full"] == "seg55 seg56 seg57 seg58 seg59"


def test_fields_selects_blocks(temp_db):
    vid = _seed(temp_db)
    out = _show(video_id=vid, fields=["analysis", "score"])
    assert set(out) == {"video", "analysis", "score"}


def test_bad_window_and_fields_are_errors(temp_db):
    vid = _seed(temp_db)
    for args in ({"start_sec": 50, "end_sec": 10}, {"start_sec": "x"},
                 {"fields": ["nope"]}, {"fields": "analysis"}):
        res = tools.call_tool("show_video", dict(video_id=vid, **args))
        assert res["isError"] is True, args
