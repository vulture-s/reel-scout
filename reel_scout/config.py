from __future__ import annotations

import os
import re
from pathlib import Path


def _parse_env_line(line: str):
    """(key, value) for one .env line, or None to skip it.

    Two shell habits used to go wrong silently:
    - `export VLM_BACKEND=ollama` set a variable literally named
      "export VLM_BACKEND", so VLM_BACKEND stayed at the dead omlx default.
    - `WHISPER_TASK=transcribe  # or "translate"` (how .env.example's own
      commented lines read once uncommented) kept the comment as part of the
      value. An unquoted value now ends at whitespace + `#`; a `#` with no
      space before it (a URL fragment, a password) is kept, and a quoted
      value is taken verbatim between its quotes.
    """
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        return None
    key, _, value = line.partition("=")
    key = key.strip()
    if key.startswith("export ") or key.startswith("export\t"):
        key = key[len("export"):].strip()
    if not key:
        return None
    value = value.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        value = value[1:end] if end != -1 else value[1:]
    else:
        m = re.search(r"\s#", value)
        if m:
            value = value[:m.start()].rstrip()
    return key, value


def _parse_env_file(p: Path) -> None:
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            parsed = _parse_env_line(line)
            if parsed is not None:
                os.environ.setdefault(parsed[0], parsed[1])


def _env_candidates(env_path: str = ".env"):
    """.env search paths: the CWD (back-compat) then the project root.

    The project-root path is resolved from __file__ (the dir above this
    package), so it is independent of the current working directory.
    """
    return [Path(env_path), Path(__file__).resolve().parent.parent / ".env"]


def _load_env(env_path: str = ".env") -> None:
    """Load .env into os.environ (no external dependency).

    Searches the CWD (back-compat) then the project root. Without the
    project-root fallback, launching the MCP server or the CLI from any other
    CWD silently missed the project's .env, so every backend fell back to the
    built-in defaults (dead omlx:8000) and all VLM/LLM calls failed with
    Connection refused — the "reel-scout MCP cwd footgun". os.environ.setdefault
    keeps real env vars (e.g. REEL_SCOUT_DATA from .mcp.json) authoritative, and
    the first file found wins per key.
    """
    seen = set()
    for p in _env_candidates(env_path):
        try:
            rp = p.resolve()
        except OSError:
            continue
        if rp in seen or not p.exists():
            continue
        seen.add(rp)
        _parse_env_file(p)


# Load .env on import
_load_env()

# --- Paths ---
DATA_DIR = os.getenv("REEL_SCOUT_DATA", "./data")
DB_PATH = os.path.join(DATA_DIR, "reel_scout.db")
VIDEOS_DIR = os.path.join(DATA_DIR, "videos")
KEYFRAMES_DIR = os.path.join(DATA_DIR, "keyframes")
ANALYSIS_DIR = os.path.join(DATA_DIR, "analysis")

# --- VLM ---
VLM_BACKEND = os.getenv("VLM_BACKEND", "omlx")
# Default vision model. qwen2.5vl:7b runs ~8s/frame on an M2 Max vs qwen3-vl:8b's
# ~60s/frame (Qwen3-VL offloads vision to CPU under Ollama) for comparable tag
# quality — see arkiv #83. Override with VLM_MODEL.
VLM_MODEL = os.getenv("VLM_MODEL", "qwen2.5vl:7b")
# Fallback vision model: failed frames are retried with this. Skipped gracefully
# (model_available check, logged once) when not installed — the frame is left
# empty for a later vision retry instead of erroring per frame. Aligned w/ arkiv #83.
VLM_FALLBACK_MODEL = os.getenv("VLM_FALLBACK_MODEL", "qwen3-vl:8b")
# How many tokens one frame description may spend.
#
# 384 was enough for a model that answers directly and far too little for one
# that thinks first. Measured on qwen3-vl:8b: at 384 the reply comes back
# `done_reason: "length"`, `eval_count: 384` and **zero characters** -- the whole
# budget went on reasoning and the answer had not started. The same frame at
# 1200 finishes on its own at 934 tokens with a full description.
#
# An empty description is not obviously an empty description downstream: the
# call returns 200, the pipeline files the frame under "failed", and the only
# visible trace is a count. 23 of 40 frames on one clip came back this way with
# nothing in the log explaining it.
VLM_NUM_PREDICT = int(os.getenv("VLM_NUM_PREDICT", "1200"))
# What to do when even that was not enough.
#
# Raising the default further is racing a distribution with no upper bound:
# measured on qwen3-vl:8b, reasoning plus answer is usually ~440 tokens, but the
# tail runs past 1200, and 149 frames in one library pass came back empty at
# that ceiling. Paying the higher ceiling on every frame to cover a tail that
# hits one frame in seven is the wrong trade -- the VLM is the most expensive
# step in this pipeline.
#
# So: normal budget for everyone, one retry at a larger one for the frames that
# actually need it. `think: false` was measured and does NOT work here (ollama
# 0.30.7 + qwen3-vl:8b keeps reasoning and leaks a raw <think> tag), so buying
# room is the only lever available.
VLM_RETRY_MULTIPLIER = float(os.getenv("VLM_RETRY_MULTIPLIER", "3"))
VLM_NUM_PREDICT_MAX = int(os.getenv("VLM_NUM_PREDICT_MAX", "4000"))
OMLX_BASE_URL = os.getenv("OMLX_BASE_URL", "http://localhost:8000/v1")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

