"""A stored reply that holds no analysis does not count as "already done".

Libraries written before the merge checked its replies hold rows built from `{}`
or `{"error": ...}`. The clip is marked analyzed, and every later run printed
"Skipping analysis (already done)" and moved on.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from reel_scout import config, db, scorer
from reel_scout.analyze import merger, pipeline
from reel_scout.audio import loudness

GOOD = {"summary": "a man fixes a bike", "topics": ["bikes"]}
URL = "https://www.youtube.com/watch?v=aaaaaaaaaaa"


class _LLM(object):
    model = "fake"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.asked = 0

    def complete(self, prompt, **kw):
        self.asked += 1
        return self.replies.pop(0)


def _no_audio(_path):
    raise loudness.NoAudio("not a real video")


@pytest.fixture
def clip(temp_db, monkeypatch, tmp_path):
    """A clip with everything stored except what each test adds."""
    monkeypatch.setattr(config, "SHOT_METRICS_ENABLED", False)
    monkeypatch.setattr(config, "OCR_ENABLED", False)
    monkeypatch.setattr(loudness, "measure", _no_audio)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00")
    config.ensure_dirs()
    conn = db.get_connection()
    vid = db.upsert_video(conn, "youtube", "aaaaaaaaaaa", URL, title="t", duration_sec=5.0,
                          file_path=str(media))
    db.save_transcript(conn, vid, language="en", text_full="hello", segments_json="[]",
                       whisper_model="fake", duration_sec=5.0)
    db.save_keyframes(conn, vid, [{"frame_index": 0, "timestamp_sec": 0.0,
                                   "file_path": "f0.jpg", "strategy": "scene"}])
    yield SimpleNamespace(conn=conn, id=vid)
    conn.close()


def _store(clip, blob):
    """As the previous version stored a reply: whatever it was, plus the columns."""
    db.save_analysis(clip.conn, clip.id, summary=blob.get("summary", ""), topics_json="[]",
                     hooks_json="{}", style_json="{}", engagement_signals_json="{}",
                     full_json=json.dumps(blob))


def _run(clip, monkeypatch, llm, **options):
    for module in (merger, scorer):
        monkeypatch.setattr(module, "get_llm", lambda *a: llm)
    return pipeline._process_single(
        clip.conn, URL, pipeline.PipelineOptions(skip_vision=True, **options))


@pytest.mark.parametrize("stored", [
    {}, {"error": "not enough information"}, {"summary": "{\n", "error": "failed to parse JSON"},
    {"measured": {"shot_count": 3}},
], ids=["empty", "error", "carcass", "measured"])
def test_an_unusable_stored_analysis_is_merged_again(clip, monkeypatch, stored):
    _store(clip, stored)
    llm = _LLM(json.dumps(GOOD))
    _run(clip, monkeypatch, llm)
    assert llm.asked == 1
    assert db.get_analysis(clip.conn, clip.id)["summary"] == GOOD["summary"]


def test_a_usable_stored_analysis_is_left_alone(clip, monkeypatch):
    _store(clip, GOOD)
    before = tuple(db.get_analysis(clip.conn, clip.id))
    _run(clip, monkeypatch, _LLM())
    assert tuple(db.get_analysis(clip.conn, clip.id)) == before


def test_a_clip_with_no_usable_reply_is_tried_again_next_time(clip, monkeypatch):
    with pytest.raises(ValueError):
        _run(clip, monkeypatch, _LLM("{}", "{}"))
    assert db.get_analysis(clip.conn, clip.id) is None
    assert db.get_video(clip.conn, clip.id)["status"] != "analyzed"

    _run(clip, monkeypatch, _LLM(json.dumps(GOOD)))
    assert db.get_analysis(clip.conn, clip.id)["summary"] == GOOD["summary"]
    assert db.get_video(clip.conn, clip.id)["status"] == "analyzed"


def test_the_score_of_an_unusable_analysis_is_redone_with_it(clip, monkeypatch):
    dims = ("hook_strength", "visual_storytelling", "pacing", "structure")
    _store(clip, {})
    clip.conn.execute(
        "INSERT INTO scores (video_id, hook_strength, visual_storytelling, pacing, structure, "
        "overall, model_used) VALUES (?,0,0,0,0,0,'old')", (clip.id,))
    clip.conn.commit()
    score = json.dumps(dict({d: 7 for d in dims}, reasoning="r"))

    _run(clip, monkeypatch, _LLM(json.dumps(GOOD), score), score=True)
    assert db.get_score(clip.conn, clip.id)["overall"] == 7.0

    _run(clip, monkeypatch, _LLM(), score=True)      # and only that once
