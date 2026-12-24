"""Two videos in one Instagram carousel are two clips.

They shared one row, keyed on the bare post code: whichever slide was analyzed
first answered for every other link into the post, and "Skipping download
(already exists)" was the only trace of it.

Driven through the pipeline with a real database and the real crawler; only
yt-dlp and the transcriber are faked. The fake yt-dlp behaves like the real one
in the way that matters here -- it leaves an existing output file alone.
"""
from __future__ import annotations

import json
import os
import subprocess
from types import SimpleNamespace

import pytest

from reel_scout import config, db
from reel_scout.analyze import pipeline
from reel_scout.audio import loudness
from reel_scout.crawl import instagram
from reel_scout.crawl.instagram import InstagramCrawler
from reel_scout.transcribe.base import Segment, TranscriptResult
from reel_scout.vision.keyframe import KeyframeInfo

POST = "https://www.instagram.com/p/CAROUSEL01/"


class _YtDlp(object):
    """A post whose slides are given as {index: "video" | "photo"}."""

    def __init__(self, slides):
        self.slides = slides
        self.fetched = []

    def __call__(self, cmd, **_kw):
        if "--dump-json" in cmd:
            videos = [i for i in sorted(self.slides) if self.slides[i] == "video"]
            out = "\n".join(json.dumps({
                "id": "S%d" % i, "playlist_index": i if len(self.slides) > 1 else None,
                "title": "slide %d" % i, "uploader": "someone", "duration": 5,
                "formats": [{"format_id": "1"}]}) for i in videos)
            return subprocess.CompletedProcess(cmd, 0, out, "")
        slide = int(cmd[cmd.index("--playlist-items") + 1]) if "--playlist-items" in cmd else 1
        path = cmd[cmd.index("-o") + 1].replace("%(ext)s", "mp4")
        self.fetched.append(slide)
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("words of slide %d" % slide)
        return subprocess.CompletedProcess(cmd, 0, "", "")