# --- LLM (for merger/scorer) ---
LLM_BACKEND = os.getenv("LLM_BACKEND", "omlx")
LLM_MODEL = os.getenv("LLM_MODEL", "")
# How long one LLM call may take, and how many times to retry a timeout.
#
# The 600s default was hardcoded and unreachable from the outside, which made a
# real failure mode invisible: on 2026-08-11 a 96-clip re-merge lost 3 clips to
# Ollama contention — the same clips re-ran fine 84/125/101s later with the
# machine idle. Contention is an external condition; a fixed constant is an
# internal choice, and the two should not be welded together.
#
# Retries are for timeouts only. A malformed request or a model that does not
# exist fails the same way on attempt three, so retrying those just delays the
# error by LLM_TIMEOUT × LLM_MAX_RETRIES.
#
# Know the worst case before starting a large unattended batch: at these
# defaults one call that keeps timing out costs 600 + 5 + 600 + 10 + 600 =
# 1815s, three times the 600s it cost before. That is the price of surviving
# transient contention, and it is only paid when the calls actually time out —
# but if the model is simply too large for the machine, every call pays it and a
# 100-clip run takes 3x as long to tell you. `LLM_MAX_RETRIES=0` restores the
# old fail-fast behaviour without touching the source.
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "600"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))
# Seconds before the first retry; each further retry doubles it. Backoff matters
# because the thing being waited out is another process holding the model.
LLM_RETRY_BACKOFF = float(os.getenv("LLM_RETRY_BACKOFF", "5"))
# --- batch step timeouts ---
#
# Always on, because the failure they prevent is a batch that never ends rather
# than one that ends badly. `batch.py` had no timeout on its child steps at all,
# so a wedged ffmpeg or a stuck model blocked every remaining clip for as long
# as the machine stayed up.
#
# `analyze` sits just under the 1815s worst case documented above for a single
# merge that burns its whole retry budget: a call spending half an hour on
# retries IS the pathology, and letting the batch move on is the right trade.
BATCH_ANALYZE_TIMEOUT = float(os.getenv("BATCH_ANALYZE_TIMEOUT", "1800"))
BATCH_EXPORT_TIMEOUT = float(os.getenv("BATCH_EXPORT_TIMEOUT", "300"))
# How often the MCP batch worker says "still alive", independent of progress.
# Progress events alone go quiet for the whole of one analyze child (up to
# BATCH_ANALYZE_TIMEOUT) or one scoring retry, which is longer than the stale
# threshold batch_status uses -- so a working batch read as dead.
BATCH_HEARTBEAT_SEC = float(os.getenv("BATCH_HEARTBEAT_SEC", "60"))


def batch_score_timeout() -> float:
    """Derived, never a flat number.

    `score` is one LLM call, so its subprocess timeout has to stay strictly
    larger than the backend's own -- otherwise the kill pre-empts the in-process
    error path and the existing retry loses the diagnosis it was there to give.
    Someone who sets LLM_TIMEOUT=1800 and gets their scoring child killed at a
    hardcoded 1200 has a bad afternoon and no idea why.
    """
    return float(os.getenv("BATCH_SCORE_TIMEOUT", "0")) or (LLM_TIMEOUT * 2 + 60)


