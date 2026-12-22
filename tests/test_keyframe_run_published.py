"""A keyframe run counts only once it is published.

`begin_keyframe_run` writes the run's row before a single frame exists, because
the frames' directory is named after its id. That row used to count as current
at once: a run that died in the extractor became the clip's newest run with no
frames in it, and one that died between saving its frames and retiring the old
run left both sets on the clip together.
"""
from __future__ import annotations

import json
import os
import sqlite3
from types import SimpleNamespace

import pytest

from reel_scout import batch, config, db, validity
from reel_scout.analyze import pipeline
from reel_scout.audio import loudness

URL = "https://www.youtube.com/watch?v=aaaaaaaaaaa"


def _video(conn, name="v1"):
    return db.upsert_video(conn, "youtube", name, "https://e.com/" + name, title="t")


def _frames(prefix):
    return [{"frame_index": i, "timestamp_sec": float(i),
             "file_path": "%s_%d.jpg" % (prefix, i), "strategy": "scene"} for i in range(2)]


def _run(conn, vid, prefix, publish=True):
    run_id = db.begin_keyframe_run(conn, vid, "scene", 0)
    db.save_keyframes(conn, vid, _frames(prefix), run_id=run_id)
    if publish:
        db.commit_keyframe_run(conn, run_id, vid)
    return run_id


def _seen(conn, vid):
    """Which runs' frames a reader gets, by file name prefix."""
    return {os.path.basename(r["file_path"]).split("_")[0] for r in db.get_keyframes(conn, vid)}


def _old_commit(conn, vid, run_id):
    """What publishing a run was up to v24: retire every other live one."""
    conn.execute("UPDATE keyframe_runs SET superseded_at = datetime('now') "
                 "WHERE video_id = ? AND id != ? AND superseded_at IS NULL", (vid, run_id))
    conn.commit()


@pytest.fixture
def conn(temp_db):
    c = db.get_connection()
    yield c
    c.close()


# --- what counts as current -----------------------------------------------------

def test_saved_frames_wait_for_their_run_to_be_published(conn):
    vid = _video(conn)
    first = _run(conn, vid, "old")
    second = _run(conn, vid, "new", publish=False)
    assert _seen(conn, vid) == {"old"}
    assert len(db.get_keyframes_with_descriptions(conn, vid)) == 2
    assert db.current_keyframe_run(conn, vid)["id"] == first

    db.commit_keyframe_run(conn, second, vid)
    assert _seen(conn, vid) == {"new"}
    assert db.current_keyframe_run(conn, vid)["id"] == second


@pytest.mark.parametrize("last", ["second", "third"])
def test_the_last_of_two_overlapping_runs_is_current(conn, last):
    """Each used to retire the other, and the clip ended up with no frames."""
    vid = _video(conn)
    _run(conn, vid, "first")
    runs = {n: _run(conn, vid, n, publish=False) for n in ("second", "third")}
    for name in sorted(runs, key=lambda n: n == last):
        db.commit_keyframe_run(conn, runs[name], vid)
    assert _seen(conn, vid) == {last}
    assert db.current_keyframe_run(conn, vid)["id"] == runs[last]


def test_unpublished_frames_do_not_ask_for_descriptions(conn):
    vid = _video(conn)
    _run(conn, vid, "old")
    for row in db.get_keyframes(conn, vid):
        db.save_vision_description(conn, row["id"], "a man", "[]", "", "b", "m")
    _run(conn, vid, "new", publish=False)
    assert batch.needs_completion(conn, vid) is False


def test_unpublished_frames_do_not_make_a_clip_valid(conn):
    vid = _video(conn)
    db.save_transcript(conn, vid, language="en", text_full="hello", segments_json="[]",
                       whisper_model="fake", duration_sec=5.0)
    _run(conn, vid, "new", publish=False)
    assert validity.invalid_reason(conn, vid)
    assert [h["id"] for h in validity.scan(conn)] == [vid]


# --- analyze, interrupted -------------------------------------------------------

class _Killed(BaseException):
    """The process going away, which no `except Exception` gets to see."""


def _die(*_args):
    raise _Killed


def _no_audio(_path):
    raise loudness.NoAudio("not a real video")


@pytest.fixture
def clip(conn, monkeypatch, tmp_path):
    """An analysed clip with one published run ("old"), ready to re-extract."""
    monkeypatch.setattr(config, "SHOT_METRICS_ENABLED", False)
    monkeypatch.setattr(config, "OCR_ENABLED", False)
    monkeypatch.setattr(loudness, "measure", _no_audio)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00")
    vid = db.upsert_video(conn, "youtube", "aaaaaaaaaaa", URL, title="t", duration_sec=5.0,
                          file_path=str(media))
    db.save_transcript(conn, vid, language="en", text_full="hello", segments_json="[]",
                       whisper_model="fake", duration_sec=5.0)
    db.save_analysis(conn, vid, summary="s", topics_json="[]", hooks_json="{}", style_json="{}",
                     engagement_signals_json="{}", full_json=json.dumps({"summary": "s"}))
    _run(conn, vid, "old")
    return SimpleNamespace(conn=conn, id=vid)


def _analyze(clip, monkeypatch, extract):
    """Ask for the `interval` strategy, with `extract` standing in for ffmpeg.
    Returns how many times the extractor was called."""
    calls = []

    def fake(*args, **kwargs):
        calls.append(args)
        return [SimpleNamespace(**f) for f in extract()]

    monkeypatch.setattr(pipeline, "extract_keyframes", fake)
    pipeline._process_single(clip.conn, URL, pipeline.PipelineOptions(
        skip_vision=True, keyframe_strategy="interval"))
    return len(calls)