class _Transcriber(object):
    """Hears whatever is in the file it is handed."""

    def transcribe(self, path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        return TranscriptResult(language="en", text_full=text, model="fake", duration_sec=5.0,
                                segments=[Segment(start=0.0, end=5.0, text=text)])


def _merge(conn, video_id):
    db.save_analysis(conn, video_id, summary="about " + _heard(conn, video_id),
                     topics_json="[]", hooks_json="{}", style_json="{}",
                     engagement_signals_json="{}", full_json="{}")


def _no_audio(_path):
    raise loudness.NoAudio("not a real video")


@pytest.fixture
def conn(temp_db, monkeypatch):
    monkeypatch.setattr(instagram, "get_limiter", lambda _p: SimpleNamespace(wait=lambda: None))
    monkeypatch.setattr(instagram.ffprobe, "warn_if_not_apple_playable", lambda *a: None)
    monkeypatch.setattr(pipeline.ffprobe, "probe_audio_stream_count", lambda _p: 1)
    monkeypatch.setattr(pipeline, "get_transcriber", lambda _b: _Transcriber())
    monkeypatch.setattr(pipeline, "extract_keyframes",
                        lambda *a, **k: [KeyframeInfo(0, 0.0, "f0.jpg", "scene")])
    monkeypatch.setattr(pipeline, "merge_analysis", _merge)
    monkeypatch.setattr(config, "SHOT_METRICS_ENABLED", False)
    monkeypatch.setattr(loudness, "measure", _no_audio)
    config.ensure_dirs()
    c = db.get_connection()
    yield c
    c.close()


def _post(monkeypatch, slides):
    yt = _YtDlp(slides)
    monkeypatch.setattr(instagram.subprocess, "run", yt)
    return yt


def _analyze(conn, url):
    return pipeline._process_single(conn, url, pipeline.PipelineOptions(skip_vision=True))


def _heard(conn, video_id):
    return db.get_transcript(conn, video_id)["text_full"]


def _old_row(conn, url, words, with_file=True):
    """A row exactly as the previous version stored it, whichever slide it held."""
    path = os.path.join(config.VIDEOS_DIR, "ig_CAROUSEL01.mp4")
    if with_file:
        with open(path, "w", encoding="utf-8") as f:
            f.write(words)
    vid = db._video_id("instagram", "CAROUSEL01")
    conn.execute(
        "INSERT INTO videos (id, platform, platform_id, url, title, duration_sec, file_path) "
        "VALUES (?, 'instagram', 'CAROUSEL01', ?, 'old title', 5, ?)", (vid, url, path))
    conn.commit()
    db.save_transcript(conn, vid, language="en", text_full=words, segments_json="[]",
                       whisper_model="fake", duration_sec=5.0)
    db.save_keyframes(conn, vid, [{"frame_index": 0, "timestamp_sec": 0.0,
                                   "file_path": "old.jpg", "strategy": "scene"}])
    _merge(conn, vid)
    return vid


def _snapshot(conn, video_id):
    return [tuple(r) for r in (db.get_video(conn, video_id), db.get_transcript(conn, video_id),
                               db.get_analysis(conn, video_id))]


# --- new clips ---------------------------------------------------------------

def test_a_second_slide_gets_its_own_analysis(conn, monkeypatch):
    _post(monkeypatch, {1: "video", 2: "video", 3: "video", 4: "video"})

    second = _analyze(conn, POST + "?img_index=2")
    fourth = _analyze(conn, POST + "?img_index=4")

    assert second != fourth
    assert db.get_analysis(conn, second)["summary"] == "about words of slide 2"
    assert db.get_analysis(conn, fourth)["summary"] == "about words of slide 4"


@pytest.mark.parametrize("again", [
    POST + "?img_index=4",
    "https://www.instagram.com/someone/p/CAROUSEL01/?igsh=abc&img_index=4",
    "https://www.instagram.com/reel/CAROUSEL01?img_index=4&igsh=zzz",
], ids=["same", "user", "reel"])
def test_the_same_slide_is_recognised_in_every_link_form(conn, monkeypatch, again):
    yt = _post(monkeypatch, {1: "video", 2: "video", 3: "video", 4: "video"})
    first = _analyze(conn, POST + "?img_index=4")
    assert _analyze(conn, again) == first
    assert yt.fetched == [4], "an analyzed slide was fetched again"


def test_the_post_link_and_slide_one_are_the_same_clip(conn, monkeypatch):
    yt = _post(monkeypatch, {1: "video", 2: "video"})
    first = _analyze(conn, POST)
    assert _analyze(conn, POST + "?img_index=1") == first
    assert db.get_video(conn, first)["platform_id"] == "CAROUSEL01"
    assert yt.fetched == [1]


def test_a_link_to_a_photo_slide_is_the_first_video_not_a_new_clip(conn, monkeypatch):
    _post(monkeypatch, {1: "video", 2: "photo", 3: "video"})
    first = _analyze(conn, POST)
    assert _analyze(conn, POST + "?img_index=2") == first
    assert _heard(conn, first) == "words of slide 1"


def test_the_first_video_is_one_clip_whichever_link_found_it(conn, monkeypatch):
    """A photo cover makes slide 2 the first video, so sharing from it adds an
    index. The bare link to the same post is the same video."""
    yt = _post(monkeypatch, {1: "photo", 2: "video", 3: "video"})
    indexed = _analyze(conn, POST + "?img_index=2")
    assert _analyze(conn, POST) == indexed
    assert _analyze(conn, POST + "?img_index=2") == indexed
    assert _heard(conn, indexed) == "words of slide 2"
    assert yt.fetched == [2]


def test_a_plain_reel_is_stored_as_before(conn, monkeypatch):
    _post(monkeypatch, {1: "video"})
    vid = _analyze(conn, "https://www.instagram.com/reel/CAROUSEL01/")
    row = db.get_video(conn, vid)
    assert vid == db._video_id("instagram", "CAROUSEL01")
    assert row["platform_id"] == "CAROUSEL01"
    assert os.path.basename(row["file_path"]) == "ig_CAROUSEL01.mp4"


def test_crawl_does_not_file_one_slide_under_another(conn, monkeypatch, tmp_path):
    """`crawl` never looks a clip up first, so the ids alone have to keep them apart."""
    _post(monkeypatch, {1: "video", 2: "video"})
    c = InstagramCrawler()
    a = c.download(POST, str(tmp_path))
    b = c.download(POST + "?img_index=2", str(tmp_path))
    assert a.platform_id != b.platform_id
    assert a.file_path != b.file_path
    with open(b.file_path, encoding="utf-8") as f:
        assert f.read() == "words of slide 2"


# --- a library that already exists -------------------------------------------

@pytest.mark.parametrize("stored, asked", [
    (POST, POST),
    (POST, POST + "?img_index=1"),
    (POST, "https://www.instagram.com/reel/CAROUSEL01/?igsh=abc"),
    (POST + "?img_index=3", POST + "?img_index=3"),
    (POST + "?img_index=3", "https://www.instagram.com/p/CAROUSEL01/?igsh=abc&img_index=3"),
], ids=["post", "slide1", "reel", "slide3", "slide3b"])
def test_an_old_row_is_found_again_not_fetched_again(conn, monkeypatch, stored, asked):
    yt = _post(monkeypatch, {1: "video", 2: "video", 3: "video"})
    old = _old_row(conn, stored, "old words")
    before = _snapshot(conn, old)

    assert _analyze(conn, asked) == old
    assert yt.fetched == []
    assert _snapshot(conn, old) == before


@pytest.mark.parametrize("url", [POST, POST + "?img_index=3"], ids=["post", "slide3"])
def test_an_old_row_with_its_file_gone_keeps_its_analysis(conn, monkeypatch, url):
    _post(monkeypatch, {1: "video", 2: "video", 3: "video"})
    old = _old_row(conn, url, "old words", with_file=False)
    assert _analyze(conn, url) == old
    assert _heard(conn, old) == "old words"
    assert os.path.exists(db.get_video(conn, old)["file_path"])


def test_an_old_row_whose_link_named_a_photo_keeps_its_analysis(conn, monkeypatch):
    """The old version fell back to the first video for these; the row is that
    video, and re-running the same link must land on it even with the file gone."""
    _post(monkeypatch, {1: "video", 2: "photo", 3: "photo"})
    old = _old_row(conn, POST + "?img_index=3", "old words", with_file=False)
    assert _analyze(conn, POST + "?img_index=3") == old
    assert _heard(conn, old) == "old words"


@pytest.mark.parametrize("stored, asked, words", [
    (POST, POST + "?img_index=3", "words of slide 3"),
    (POST + "?img_index=3", POST, "words of slide 1"),
    (POST + "?img_index=3", POST + "?img_index=2", "words of slide 2"),
], ids=["post-3", "3-post", "3to2"])
def test_another_slide_never_reads_or_overwrites_an_old_row(
        conn, monkeypatch, stored, asked, words):
    yt = _post(monkeypatch, {1: "video", 2: "video", 3: "video"})
    old = _old_row(conn, stored, "old words")
    before = _snapshot(conn, old)

    new = _analyze(conn, asked)
    assert new != old
    assert _heard(conn, new) == words
    assert _snapshot(conn, old) == before
    assert _analyze(conn, stored) == old

    # and the new row is found again too
    assert _analyze(conn, asked + ("&" if "?" in asked else "?") + "igsh=abc") == new
    assert len(yt.fetched) == 1


def test_an_old_post_row_absorbs_the_index_of_its_own_first_video(conn, monkeypatch):
    """Slide 1 is a photo, so `?img_index=2` and the bare link are one video. Only
    yt-dlp can tell; once it has, the stored analysis is used, not repeated."""
    _post(monkeypatch, {1: "photo", 2: "video", 3: "video"})
    old = _old_row(conn, POST, "old words")
    assert _analyze(conn, POST + "?img_index=2") == old
    assert _heard(conn, old) == "old words"