# Simplified -> Traditional at the source (needs the `zh` extra): the analysis
# inspire feeds the LLM, and Simplified transcripts / subtitles on save (the
# received text is kept in transcripts.*_original). s2twp = Taiwan phrasing
# (视频 -> 影片), s2tw = per character, off = store / send as received.
ZH_CONVERT = os.getenv("REEL_SCOUT_ZH_CONVERT", "s2twp")
# Optional YAML/JSON `source: replacement` table applied after OpenCC.
ZH_HOTWORDS = os.getenv("REEL_SCOUT_ZH_HOTWORDS", "")
# inspire re-asks the LLM at most this many times when its answer drops or
# renames a real name from the analysis (0 = check once, never re-ask).
INSPIRE_NAME_RETRIES = int(os.getenv("INSPIRE_NAME_RETRIES", "2"))

OPENCLAW_BASE_URL = os.getenv("OPENCLAW_BASE_URL", "http://localhost:18789/v1")
OPENCLAW_MODEL = os.getenv("OPENCLAW_MODEL", "")

# --- Whisper ---
# auto (default) / faster-whisper / whisper-cpp / mlx. `mlx` = mlx-whisper on
# Metal (Apple Silicon only, `mlx` extra; issue #113) -- faster-whisper is
# CPU-only on macOS. An explicit `mlx` that cannot run falls back to
# faster-whisper with a one-line notice.
#
# `auto` picks mlx when it can run here (Apple Silicon + the `mlx` extra) and
# faster-whisper otherwise. A/B on 5 clips with human Chinese subtitles
# (2026-10-20, M2 Max): mean CER 9.5% for mlx large-v3 vs 9.4% for
# faster-whisper large-v3 -- within the per-clip spread -- at RTF 0.11-0.37 vs
# 1.17-1.79. large-v3-turbo averaged 10.2% but swung the most per clip (A:
# 10.5% vs 3.5%), so the model default stays large-v3.
# With mlx, WHISPER_MODEL is large-v3 / large-v3-turbo or an HF repo id.
WHISPER_BACKENDS = ("auto", "faster-whisper", "whisper-cpp", "mlx")
WHISPER_BACKEND = os.getenv("WHISPER_BACKEND", "auto")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3")
# Language handling. Defaults reproduce prior behavior (detect-once, transcribe).
#   WHISPER_LANGUAGE=""      -> auto-detect (whisper locks one language from the opening window)
#   WHISPER_LANGUAGE="en"    -> force a single language
#   WHISPER_TASK="translate" -> force output to English regardless of source
#   WHISPER_MULTILINGUAL=1   -> per-chunk language detection (faster-whisper >=1.1);
#                               required for code-switching / 中英對照 interviews
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "")
WHISPER_TASK = os.getenv("WHISPER_TASK", "transcribe")
WHISPER_MULTILINGUAL = os.getenv("WHISPER_MULTILINGUAL", "false").lower() in ("true", "1", "yes")
WHISPER_CHUNK_LENGTH = int(os.getenv("WHISPER_CHUNK_LENGTH", "0"))  # 0 = library default
# Anti-hallucination guard (whisper-guard package). Filters silence / low-logprob /
# high-compression / repetition / char-loop segments out of the Whisper transcript
# before it's saved — the same 4-layer guard arkiv/media-manager already run.
# Default on; set WHISPER_GUARD_ENABLED=0 to keep raw Whisper output. Only the
# faster-whisper backend carries the per-segment probabilities the guard needs.
WHISPER_GUARD_ENABLED = os.getenv("WHISPER_GUARD_ENABLED", "true").lower() in ("true", "1", "yes")
# Chinese script. Whisper's Chinese training data is overwhelmingly Simplified, so
# large-v3 normalizes its output to Simplified no matter which variant the speaker
# uses -- a Taiwanese creator's clip comes back with a Traditional title (that comes
# from yt-dlp metadata) and a Simplified transcript. Measured on this corpus: 9 of
# the stored transcripts, including 唐綺陽 / 貝克書 / 財鯨動向, all Traditional
# speakers.
#
# Seeding the decoder with a Traditional prompt fixes it at the source. A/B on one
# 70s clip: 22 distinct Simplified characters without the prompt, 0 with it -- and
# the prompted pass also produced punctuation, which the unprompted one omitted
# entirely.
#
# `traditional` (default) seeds that prompt whenever the audio is Chinese. `off`
# restores the previous raw behavior -- use it if the corpus is mainland content and
# Simplified is the faithful rendering. The trade-off is real and this is the knob:
# forcing Traditional on a Simplified-speaking creator is a presentation choice, not
# a correction.
#
# ⚠️ This is a BIAS, not a guarantee: the prompt steers the decoder, it does not
# constrain it. `db.scan_script_mix` stays the backstop that reports what got
# through. It is also scoped to SPEECH only -- on-screen text read by OCR is
# evidence of what the video actually showed, and converting that would be
# falsifying it.
WHISPER_ZH_SCRIPT = os.getenv("WHISPER_ZH_SCRIPT", "traditional")
WHISPER_ZH_PROMPT = os.getenv("WHISPER_ZH_PROMPT", "以下是一段繁體中文的逐字稿。")