def test_an_extraction_that_dies_is_tried_again_next_time(clip, monkeypatch):
    with pytest.raises(_Killed):
        _analyze(clip, monkeypatch, _die)
    assert _seen(clip.conn, clip.id) == {"old"}

    assert _analyze(clip, monkeypatch, lambda: _frames("new")) == 1
    assert _seen(clip.conn, clip.id) == {"new"}
    assert _analyze(clip, monkeypatch, lambda: _frames("again")) == 0, "nothing left to do"


def test_a_crash_before_publishing_does_not_mix_two_runs(clip, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(db, "commit_keyframe_run", _die)
        with pytest.raises(_Killed):
            _analyze(clip, m, lambda: _frames("half"))
    assert _seen(clip.conn, clip.id) == {"old"}

    assert _analyze(clip, monkeypatch, lambda: _frames("new")) == 1
    assert _seen(clip.conn, clip.id) == {"new"}


def test_an_extraction_with_no_frames_keeps_the_old_ones(clip, monkeypatch):
    _analyze(clip, monkeypatch, lambda: [])
    assert _seen(clip.conn, clip.id) == {"old"}
    assert db.current_keyframe_run(clip.conn, clip.id)["strategy"] == "scene"


# --- libraries from before runs had a published state ----------------------------

@pytest.fixture
def v24(temp_db, monkeypatch):
    """A library as v24 wrote it, one clip per state its runs could be in."""
    path = os.path.join(os.path.dirname(temp_db), "v24.db")
    monkeypatch.setattr(config, "DB_PATH", path)
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE keyframe_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT REFERENCES videos(id),
            strategy TEXT, requested_max INTEGER, selector_version INTEGER DEFAULT 0,
            superseded_at TEXT, created_at TEXT DEFAULT (datetime('now')));
    """ + db._SCHEMA_SQL)
    c.execute("INSERT INTO schema_version (version) VALUES (24)")
    ids, runs = {}, {}

    def run(name, prefix=None, superseded_at=None, strategy="scene"):
        ids.setdefault(name, _video(c, name))
        runs[name] = c.execute(
            "INSERT INTO keyframe_runs (video_id, strategy, requested_max, selector_version, "
            "superseded_at) VALUES (?,?,0,1,?)", (ids[name], strategy, superseded_at)).lastrowid
        if prefix:
            db.save_keyframes(c, ids[name], _frames(prefix), run_id=runs[name])

    run("once", "a")
    run("twice", "a", superseded_at="2026-01-01 00:00:00")
    run("twice", "b")
    ids["norun"] = _video(c, "norun")
    db.save_keyframes(c, ids["norun"], _frames("a"))
    run("died", "a")
    run("died", strategy="interval")
    run("mixed", "a")
    run("mixed", "b")
    run("bare")
    c.commit()
    yield SimpleNamespace(conn=c, ids=ids, runs=runs)
    c.close()


def test_an_older_library_reads_the_same_after_the_upgrade(v24):
    db.init_db(v24.conn)
    assert {n: _seen(v24.conn, v24.ids[n]) for n in ("once", "twice", "norun")} == {
        "once": {"a"}, "twice": {"b"}, "norun": {"a"}}
    assert v24.conn.execute("SELECT COUNT(*) FROM keyframes").fetchone()[0] == 14


def test_the_upgrade_repairs_what_a_crash_had_left(v24):
    db.init_db(v24.conn)
    current = {n: db.current_keyframe_run(v24.conn, vid) for n, vid in v24.ids.items()}
    assert _seen(v24.conn, v24.ids["mixed"]) == {"a"}, "b was never published"
    assert _seen(v24.conn, v24.ids["died"]) == {"a"}
    assert current["died"]["strategy"] == "scene", "the empty run still answers for the clip"
    assert current["bare"] is None


def test_an_older_version_can_finish_its_run_after_the_upgrade(v24):
    """It was extracting while the library was upgraded under it."""
    db.init_db(v24.conn)
    vid, run_id = v24.ids["died"], v24.runs["died"]
    db.save_keyframes(v24.conn, vid, _frames("late"), run_id=run_id)
    _old_commit(v24.conn, vid, run_id)
    assert _seen(v24.conn, vid) == {"late"}


def test_an_older_version_cannot_retire_a_run_in_progress(conn):
    vid = _video(conn)
    first = _run(conn, vid, "old")
    second = _run(conn, vid, "new", publish=False)
    _old_commit(conn, vid, first)
    db.commit_keyframe_run(conn, second, vid)
    assert _seen(conn, vid) == {"new"}


def test_batch_status_reads_a_library_nobody_has_upgraded_yet(v24, fake_home):
    """It opens the database without migrating it, and can be the first thing
    a new version does with an old library."""
    from reel_scout.mcp import tools
    from reel_scout.mcp.batch_worker import BATCH_SOURCE

    batch_id = db.create_batch(v24.conn, [URL], source=BATCH_SOURCE)
    v24.conn.execute("UPDATE batch_items SET video_id = ?, status = 'done' WHERE batch_id = ?",
                     (v24.ids["once"], batch_id))
    v24.conn.commit()

    result = tools.call_tool("batch_status", {"batch_id": batch_id})
    payload = json.loads(result["content"][0]["text"])
    assert payload["counts"]["needs_visual_layer"] == 1
