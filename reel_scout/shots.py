"""Shot-boundary metrics — the measured half of §4E evidence-based pacing.

The `pacing` craft score used to be pure LLM vibes ("does the rhythm hold
attention?"), which drifts with whichever VLM/LLM backend is loaded. This module
*measures* the cut rhythm instead: a dedicated ffmpeg scene-detection pass over
the WHOLE clip counts hard cuts and derives cuts-per-minute, so the scorer can
reason on evidence rather than guess.

Why a dedicated pass (not the keyframe extractor): `vision/keyframe.py:_extract_scene`
runs the same `select='gt(scene,T)'` filter but caps it at `-frames:v max_frames`
and re-encodes JPEGs — so it only sees the first N cuts up to the keyframe budget,
never the true total. Here we run `-an -f null -` (decode + count, no output files)
with no frame cap. Concept borrowed from crv Pro's `--motion` shot table; the
implementation is our own.

That borrowing was half done until now. crv's shot table carries **per-shot
duration**; this module kept only the aggregate, because `parse_cut_count`
resolved every `pts_time` in the dump and then returned `len()` of them. The
boundaries were measured on every run and thrown away, so "one shot" was never
an addressable thing — nothing downstream could hang a shot size, a camera move
or a line of VO off a specific span. `parse_cut_times` keeps what was already
being computed.

**One list feeds both outputs.** `shots_from_cuts` partitions on exactly the
boundaries `metrics_from_cuts` counts, so `len(shots) == shot_count` holds by
construction rather than by agreement. Filtering "degenerate" boundaries out of
one and not the other is how two tables in the same database start disagreeing
quietly, so nothing is filtered: a boundary at 0.0 yields a zero-length first
shot and says so, which is information about the detector, not noise to hide.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Sequence, Tuple

from . import config, ffprobe

# showinfo prints one line per SELECTED frame; with select='gt(scene,T)' only
# scene-change frames pass, so a pts_time count == number of hard cuts.
_TS_PATTERN = re.compile(r"pts_time:(\d+\.?\d*)")


@dataclass
class Shot:
    """One shot: a span between two cuts. `index` is 0-based clip order."""
    index: int
    start_sec: float
    end_sec: float
    dur_sec: float


@dataclass
class ShotMetrics:
    shot_count: int
    cuts_per_minute: float
    avg_shot_sec: float
    duration_sec: Optional[float] = None
    #: How many of the cuts behind shot_count are gradual transitions
    #: (dissolves / fades) rather than hard cuts. In-memory only: the shots
    #: table has no column for it and adding one is a schema bump.
    gradual_count: int = 0


# --- gradual transitions -----------------------------------------------------
#
# ffmpeg's scene score is roughly min(mafd, |mafd - prev_mafd|): it measures
# how much MORE this frame changed than the last one did. A hard cut is one
# frame of large change, so it scores high. A dissolve spreads the same change
# over every frame of the fade, each changing about as much as the one before,
# so the score cancels itself out: a 1.5s xfade between two unrelated sources
# peaked at 0.07 against the 0.3 threshold (the hard cut between the same two
# sources: 0.41). No threshold or frame rate on that filter fixes it.
#
# So the same decode also feeds a tiny grayscale side stream (GRADUAL_FPS,
# GRADUAL_SIZE x GRADUAL_SIZE) and the comparison is made here, across a
# window: the picture one window (SHOT_GRADUAL_WINDOWS_SEC) before a point against the one after
# it. That catches a fade, and also a pan or a zoom, which change the picture
# over a second just as much -- the difference is that a pan keeps changing.
# A transition is only counted where each side is steady on its own, i.e. the
# change across the point is several times the change within either side.

GRADUAL_SIZE = 16


def _frame_diff(a: bytes, b: bytes) -> float:
    """Mean absolute difference of two gray frames, 0..1."""
    return sum(abs(x - y) for x, y in zip(a, b)) / (255.0 * max(1, len(a)))


def _windows() -> List[float]:
    out = []
    for part in str(config.SHOT_GRADUAL_WINDOWS_SEC).split(","):
        try:
            v = float(part)
        except ValueError:
            continue
        if v > 0:
            out.append(v)
    return out or [1.0]


def _transitions_at_window(frames: Sequence[bytes], w: int) -> List[float]:
    """Centre sample index of each transition found with half-window `w`."""
    n = len(frames)
    flagged: List[int] = []
    for i in range(2 * w, n - 2 * w):
        across = _frame_diff(frames[i - w], frames[i + w])
        if across < config.SHOT_GRADUAL_MIN_DIFF:
            continue
        # Steadiness is the largest drift from the side's edge frame to any
        # frame of that side, not just edge-to-edge: a pan over a repeating
        # pattern can return to nearly the same picture after exactly one
        # window, which an edge-to-edge check reads as "steady".
        pre = max(_frame_diff(frames[i - 2 * w], frames[j])
                  for j in range(i - 2 * w + 1, i - w + 1))
        post = max(_frame_diff(frames[i + w], frames[j])
                   for j in range(i + w + 1, i + 2 * w + 1))
        if across < config.SHOT_GRADUAL_STEADY_RATIO * max(pre, post, 1e-6):
            continue
        # And no side may be moving step to step: a pan across a region
        # boundary drifts slowly enough per window to pass the ratio, but it
        # never stops moving.
        steps = max(_frame_diff(frames[j], frames[j + 1])
                    for j in list(range(i - 2 * w, i - w)) + list(range(i + w, i + 2 * w)))
        if steps > config.SHOT_GRADUAL_STEADY_STEP:
            continue
        flagged.append(i)
    # Every centre whose window straddles the transition is flagged, a plateau
    # as wide as the window minus the fade. Its midpoint is the transition;
    # its argmax is whichever end the sensor noise happens to favour.
    centres: List[float] = []
    run: List[int] = []
    for i in flagged:
        if run and i - run[-1] > 1:
            centres.append((run[0] + run[-1]) / 2.0)
            run = []
        run.append(i)
    if run:
        centres.append((run[0] + run[-1]) / 2.0)
    return centres


def gradual_cut_times(raw: bytes, fps: Optional[float] = None,
                      hard_cuts: Sequence[float] = ()) -> List[float]:
    """Transition times found in a raw gray side stream, minus the hard cuts.

    `raw` is GRADUAL_SIZE*GRADUAL_SIZE bytes per sample at `fps`. Pure, so it
    unit-tests without ffmpeg. Tried at every SHOT_GRADUAL_WINDOWS_SEC (a fade
    longer than the window spills into the "steady" sides and is rejected, so
    one window cannot serve both a 0.5s and a 2s dissolve). Ascending seconds.
    """
    fps = fps or config.SHOT_GRADUAL_FPS
    size = GRADUAL_SIZE * GRADUAL_SIZE
    frames = [raw[i:i + size] for i in range(0, len(raw) - size + 1, size)]
    found: List[Tuple[float, float]] = []  # (time, tolerance)
    for win in _windows():
        w = max(1, int(round(win * fps)))
        for c in _transitions_at_window(frames, w):
            found.append((c / fps, win + 1.0 / fps))
    found.sort()
    out: List[float] = []
    for t, tol in found:
        if any(abs(t - h) <= tol for h in hard_cuts):
            continue  # the hard-cut path already counted it
        if out and t - out[-1] <= tol:
            continue  # the same transition seen at another window
        out.append(t)
    return out


def shot_pass_timeout(duration_sec: float) -> float:
    """The scene pass decodes the whole file, so its budget scales with length.

    A flat 180s covered short clips and silently dropped the shot table of
    anything long enough to need more than 180s to decode (a 15-140 min talk):
    the pass timed out and the clip read as "no measured pacing".
    """
    return max(config.SHOT_PASS_TIMEOUT_MIN,
               float(duration_sec or 0) * config.SHOT_PASS_TIMEOUT_PER_SEC)


def _probe_duration(video_path: str) -> Optional[float]:
    """Strict duration probe — returns None (never a fabricated fallback) on
    failure, matching pipeline._probe_duration. A wrong denominator would make
    cuts_per_minute a lie, so we'd rather emit nothing.

    Thin wrapper kept so existing callers and test patches keep working; the
    implementation is shared in `reel_scout.ffprobe`."""
    return ffprobe.probe_duration(video_path)


def parse_cut_times(stderr: str) -> List[float]:
    """Every scene-change boundary in an ffmpeg showinfo dump, in seconds.

    Sorted ascending and de-duplicated. ffmpeg emits these in decode order and
    measured runs come back already sorted with no repeats, so both steps are
    belt-and-braces — but an unsorted list would silently produce shots with
    negative durations, which is worth two cheap lines to make impossible.
    """
    seen = set()
    out = []
    for raw in _TS_PATTERN.findall(stderr):
        try:
            t = float(raw)
        except ValueError:  # pragma: no cover - regex already constrains this
            continue
        if t in seen:
            continue
        seen.add(t)
        out.append(t)
    out.sort()
    return out


def parse_cut_count(stderr: str) -> int:
    """Number of scene-change (hard cut) boundaries in an ffmpeg showinfo dump.

    Kept as the counting entry point; it now counts the same de-duplicated list
    `parse_cut_times` returns, so the count and the table can never be derived
    from different sets."""
    return len(parse_cut_times(stderr))


def shots_from_cuts(cut_times: List[float], duration_sec: float) -> List[Shot]:
    """Partition a clip into shots on `cut_times`. Pure, so it unit-tests
    without ffmpeg.

    `n` boundaries produce `n + 1` shots — the same partition
    `metrics_from_cuts` counts, which is the point: these two must never
    disagree about how many shots a clip has.

    Boundaries are neither dropped nor merged. A boundary at 0.0 gives a
    zero-length opening shot; one at or past `duration_sec` gives a zero-length
    closing shot. Both are honest reports about the detector, and both keep the
    `n + 1` invariant that dropping them would break.
    """
    if duration_sec is None or duration_sec <= 0:
        return []
    shots: List[Shot] = []
    prev = 0.0
    for i, t in enumerate(list(cut_times) + [duration_sec]):
        end = min(max(float(t), prev), duration_sec)
        # 🔴 Not rounded, and that is load-bearing. Rounding to milliseconds
        # moves a boundary by up to 0.5 ms in whichever direction the third
        # decimal happens to fall, and a keyframe extracted *at* that cut
        # carries the unrounded timestamp. Half the frames then land in the
        # shot the cut closes instead of the one it opens -- measured 19/19 on
        # a 50-shot clip, split purely by rounding direction, with nothing
        # raising. Round for display, never for storage.
        shots.append(Shot(
            index=i,
            start_sec=prev,
            end_sec=end,
            dur_sec=end - prev,
        ))
        prev = end
    return shots


def metrics_from_cuts(cuts: int, duration_sec: float) -> ShotMetrics:
    """Pure derivation so it can be unit-tested without ffmpeg.

    `cuts` scene boundaries partition the clip into `cuts + 1` shots. A static
    single-shot clip (cuts=0) yields shot_count=1, cuts_per_minute=0,
    avg_shot_sec=duration.
    """
    shot_count = cuts + 1
    minutes = duration_sec / 60.0
    cuts_per_minute = round(cuts / minutes, 2) if minutes > 0 else 0.0
    avg_shot_sec = round(duration_sec / shot_count, 2) if shot_count else 0.0
    return ShotMetrics(
        shot_count=shot_count,
        cuts_per_minute=cuts_per_minute,
        avg_shot_sec=avg_shot_sec,
        duration_sec=round(duration_sec, 2),
    )


@dataclass
class FlashRun:
    """A run of consecutive micro shots: a strobe, flash montage or stop-motion
    stretch that the cut detector reports as many shots and a viewer reads as one."""
    start_sec: float
    end_sec: float
    shots: int


def flash_runs(spans: Sequence[Tuple[float, float]],
               micro_sec: Optional[float] = None,
               min_run: Optional[int] = None) -> List[FlashRun]:
    """Runs of at least `min_run` consecutive shots shorter than `micro_sec`.

    `spans` are `(start_sec, end_sec)` in clip order -- `Shot`s or rows of the
    `shots` table both reduce to that. Pure.

    The cut detector is right about these: a 9-second reel whose image changes
    every two frames really has 110 hard cuts, and a stop-motion count
    ("19 bottles, 20, 21 ...") really does change picture every three. What
    cuts/min cannot say is that a viewer takes each stretch in as one beat, so
    it is measured separately rather than "corrected" away.
    """
    micro = config.MICRO_SHOT_SEC if micro_sec is None else micro_sec
    need = config.MICRO_RUN_MIN if min_run is None else min_run
    runs: List[FlashRun] = []
    cur: List[Tuple[float, float]] = []

    def _close() -> None:
        if len(cur) >= need:
            runs.append(FlashRun(cur[0][0], cur[-1][1], len(cur)))

    for start, end in spans:
        if (end - start) < micro:
            cur.append((start, end))
        else:
            _close()
            cur = []
    _close()
    return runs


def segment_count(spans: Sequence[Tuple[float, float]]) -> int:
    """Shots, with every flash run counted once."""
    spans = list(spans)
    return len(spans) - sum(r.shots - 1 for r in flash_runs(spans))


def segment_cut_times(cut_times: Sequence[float], duration_sec: float) -> List[float]:
    """The cuts that open a segment: every cut except those inside a flash run.

    A run keeps the cut that opens it, so the run still gets a frame. Choosing
    which cuts to keep has to happen here rather than by thinning the full list
    evenly in time -- that drops whatever is densest, which is the run *and*
    the ordinary shots either side of it.
    """
    spans = [(s.start_sec, s.end_sec) for s in shots_from_cuts(list(cut_times), duration_sec)]
    inside = set()
    for r in flash_runs(spans):
        for s, _e in spans:
            if r.start_sec < s < r.end_sec:
                inside.add(s)
    return [t for t in cut_times if t not in inside]


def segment_summary(spans: Sequence[Tuple[float, float]],
                    duration_sec: float) -> dict:
    """Shot-table figures that collapse each flash run to one segment.

    - micro_shot_ratio: share of shots shorter than MICRO_SHOT_SEC
    - segment_count: shots, with every flash run counted once
    - segments_per_minute: segment_count - 1 boundaries per minute, the
      counterpart of cuts_per_minute
    - flash_runs: [[start, end, shots], ...], rounded for display
    Empty dict when there is no table to read.
    """
    spans = list(spans)
    if not spans or not duration_sec or duration_sec <= 0:
        return {}
    micro = config.MICRO_SHOT_SEC
    runs = flash_runs(spans)
    segments = segment_count(spans)
    minutes = duration_sec / 60.0
    return {
        "micro_shot_ratio": round(
            sum(1 for s, e in spans if (e - s) < micro) / len(spans), 3),
        "segment_count": segments,
        "segments_per_minute": round((segments - 1) / minutes, 2),
        "flash_runs": [[round(r.start_sec, 2), round(r.end_sec, 2), r.shots]
                       for r in runs],
    }


@dataclass
class ShotFrames:
    """One shot together with the keyframes that fall inside it."""
    shot: Shot
    frames: List[Any]
    representative: Optional[Any]


def shot_index_for(t: float, shots: Sequence[Shot]) -> Optional[int]:
    """Which shot contains timestamp `t`, or None when it falls outside them all.

    Spans are half-open `[start, end)`: a frame landing exactly on a cut belongs
    to the shot that cut **opens**, not the one it closes — that is what a cut
    means. The final shot is closed at its end so a frame at exactly the clip
    duration still lands somewhere rather than falling off the back.

    A consequence worth stating rather than discovering: a zero-length shot (the
    honest record of a boundary detected at 0.0, see `shots_from_cuts`) can never
    contain a frame. That is correct — nothing was on screen for zero seconds —
    and it is why `bind_frames_to_shots` reports an empty `frames` list for it
    instead of borrowing a neighbour's frame to look tidy.
    """
    if not shots:
        return None
    last = len(shots) - 1
    for i, sh in enumerate(shots):
        if sh.start_sec <= t < sh.end_sec:
            return i
        if i == last and t == sh.end_sec:
            return i
    return None


def bind_frames_to_shots(
    shots: Sequence[Shot],
    frames: Sequence[Any],
    timestamp_of: Optional[Callable[[Any], float]] = None,
) -> Tuple[List[ShotFrames], List[Any]]:
    """Group already-extracted keyframes under the shot each one falls in.

    **Derived, never stored.** An earlier design put a `shot_id` column on
    `keyframes`, and it would have been wrong: `save_shots` replaces a clip's
    spans wholesale, so every re-analyze mints new `shots.id` values and every
    stored `shot_id` would point at a row that no longer exists — silently, with
    nothing raising. Recomputing the grouping from the current spans costs one
    pass over a few hundred rows and cannot go stale.

    Returns `(per_shot, unassigned)`. `unassigned` is not swallowed: a frame
    outside every span means the frame table and the shot table were built from
    different measurements of the clip, and that is worth seeing.
    """
    get = timestamp_of or (lambda f: float(f["timestamp_sec"]))
    buckets: List[List[Any]] = [[] for _ in shots]
    unassigned: List[Any] = []
    for f in frames:
        try:
            t = float(get(f))
        except (TypeError, ValueError, KeyError, IndexError):
            unassigned.append(f)
            continue
        i = shot_index_for(t, shots)
        if i is None:
            unassigned.append(f)
        else:
            buckets[i].append(f)

    out: List[ShotFrames] = []
    for sh, fr in zip(shots, buckets):
        fr = sorted(fr, key=get)
        out.append(ShotFrames(shot=sh, frames=fr, representative=_representative(sh, fr, get)))
    return out, unassigned


def bind_spans_to_shots(
    shots: Sequence[Shot],
    items: Sequence[Any],
    span_of: Optional[Callable[[Any], Tuple[float, float]]] = None,
) -> Tuple[List[List[Any]], List[Any]]:
    """Group timed *spans* (a line of VO, a caption that holds) under shots.

    Unlike a keyframe, a span has width and can straddle a cut. An item lands
    under **every shot it overlaps**, not just the one it starts in.

    That choice is about what the downstream question is. A storyboard cut asks
    "what is being said over this shot"; if a twelve-second line is filed only
    under the shot it began in, the next two shots read as having no VO — which
    is wrong information, not missing information. The repetition is bounded by
    the shot boundaries themselves, so it is structure, not noise.

    Overlap is half-open on both sides: `a < shot.end and b > shot.start`. A
    zero-width item degrades to point semantics via `shot_index_for`, so a
    subtitle cue with `start == end` still lands somewhere.

    A zero-length shot never receives anything, matching
    `bind_frames_to_shots`: nothing was on screen for zero seconds, so nothing
    was said over it either. Without this the overlap test would happily file a
    straddling line under a span of no duration.
    """
    get = span_of or (lambda x: (float(x["start"]), float(x["end"])))
    buckets: List[List[Any]] = [[] for _ in shots]
    unassigned: List[Any] = []
    for it in items:
        try:
            a, b = get(it)
            a, b = float(a), float(b)
        except (TypeError, ValueError, KeyError, IndexError):
            unassigned.append(it)
            continue
        if b < a:
            a, b = b, a
        if a == b:
            i = shot_index_for(a, shots)
            if i is None:
                unassigned.append(it)
            else:
                buckets[i].append(it)
            continue
        hit = False
        for i, sh in enumerate(shots):
            if sh.end_sec <= sh.start_sec:
                continue  # zero-length shot holds nothing
            if a < sh.end_sec and b > sh.start_sec:
                buckets[i].append(it)
                hit = True
        if not hit:
            unassigned.append(it)
    return buckets, unassigned


def _representative(shot: Shot, frames: List[Any], get: Callable[[Any], float]) -> Optional[Any]:
    """The frame nearest the shot's midpoint; ties go to the earlier one.

    Not the first frame: the frame immediately after a cut is the one most
    likely to be a dissolve, a whip or motion blur — exactly the frame that
    represents the shot worst. The midpoint is the cheapest defensible choice
    that avoids both edges, and it is deterministic, which matters because this
    id ends up quoted in downstream output.
    """
    if not frames:
        return None
    mid = (shot.start_sec + shot.end_sec) / 2.0
    return min(frames, key=lambda f: (abs(get(f) - mid), get(f)))


def compute_shot_metrics(
    video_path: str,
    scene_threshold: Optional[float] = None,
    duration_sec: Optional[float] = None,
) -> Optional[ShotMetrics]:
    """Measure shot rhythm for a clip. Returns None when duration is unknown
    (can't compute cuts/minute) or ffmpeg is unavailable — callers treat a None
    as "no measured pacing signal" rather than a fabricated zero.

    Thin wrapper over `compute_shot_table` for callers that only want the
    aggregate. Anything wanting the spans should call that directly rather than
    run the ffmpeg pass a second time."""
    table = compute_shot_table(video_path, scene_threshold, duration_sec)
    return table[0] if table else None


def compute_shot_table(
    video_path: str,
    scene_threshold: Optional[float] = None,
    duration_sec: Optional[float] = None,
    on_skip: Optional[Callable[[str], None]] = None,
) -> Optional[Tuple[ShotMetrics, List[Shot]]]:
    """One ffmpeg pass, both outputs: the aggregate and the per-shot spans.

    Returns None on the same conditions the aggregate alone returned None for —
    unknown duration or a failed pass — because a shot table built on a
    fabricated duration would be worse than no table.

    `on_skip`, if given, is called once with a one-line reason right before a
    None return. The return contract is unchanged; this only lets a caller say
    *why* there is no table instead of skipping the measurement silently."""
    def _skip(reason: str) -> None:
        if on_skip is not None:
            on_skip(reason)

    duration = duration_sec if (duration_sec and duration_sec > 0) else _probe_duration(video_path)
    if not duration or duration <= 0:
        _skip("duration unknown (ffprobe returned none) -- cuts/min needs it")
        return None

    threshold = config.SHOT_SCENE_THRESHOLD if scene_threshold is None else scene_threshold
    gradual = config.SHOT_GRADUAL_ENABLED
    if gradual:
        # One decode, two branches: the hard-cut showinfo path exactly as
        # before, and the tiny gray side stream on stdout for dissolves. The
        # cuts branch ends in `nullsink` rather than a second `-f null`
        # output: with two outputs ffmpeg exits non-zero when one of them
        # receives no frames, which is every clip without a hard cut.
        cmd = [
            config.FFMPEG_BIN,
            "-i", video_path,
            "-filter_complex",
            "[0:v]split=2[a][b];"
            "[a]select='gt(scene,%g)',showinfo,nullsink;"
            "[b]fps=%g,scale=%d:%d:flags=area,format=gray[side]"
            % (threshold, config.SHOT_GRADUAL_FPS, GRADUAL_SIZE, GRADUAL_SIZE),
            "-map", "[side]", "-an", "-f", "rawvideo", "pipe:1",
        ]
    else:
        cmd = [
            config.FFMPEG_BIN,
            "-i", video_path,
            "-vf", "select='gt(scene,%g)',showinfo" % threshold,
            "-an",
            "-f", "null",
            "-",
        ]
    try:
        result = subprocess.run(cmd, capture_output=True,
                                timeout=shot_pass_timeout(duration))
    except (OSError, subprocess.SubprocessError) as e:
        _skip("ffmpeg scene pass could not run: %s" % e)
        return None
    stderr = result.stderr
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    stderr = stderr or ""
    # A nonzero exit (corrupt/unreadable video) means the scene pass never ran —
    # returning it as a 0-cut clip would fabricate shot_count=1. Emit None instead.
    if result.returncode != 0:
        tail = [ln.strip() for ln in stderr.splitlines() if ln.strip()]
        _skip("ffmpeg scene pass exited %s%s" % (
            result.returncode, (": %s" % tail[-1]) if tail else ""))
        return None

    cut_times = parse_cut_times(stderr)
    soft: List[float] = []
    if gradual and isinstance(result.stdout, bytes):
        soft = gradual_cut_times(result.stdout, config.SHOT_GRADUAL_FPS, cut_times)
    all_cuts = sorted(cut_times + soft)
    metrics = metrics_from_cuts(len(all_cuts), duration)
    metrics.gradual_count = len(soft)
    return metrics, shots_from_cuts(all_cuts, duration)