# --- Crawl ---
IG_COOKIES_FILE = os.getenv("IG_COOKIES_FILE", "")


def ig_cookies_file() -> str:
    """The cookies path in effect *now*.

    `crawl --cookies` / `browse --cookies` / MCP `crawl.cookies` set
    os.environ after this module was imported, so reading the module-level
    IG_COOKIES_FILE alone made all three flags silent no-ops. The live env
    wins; the import-time value is the fallback (and what tests patch).
    """
    path = os.environ.get("IG_COOKIES_FILE", IG_COOKIES_FILE) or ""
    return os.path.expanduser(path) if path else ""


# YouTube sometimes answers with "Sign in to confirm you're not a bot" for
# every format; a logged-in cookie jar passes it. It is intermittent per IP:
# on 2026-12-20 (M2 Max) five Shorts failed that way and all five succeeded
# when re-run with a jar, yet a few hours later the same machine fetched
# metadata logged-out. So this is opt-in, not a requirement.
# Separate from IG_COOKIES_FILE so a YouTube jar is never sent to Instagram
# (or the reverse); the two may still point at the same file.
YT_COOKIES_FILE = os.getenv("YT_COOKIES_FILE", "")


def yt_cookies_file() -> str:
    """The YouTube cookies path in effect *now* (live env wins, as above)."""
    path = os.environ.get("YT_COOKIES_FILE", YT_COOKIES_FILE) or ""
    return os.path.expanduser(path) if path else ""


def check_cookies_path(path: str) -> str:
    """Validate an explicitly passed cookies path; return it expanded.

    An explicit flag that points nowhere is a typo, not a preference -- fail
    instead of crawling logged-out and blaming the cookies afterwards.
    """
    p = os.path.expanduser(path)
    if not os.path.isfile(p):
        raise ValueError("cookies file not found: %s" % p)
    return p
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "10"))

# --- Vision ---
KEYFRAME_STRATEGY = os.getenv("KEYFRAME_STRATEGY", "scene")
# Hard cap on keyframes per video. Each keyframe = one local VLM call (NOT a token),
# so this is a compute-cost ceiling, not a token budget. auto_frame_budget() never
# exceeds this. Default 8 (cost-conservative); raise it to let duration-aware
# budgeting (招②) actually spread more frames across longer videos.
KEYFRAME_MAX = int(os.getenv("KEYFRAME_MAX", "8"))
# Above KEYFRAME_LONG_SEC the cap stops being flat and earns frames by the minute,
# because one number cannot serve both a 9-second reel and an 82-minute interview:
# the reel gets sampled about once a second, the interview once every seven minutes,
# and the interview's `timeline` degenerates into one segment covering most of the
# clip. Short-form is untouched — the curve only starts above the threshold, and
# KEYFRAME_MAX_LONG is the ceiling that keeps the VLM bill bounded (82 min asks for
# 164 frames at 2/min and is told 40). See keyframe.frame_cap().
KEYFRAME_LONG_SEC = float(os.getenv("KEYFRAME_LONG_SEC", "180"))
KEYFRAME_PER_MIN = float(os.getenv("KEYFRAME_PER_MIN", "2"))
KEYFRAME_MAX_LONG = int(os.getenv("KEYFRAME_MAX_LONG", "40"))
# The flat short-form cap had the mirror-image defect of the one above: a 37-second
# montage with 23 shots got 12 frames, so the VLM saw every other shot and four of
# the six locations in it never reached the model. Short clips whose scene pass finds
# more cuts than KEYFRAME_MAX now earn one frame per shot, up to this ceiling. Only
# fast-cut clips spend more; a clip with fewer cuts than KEYFRAME_MAX is unchanged.
# 0 turns it off (flat KEYFRAME_MAX, the previous behaviour). See
# keyframe.shot_frame_cap().
KEYFRAME_SHOT_CAP = int(os.getenv("KEYFRAME_SHOT_CAP", "30"))

