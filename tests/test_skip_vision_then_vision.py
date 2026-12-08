"""Transcript first, visuals later: `analyze --skip-vision`, then `analyze`.

For a long video the transcript is what you want first -- it is minutes on
Metal -- and the visual layer can follow. The second run already reused the
download, the transcript and the keyframes and filled in the descriptions, but
it then skipped merge as "already done", so the stored summary / hook / style
stayed the transcript-only one from the first pass: the visuals reached the
keyframe table and nothing that reads the analysis.

Now a run that adds descriptions to a video with an existing analysis re-merges
it (and re-scores under --score), without transcribing again. An analysis an
agent wrote via `ingest analysis` is left alone.
"""
from __future__ import annotations

import json
import os
import sqlite3
from unittest.mock import MagicMock

import pytest

from reel_scout import db
from reel_scout.analyze import pipeline
from reel_scout.transcribe.base import TranscriptResult, Segment
from reel_scout.vision.base import FrameDescription
from reel_scout.vision.keyframe import KeyframeInfo


def _harness(tmp_path, monkeypatch):
    d = str(tmp_path)
    monkeypatch.setattr(pipeline.config, "DATA_DIR", d)
    monkeypatch.setattr(pipeline.config, "KEYFRAMES_DIR", os.path.join(d, "kf"))
    monkeypatch.setattr(pipeline.config, "VIDEOS_DIR", os.path.join(d, "videos"))
    monkeypatch.setattr(pipeline.config, "SHOT_METRICS_ENABLED", False)
    monkeypatch.setattr(pipeline.config, "OCR_ENABLED", False)
    media = os.path.join(d, "talk.mp4")
    with open(media, "wb") as f:
        f.write(b"\x00")
    conn = sqlite3.connect(os.path.join(d, "t.db"))
    conn.row_factory = sqlite3.Row
    db.init_db(conn)
    url = "https://www.youtube.com/watch?v=longtalk001"
    vid = db.upsert_video(conn, platform="youtube", platform_id="longtalk001", url=url,
                          title="t", duration_sec=3600.0, file_path=media,
                          file_size_bytes=1)

    def fake_extract(video_path, out_dir, video_id, **kw):
        os.makedirs(out_dir, exist_ok=True)
        frames = []
        for i in range(3):
            p = os.path.join(out_dir, "f%d.jpg" % i)
            with open(p, "wb") as f:
                f.write(b"\xff\xd8\xff")
            frames.append(KeyframeInfo(frame_index=i, timestamp_sec=i * 600.0,
                                       file_path=p, strategy="interval"))
        return frames

    monkeypatch.setattr(pipeline, "extract_keyframes", fake_extract)
    monkeypatch.setattr(pipeline, "fallback_blocked_because",
                        lambda *a, **k: "no fallback in this test")

    transcribes = []
    asr = MagicMock()

    def _transcribe(path, *a, **k):
        transcribes.append(path)
        return TranscriptResult(
            language="en", text_full="hello there",
            segments=[Segment(start=0.0, end=2.0, text="hello there")],
            model="fake")
    asr.transcribe.side_effect = _transcribe
    monkeypatch.setattr(pipeline, "get_transcriber", lambda *a, **k: asr)
    import reel_scout.transcribe as _tr
    monkeypatch.setattr(_tr, "find_subtitle", lambda p: None)
    monkeypatch.setattr(pipeline.ffprobe, "probe_audio_stream_count", lambda p: 1)

    merges = []

    def fake_merge(c, v):
        described = db.get_described_keyframe_ids(c, v)
        merges.append(len(described))
        db.save_analysis(c, v, "summary with %d frames" % len(described), "[]", "{}",
                         "{}", "{}", json.dumps({"summary": "x"}))
    monkeypatch.setattr(pipeline, "merge_analysis", fake_merge)
    return conn, url, vid, transcribes, merges


def _ok_vlm():
    vlm = MagicMock()
    vlm.describe_frame.return_value = FrameDescription(
        description="a speaker at a podium", objects=[], text_in_frame="")
    return vlm


def _opts(**kw):
    kw.setdefault("skip_audio", True)
    kw.setdefault("skip_diarize", True)
    return pipeline.PipelineOptions(**kw)


def test_second_pass_fills_vision_and_remerges_without_retranscribing(
        tmp_path, monkeypatch):
    conn, url, vid, transcribes, merges = _harness(tmp_path, monkeypatch)
    try:
        monkeypatch.setattr(pipeline, "get_vlm",
                            lambda *a, **k: pytest.fail("VLM under --skip-vision"))
        pipeline._process_single(conn, url, _opts(skip_vision=True))
        assert len(transcribes) == 1
        assert merges == [0]

        monkeypatch.setattr(pipeline, "get_vlm", lambda *a, **k: _ok_vlm())
        pipeline._process_single(conn, url, _opts())
        assert len(transcribes) == 1, "the second pass transcribed again"
        assert len(db.get_described_keyframe_ids(conn, vid)) == 3
        assert merges == [0, 3], "the analysis still predates the visual layer"
        assert db.get_analysis(conn, vid)["summary"] == "summary with 3 frames"

        # A third run with nothing new does not merge again.
        pipeline._process_single(conn, url, _opts())
        assert merges == [0, 3]
    finally:
        conn.close()


def test_an_agent_written_analysis_is_not_overwritten(tmp_path, monkeypatch):
    conn, url, vid, transcribes, merges = _harness(tmp_path, monkeypatch)
    try:
        pipeline._process_single(conn, url, _opts(skip_vision=True))
        db.save_analysis(conn, vid, "agent summary", "[]", "{}", "{}", "{}",
                         json.dumps({"summary": "agent", "_source": "agent:claude"}))
        monkeypatch.setattr(pipeline, "get_vlm", lambda *a, **k: _ok_vlm())
        pipeline._process_single(conn, url, _opts())
        assert merges == [0]
        assert db.get_analysis(conn, vid)["summary"] == "agent summary"
    finally:
        conn.close()
