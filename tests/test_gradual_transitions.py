"""Dissolves and fades are cuts too.

ffmpeg's scene score measures how much more a frame changed than the one
before, so a dissolve -- the same change spread evenly over every frame of the
fade -- cancels itself out: a 1.5s xfade between two unrelated sources peaked
at 0.07 against the 0.3 threshold and the clip measured 0 cuts. The shot pass
now also reads a 16x16 gray side stream from the same decode and counts a
transition where the picture changes across a window while both sides hold
still. A pan or zoom changes the picture just as much but never holds still,
and is not counted.

The clips are generated with ffmpeg's lavfi sources, so nothing is checked in.
"""
from __future__ import annotations

import shutil
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from reel_scout import config, shots

needs_ffmpeg = pytest.mark.skipif(
    shutil.which(config.FFMPEG_BIN) is None, reason="ffmpeg not installed")


def _make(path, filter_complex, *inputs):
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for src in inputs:
        cmd += ["-f", "lavfi", "-i", src]
    cmd += ["-filter_complex", filter_complex, str(path)]
    subprocess.run(cmd, check=True)
    return str(path)


A = "testsrc2=size=320x240:rate=30:duration=6"
B = "smptebars=size=320x240:rate=30:duration=6"


def _xfade(tmp_path, name, transition, duration):
    return _make(tmp_path / name,
                 "[0][1]xfade=transition=%s:duration=%g:offset=4,format=yuv420p"
                 % (transition, duration), A, B)


def _table(path):
    table = shots.compute_shot_table(path, on_skip=pytest.fail)
    assert table is not None
    return table


@needs_ffmpeg
@pytest.mark.parametrize("transition,duration", [
    ("fade", 1.5), ("fade", 0.5), ("fadeblack", 2.0)])
def test_a_dissolve_is_one_cut(tmp_path, transition, duration):
    path = _xfade(tmp_path, "x.mp4", transition, duration)
    metrics, spans = _table(path)
    assert metrics.shot_count == 2, [s.start_sec for s in spans]
    assert metrics.gradual_count == 1
    # The fade runs 4.0 .. 4.0+duration; the cut lands inside it.
    assert 3.9 <= spans[1].start_sec <= 4.0 + duration + 0.1


@needs_ffmpeg
def test_a_dissolve_was_invisible_to_the_scene_filter_alone(tmp_path, monkeypatch):
    path = _xfade(tmp_path, "x.mp4", "fade", 1.5)
    monkeypatch.setattr(config, "SHOT_GRADUAL_ENABLED", False)
    metrics, _ = _table(path)
    assert metrics.shot_count == 1


@needs_ffmpeg
def test_a_hard_cut_is_still_one_hard_cut(tmp_path):
    path = _make(tmp_path / "hard.mp4", "[0][1]concat=n=2:v=1,format=yuv420p",
                 "testsrc2=size=320x240:rate=30:duration=5",
                 "smptebars=size=320x240:rate=30:duration=5")
    metrics, spans = _table(path)
    assert metrics.shot_count == 2 and metrics.gradual_count == 0
    assert abs(spans[1].start_sec - 5.0) < 0.1


@needs_ffmpeg
def test_a_pan_is_not_a_cut(tmp_path):
    path = _make(tmp_path / "pan.mp4", "[0]crop=320:240:x='t*150',format=yuv420p",
                 "testsrc2=size=2400x240:rate=30:duration=12")
    metrics, _ = _table(path)
    assert metrics.shot_count == 1


@needs_ffmpeg
def test_a_zoom_is_not_a_cut(tmp_path):
    path = _make(tmp_path / "zoom.mp4",
                 "[0]scale=1280:960,zoompan=z='min(1+on*0.006,2.4)':d=1:"
                 "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=320x240:fps=30,"
                 "trim=duration=8,format=yuv420p",
                 "testsrc2=size=640x480:rate=30:duration=8")
    metrics, _ = _table(path)
    assert metrics.shot_count == 1


@needs_ffmpeg
def test_a_static_clip_with_no_cut_still_gets_a_table(tmp_path):
    # With two ffmpeg outputs, one receiving no frames (no hard cut) made the
    # whole pass exit non-zero; the cuts branch now ends in a nullsink.
    path = _make(tmp_path / "still.mp4", "[0]format=yuv420p",
                 "smptebars=size=320x240:rate=30:duration=4")
    metrics, _ = _table(path)
    assert metrics.shot_count == 1


# --- pure ----------------------------------------------------------------------

def _raw(levels):
    size = shots.GRADUAL_SIZE * shots.GRADUAL_SIZE
    return b"".join(bytes([lvl]) * size for lvl in levels)


def test_gradual_cut_times_finds_a_ramp_between_two_holds():
    levels = [20] * 16 + [20 + 30 * k for k in range(1, 6)] + [200] * 16
    got = shots.gradual_cut_times(_raw(levels), fps=4.0)
    assert len(got) == 1 and 4.0 <= got[0] <= 5.5


def test_gradual_cut_times_ignores_a_steady_drift():
    levels = [min(255, 5 * k) for k in range(48)]  # moves every step: a pan
    assert shots.gradual_cut_times(_raw(levels), fps=4.0) == []


def test_gradual_cut_times_defers_to_a_hard_cut_nearby():
    levels = [20] * 16 + [200] * 16
    assert len(shots.gradual_cut_times(_raw(levels), fps=4.0)) == 1
    assert shots.gradual_cut_times(_raw(levels), fps=4.0, hard_cuts=[4.0]) == []


# --- timeout --------------------------------------------------------------------

def test_shot_pass_timeout_scales_with_duration():
    assert shots.shot_pass_timeout(30.0) == config.SHOT_PASS_TIMEOUT_MIN
    assert shots.shot_pass_timeout(8400.0) == 8400.0 * config.SHOT_PASS_TIMEOUT_PER_SEC
    assert shots.shot_pass_timeout(8400.0) > 180


def test_compute_shot_table_passes_the_scaled_timeout():
    fake = MagicMock()
    fake.returncode = 0
    fake.stderr = b""
    fake.stdout = b""
    with patch("reel_scout.shots.subprocess.run", return_value=fake) as run:
        shots.compute_shot_table("/fake.mp4", duration_sec=8400.0)
    assert run.call_args.kwargs["timeout"] == shots.shot_pass_timeout(8400.0)