# Near-duplicate keyframe removal. `frame_cap` above decides how many frames a
# clip may spend; this decides how many it actually needs. They are different
# defects: the cap fixes "long clips sampled too sparsely", this fixes
# "consecutive samples look identical and each one still costs a VLM call".
#
# What is removed is NOT replaced. Backfilling to the cap would cost exactly as
# much as before and would also hide whether this is working, because the count
# would always equal the cap.
#
# KEYFRAME_DEDUPE_DISTANCE is a Hamming distance over a 64-bit dHash; 0 is
# pixel-identical after downscale. 4 is deliberately tight — this should only
# ever remove frames a person would call the same frame.
# KEYFRAME_DEDUPE_MAX_GAP_SEC is the timeline guard: a frame is only dropped
# when the previous KEPT frame is this close in time. Two identical-looking
# frames seventeen minutes apart are information ("nothing changed"); two two
# seconds apart are noise.
# KEYFRAME_DEDUPE_MIN is the count floor, so a static short clip cannot
# collapse to a single frame.
KEYFRAME_DEDUPE = os.getenv("KEYFRAME_DEDUPE", "1") not in ("0", "false", "False", "")
KEYFRAME_DEDUPE_DISTANCE = int(os.getenv("KEYFRAME_DEDUPE_DISTANCE", "4"))
KEYFRAME_DEDUPE_MAX_GAP_SEC = float(os.getenv("KEYFRAME_DEDUPE_MAX_GAP_SEC", "120"))
KEYFRAME_DEDUPE_MIN = int(os.getenv("KEYFRAME_DEDUPE_MIN", "4"))
# Optional upscale (long edge px) applied to extracted keyframes so the VLM can read
# small on-screen text (招④). 0 = keep native resolution (no scaling, default).
KEYFRAME_RESOLUTION = int(os.getenv("KEYFRAME_RESOLUTION", "0"))

# --- Scoring ---
# The ONLY deterministic arithmetic in the whole scoring path. The four dimension
# values themselves come straight out of an LLM call (scorer.score_video) — there
# is no numeric threshold under them to tune, the rubric is English prose in the
# prompt. So `overall` is the one number a reader can legitimately recompute
# without re-invoking the model, which is exactly what makes the inspector's
# weight sliders honest: re-weighting is real arithmetic on stored dimensions,
# not a re-run dressed up as interactivity.
#
# Single source of truth. scorer builds its prompt sentence from this dict and
# ingest.compute_overall reads it, so the two scoring paths cannot drift apart.
SCORE_WEIGHTS = {
    "hook_strength": 0.3,
    "visual_storytelling": 0.25,
    "pacing": 0.2,
    "structure": 0.25,
}
#: Canonical dimension order — display and iteration both follow it.
SCORE_DIMENSIONS = tuple(SCORE_WEIGHTS)

# --- Audio ---
PANNS_MODEL_PATH = os.getenv("PANNS_MODEL_PATH", "")

# CLAP sound search (`search-sound`, `clap` extra). The ONNX export is not in
# the repo: point REEL_SCOUT_CLAP_DIR at it, or put it in the default below.
# Files are sha256-checked on load (reel_scout/audio/clap.py). The int8 audio
# graph is 3.6x smaller and 2x faster but its retrieval top-1 agrees with fp32
# for only 84% of queries (top-10 overlap 92%), so fp32 is the default.
CLAP_MODEL_TAG = "larger_clap_general@16c8cc3"
CLAP_MODEL_DIR = os.getenv("REEL_SCOUT_CLAP_DIR", "") or os.path.join(
    DATA_DIR, "models", "clap", CLAP_MODEL_TAG)
CLAP_AUDIO_VARIANT = os.getenv("CLAP_AUDIO_VARIANT", "fp32")
AUDIO_WINDOW_SEC = float(os.getenv("AUDIO_WINDOW_SEC", "2.0"))
AUDIO_HOP_SEC = float(os.getenv("AUDIO_HOP_SEC", "1.0"))
#: Confidence a window's dominant class must clear to be recorded. Music and
#: speech sustain across a whole clip and clear this easily.
AUDIO_MIN_CONF = float(os.getenv("AUDIO_MIN_CONF", "0.3"))
#: Separate, lower floor for discrete events (a door, a whoosh, a coin drop).
#: They are brief, so a 2-second window is mostly *other* sound and AudioSet
#: scores them far lower than a sustained bed — measured on three reels tagged
#: "SFX", every effect in them landed between 0.06 and 0.23 while the music
#: behind them sat at 0.8+. Holding effects to the dominant-class threshold
#: therefore keeps the beds and discards exactly what someone studying sound
#: design is looking for.
AUDIO_EVENT_MIN_CONF = float(os.getenv("AUDIO_EVENT_MIN_CONF", "0.12"))
#: How many classes per window to consider. argmax alone loses the case where a
#: window is "Music 0.469, Sound effect 0.400" — the second one is the finding.
AUDIO_TOP_K = int(os.getenv("AUDIO_TOP_K", "3"))
#: How many discrete sound events the merge prompt may list individually. Beds
#: (speech/music/silence) are always folded into a coverage percentage instead —
#: at one row per second of runtime they were the whole problem. Past this count
#: the timeline truncates but the per-label inventory is still printed, so
#: "which effects does this video use" survives even when the timings do not.
AUDIO_MERGE_MAX_EVENTS = int(os.getenv("AUDIO_MERGE_MAX_EVENTS", "40"))
#: Output ceiling for the merge call. It was a literal 800, and 800 is not enough
#: for a talk-heavy clip: a 14-minute interview needed 1038 tokens of JSON, so
#: Ollama stopped at done_reason=length mid-string and every retry failed with
#: "Expecting ',' delimiter" around char 2400-2600 -- read for weeks as "the
#: model emits broken JSON". It is a ceiling, not a target: the model stops on
#: its own when the object is closed, so short clips cost nothing extra.
MERGE_MAX_TOKENS = int(os.getenv("MERGE_MAX_TOKENS", "2000"))

# --- OCR / on-screen text (§4F, L3.5) ---
# Collect burned-in on-screen captions with timestamps as an extra signal layer
# (stronger than L2 caption, fills the L3 gap for low-dialogue/visual reels).
OCR_ENABLED = os.getenv("OCR_ENABLED", "true").lower() in ("true", "1", "yes")
# Which engine reads on-screen text:
#   "vlm"       -> reuse what the VLM already read into text_in_frame (zero new deps)
#   "tesseract" -> dedicated OCR of keyframe JPEGs (opt-in; needs the `ocr` extra +
#                  a tesseract binary; falls back to vlm if unavailable). Stronger
#                  CJK, but violates minimal-deps, hence off by default.
OCR_ENGINE = os.getenv("OCR_ENGINE", "vlm")
# tesseract language models (`+`-joined). Without one tesseract reads English
# only, and Chinese captions come back as Latin noise that, being non-empty,
# replaces the VLM's correct reading. A model that is not installed makes
# tesseract fail, which falls back to the VLM text rather than to noise.
OCR_LANG = os.getenv("OCR_LANG", "chi_tra+eng")

# --- Shot metrics (§4E evidence-based pacing) ---
# Measure cut rhythm (cuts/min) + audio energy/BPM so the pacing score rests on
# evidence, not LLM vibes. On by default: ffmpeg is already required; energy is
# pure-stdlib; BPM is numpy-gated best-effort (skipped cleanly without numpy).
SHOT_METRICS_ENABLED = os.getenv("SHOT_METRICS_ENABLED", "true").lower() in ("true", "1", "yes")
# Scene-change score threshold for counting a hard cut (matches keyframe scene mode).
SHOT_SCENE_THRESHOLD = float(os.getenv("SHOT_SCENE_THRESHOLD", "0.3"))
# Gradual transitions (dissolves / fades), which the scene filter cannot see.
# See shots.gradual_cut_times for the method; the values are from synthetic
# xfade / pan / zoom clips (tests/test_gradual_transitions.py).
SHOT_GRADUAL_ENABLED = os.getenv("SHOT_GRADUAL_ENABLED", "true").lower() in ("true", "1", "yes")
SHOT_GRADUAL_FPS = float(os.getenv("SHOT_GRADUAL_FPS", "4"))
SHOT_GRADUAL_WINDOWS_SEC = os.getenv("SHOT_GRADUAL_WINDOWS_SEC", "1.0,2.0")
SHOT_GRADUAL_MIN_DIFF = float(os.getenv("SHOT_GRADUAL_MIN_DIFF", "0.08"))
SHOT_GRADUAL_STEADY_RATIO = float(os.getenv("SHOT_GRADUAL_STEADY_RATIO", "3.0"))
SHOT_GRADUAL_STEADY_STEP = float(os.getenv("SHOT_GRADUAL_STEADY_STEP", "0.06"))
# The scene pass decodes the whole file: budget = max(MIN, duration * PER_SEC).
SHOT_PASS_TIMEOUT_MIN = float(os.getenv("SHOT_PASS_TIMEOUT_MIN", "180"))
SHOT_PASS_TIMEOUT_PER_SEC = float(os.getenv("SHOT_PASS_TIMEOUT_PER_SEC", "0.5"))
# `style.pacing` bands, in measured cuts/min. The merge LLM writes that label
# before the measurement is folded in, and across 220 short clips (2026-10-29)
# its label was noise: 84% "medium", and the clips it called "slow" averaged
# 56.7 cuts/min against 32.4 for "medium". The defaults are that corpus's
# terciles (p33 7.9, p67 24.6), rounded. A measured clip is labelled from these;
# an unmeasured one keeps the LLM's word.
PACING_SLOW_BELOW_CPM = float(os.getenv("PACING_SLOW_BELOW_CPM", "8"))
PACING_FAST_FROM_CPM = float(os.getenv("PACING_FAST_FROM_CPM", "25"))
# Flash runs: MICRO_RUN_MIN or more consecutive shots each shorter than
# MICRO_SHOT_SEC are one strobe / flash-montage / stop-motion stretch. Counted
# once in `segment_count`, which also sets how far a short clip's keyframe cap
# may grow (KEYFRAME_SHOT_CAP), so a stop-motion reel stops buying 30 VLM calls
# on near-identical frames. See shots.flash_runs().
MICRO_SHOT_SEC = float(os.getenv("MICRO_SHOT_SEC", "0.2"))
MICRO_RUN_MIN = int(os.getenv("MICRO_RUN_MIN", "3"))

# --- External tools ---
FFMPEG_BIN = os.getenv("FFMPEG_BIN", "ffmpeg")
# yt-dlp binary. Empty = auto-resolve, preferring the copy pinned in this venv
# (`python -m yt_dlp`) over whatever `yt-dlp` is first on PATH — a stale PATH
# build silently produces baffling extractor errors. See crawl/ytdlp.py.
YTDLP_BIN = os.getenv("YTDLP_BIN", "")
# User-Agent for Threads post pages. EMPTY BY DEFAULT = Threads is off.
#
# Threads serves browsers a login wall and search crawlers the server-rendered
# post; the crawler only works when it presents a search-crawler User-Agent.
# That impersonates a crawler, and Threads' robots.txt says automated collection
# is prohibited without written permission. A public package must not do that
# on install, so it is opt-in: set this yourself, for your own single posts, at
# your own risk. See docs/threads.md "Off by default".
THREADS_USER_AGENT = os.getenv("THREADS_USER_AGENT", "")

# --- Diarization ---
DIARIZE_ENABLED = os.getenv("DIARIZE_ENABLED", "false").lower() in ("true", "1", "yes")
PYANNOTE_AUTH_TOKEN = os.getenv("PYANNOTE_AUTH_TOKEN", "")

# --- Optional ---
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "")


def ensure_dirs() -> None:
    """Create data directories if they don't exist."""
    for d in [DATA_DIR, VIDEOS_DIR, KEYFRAMES_DIR, ANALYSIS_DIR]:
        os.makedirs(d, exist_ok=True)


def show() -> str:
    """Return resolved config as a formatted string."""
    lines = [
        "Reel Scout Configuration",
        "=" * 40,
        f"DATA_DIR:             {DATA_DIR}",
        f"DB_PATH:              {DB_PATH}",
        f"VLM_BACKEND:          {VLM_BACKEND}",
        f"VLM_MODEL:            {VLM_MODEL or '(auto)'}",
        f"OMLX_BASE_URL:        {OMLX_BASE_URL}",
        f"OLLAMA_BASE_URL:      {OLLAMA_BASE_URL}",
        f"LLM_BACKEND:          {LLM_BACKEND}",
        f"LLM_MODEL:            {LLM_MODEL or '(auto)'}",
        f"LLM_TIMEOUT:          {LLM_TIMEOUT:g}s"
        f" (retries={LLM_MAX_RETRIES}, backoff={LLM_RETRY_BACKOFF:g}s)",
        f"OPENCLAW_BASE_URL:    {OPENCLAW_BASE_URL}",
        f"OPENCLAW_MODEL:       {OPENCLAW_MODEL or '(auto)'}",
        f"ZH_CONVERT:           {ZH_CONVERT}",
        f"ZH_HOTWORDS:          {ZH_HOTWORDS or '(none)'}",
        f"INSPIRE_NAME_RETRIES: {INSPIRE_NAME_RETRIES}",
        f"WHISPER_BACKEND:      {WHISPER_BACKEND}",
        f"WHISPER_MODEL:        {WHISPER_MODEL}",
        f"WHISPER_LANGUAGE:     {WHISPER_LANGUAGE or '(auto)'}",
        f"WHISPER_TASK:         {WHISPER_TASK}",
        f"WHISPER_MULTILINGUAL: {WHISPER_MULTILINGUAL}",
        f"WHISPER_CHUNK_LENGTH: {WHISPER_CHUNK_LENGTH or '(default)'}",
        f"WHISPER_GUARD:        {WHISPER_GUARD_ENABLED}",
        f"IG_COOKIES_FILE:      {ig_cookies_file() or '(not set)'}",
        f"YT_COOKIES_FILE:      {yt_cookies_file() or '(not set)'}",
        f"RATE_LIMIT_PER_MINUTE:{RATE_LIMIT_PER_MINUTE}",
        f"KEYFRAME_STRATEGY:    {KEYFRAME_STRATEGY}",
        f"KEYFRAME_MAX:         {KEYFRAME_MAX}",
        f"KEYFRAME_LONG_SEC:    {KEYFRAME_LONG_SEC}",
        f"KEYFRAME_PER_MIN:     {KEYFRAME_PER_MIN}",
        f"KEYFRAME_MAX_LONG:    {KEYFRAME_MAX_LONG}",
        f"KEYFRAME_SHOT_CAP:    {KEYFRAME_SHOT_CAP or 'off'}",
        f"KEYFRAME_DEDUPE:      {'on' if KEYFRAME_DEDUPE else 'off'}"
        f" (dist<={KEYFRAME_DEDUPE_DISTANCE},"
        f" gap<={KEYFRAME_DEDUPE_MAX_GAP_SEC:g}s, floor={KEYFRAME_DEDUPE_MIN})",
        f"KEYFRAME_RESOLUTION:  {KEYFRAME_RESOLUTION or '(native)'}",
        f"PANNS_MODEL_PATH:     {PANNS_MODEL_PATH or '(not set)'}",
        f"CLAP_MODEL_DIR:       {CLAP_MODEL_DIR} ({CLAP_AUDIO_VARIANT})",
        f"AUDIO_WINDOW_SEC:     {AUDIO_WINDOW_SEC}",
        f"AUDIO_HOP_SEC:        {AUDIO_HOP_SEC}",
        f"SHOT_METRICS_ENABLED: {SHOT_METRICS_ENABLED}",
        f"SHOT_SCENE_THRESHOLD: {SHOT_SCENE_THRESHOLD}",
        f"PACING bands (cpm):   slow <{PACING_SLOW_BELOW_CPM:g}, fast >={PACING_FAST_FROM_CPM:g}",
        f"OCR_ENABLED:          {OCR_ENABLED}",
        f"OCR_ENGINE:           {OCR_ENGINE}",
        f"FFMPEG_BIN:           {FFMPEG_BIN}",
        f"YTDLP_BIN:            {YTDLP_BIN or '(auto)'}",
        f"THREADS_USER_AGENT:   {THREADS_USER_AGENT or '(not set -- Threads is off)'}",
        f"DIARIZE_ENABLED:      {DIARIZE_ENABLED}",
        f"PYANNOTE_AUTH_TOKEN:  {'***' if PYANNOTE_AUTH_TOKEN else '(not set)'}",
        f"WEBHOOK_URL:          {WEBHOOK_URL or '(not set)'}",
    ]
    return "\n".join(lines)
