"""Batch a list of reels from a shared doc — `reel-scout batch`.

The input is a Google Doc, a Sheet, a plain URL, a local file or stdin: anywhere
a person keeps the clips they want decoded. Everything that looks like an IG /
TikTok / YouTube Shorts link gets analyzed and exported as a self-contained
bundle, one directory per entry.

**The machine decides nothing on the user's behalf.** A box with a reachable VLM
runs the full pipeline. A box without one is not silently downgraded to a
transcript — that would quietly drop the craft score, which is the part worth
having. Instead the capability is reported and `--mode` has to be chosen:

    full        local VLM does the visual layer and the score
    agent       skip the VLM; an agent reads the keyframes and writes its own
                findings back with `reel-scout ingest` (see SKILL.md Step 2b)
    transcript  transcript and structure only, and say so

`full` is assumed only when a VLM actually answers, because then there is nothing
to choose.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import signal
import subprocess
import sys
import time
import unicodedata
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .utils import https

#: Only the platforms the pipeline can actually ingest. A shared doc collects
#: Drive links and long-form YouTube too; those are not silently attempted.
URL_RE = re.compile(
    r"https?://(?:www\.)?("
    # The account-scoped form (instagram.com/<handle>/reel/<code>/) is what
    # Instagram's share button emits. Missing it here is worse than the
    # crawler's parse error: a batch list silently drops those rows.
    r"instagram\.com/(?:[\w.]+/)?(?:reel|reels|p)/[\w\-]+"
    r"|(?:vm\.|vt\.)?tiktok\.com/[^\s,\"'）)]+"
    r"|youtube\.com/shorts/[\w\-]+"
    r"|youtu\.be/[\w\-]+"
    r")[^\s,\"'）)]*",
    re.IGNORECASE,
)

DOC_ID_RE = re.compile(r"docs\.google\.com/(document|spreadsheets)/d/([\w\-]+)")

MODES = ("full", "agent", "transcript")

FETCH_TIMEOUT = 30


# --- source ----------------------------------------------------------------

def export_url(url: str) -> str:
    """Rewrite a Google `/edit` link to its no-auth export endpoint.

    Doc → `export?format=txt`, Sheet → `export?format=csv`. Both work on a file
    shared as "anyone with the link", so nobody has to Publish to web or set up
    OAuth just to read a list. Non-Google URLs pass through.
    """
    m = DOC_ID_RE.search(url)
    if not m:
        return url
    kind, doc_id = m.group(1), m.group(2)
    return "https://docs.google.com/%s/d/%s/export?format=%s" % (
        kind, doc_id, "txt" if kind == "document" else "csv")


def fetch(url: str) -> str:
    real = export_url(url)
    req = urllib.request.Request(real, headers={"User-Agent": "reel-scout-batch"})
    with https.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    if "docs.google.com" in real and "<html" in text[:400].lower():
        raise RuntimeError(
            "got a Google sign-in page instead of the file.\n"
            "  Set the doc's sharing to 'Anyone with the link - Viewer' and retry.\n"
            "  (tried: %s)" % real)
    return text


# --- parsing ---------------------------------------------------------------

_HEADERS = {"name", "姓名", "學員", "暱稱", "email", "timestamp", "時間戳記", "url", "連結"}


def _clean_name(raw: str) -> str:
    name = raw.strip().strip("-–—·•[]()（）「」:：,，\t ")
    return "" if name.lower() in _HEADERS else name[:40]


def _is_timestamp(cell: str) -> bool:
    return bool(re.match(r"^\s*\d{4}[/\-]\d{1,2}[/\-]\d{1,2}", cell))


def _name_from_cells(cells: Sequence[str], url_idx: int) -> str:
    """Nearest preceding cell that looks like a label, skipping form timestamps."""
    for cell in reversed(list(cells[:url_idx])):
        if not cell.strip() or _is_timestamp(cell):
            continue
        name = _clean_name(cell)
        if name:
            return name
    return ""


def parse_rows(text: str) -> List[Tuple[str, str]]:
    """[(label, url)] in document order, one entry per distinct URL.

    CSV and free text need different rules for where the label lives, so they are
    handled separately: a spreadsheet row is read cell-wise (flattening it makes
    the form's timestamp column look like part of the name), while a free-text
    line takes whatever precedes the link.
    """
    out: List[Tuple[str, str]] = []
    seen: Set[str] = set()

    def add(label: str, raw: str) -> None:
        url = raw.rstrip(".,;、。")
        if url not in seen:
            seen.add(url)
            out.append((label, url))

    rows: List[List[str]] = []
    if "," in text and "\n" in text:
        try:
            rows = [r for r in csv.reader(io.StringIO(text)) if len(r) > 1]
        except csv.Error:
            rows = []

    if rows:
        for cells in rows:
            for idx, cell in enumerate(cells):
                for m in URL_RE.finditer(cell):
                    add(_name_from_cells(cells, idx), m.group(0))
        if out:
            return out

    for line in text.splitlines():
        for m in URL_RE.finditer(line):
            add(_clean_name(line[:m.start()]), m.group(0))
    return out


#: Any link at all, for reporting what parse_rows declined. Deliberately loose:
#: its only job is to make the declined rows visible.
ANY_URL_RE = re.compile(r"https?://[^\s,\"'）)<>]+", re.IGNORECASE)


def skipped_links(text: str) -> List[str]:
    """Links in *text* that parse_rows will not batch, in document order.

    URL_RE deliberately leaves out long-form YouTube, Threads, Facebook and Drive
    links. Leaving them out is a decision; leaving them out *without saying so*
    is not -- a queue of 75 printed "Found 70" and the other five simply never
    ran, with nothing on screen to show they had been in the list.
    """
    taken = {u for _, u in parse_rows(text)}
    out: List[str] = []
    for m in ANY_URL_RE.finditer(text):
        url = m.group(0).rstrip(".,;、。")
        if DOC_ID_RE.search(url):
            continue
        if url in taken or URL_RE.match(url):
            continue
        if url not in out:
            out.append(url)
    return out


def _url_key(url: str) -> str:
    """The post/video code in a reel URL (``DcHhpJiPM7b``, ``Daedu4_rr9U``)."""
    path = url.split("?", 1)[0].rstrip("/")
    tail = path.rsplit("/", 1)[-1] if "/" in path else ""
    return re.sub(r"[^\w\-]", "", tail)


def slugify(label: str, index: int, url: str = "") -> str:
    """Filesystem-safe directory name. CJK is kept — most labels are names.

    An unlabelled entry is named after its URL's post code when there is one.
    ``clip-<index>`` restarts at 01 every run, so a second run into the same
    --out wrote its clips into the first run's directories: clip-07 ended up
    holding three different creators' pages from two batches two months apart,
    with nothing to say which belonged to which.
    """
    if not label:
        key = _url_key(url) if url else ""
        return ("clip-%s" % key) if key else ("clip-%02d" % index)
    kept: List[str] = []
    for ch in unicodedata.normalize("NFKC", label):
        if ch.isalnum():
            kept.append(ch)
        elif ch in " _-" and kept and kept[-1] != "-":
            kept.append("-")
    return "".join(kept).strip("-") or ("clip-%02d" % index)


# --- capability ------------------------------------------------------------

def probe() -> Dict[str, bool]:
    """{'vlm': bool, 'whisper': bool} from the same checks `config check` runs."""
    from .cli import _run_config_checks

    state = {"vlm": False, "whisper": False}
    for name, ok, _detail in _run_config_checks():
        if name.startswith("VLM"):
            state["vlm"] = bool(ok)
        elif name == "whisper":
            state["whisper"] = bool(ok)
    return state


def resolve_mode(requested: Optional[str], caps: Dict[str, bool]) -> Tuple[Optional[str], str]:
    """(mode, message). mode None means: stop and let the user choose.

    A reachable VLM makes `full` unambiguous, so it is assumed. Without one there
    is a real decision — install a model, let an agent do it, or accept less — and
    guessing on the user's behalf is how the score silently goes missing.
    """
    if requested:
        if requested not in MODES:
            return None, "unknown mode %r (choose from: %s)" % (requested, ", ".join(MODES))
        if requested == "full" and not caps["vlm"]:
            return None, ("--mode full needs a reachable VLM backend and there isn't one.\n"
                          "  Start it (e.g. `ollama serve`), or use --mode agent.")
        return requested, ""

    if caps["vlm"]:
        return "full", ""

    return None, (
        "No local VLM is reachable, so the visual layer and the craft score cannot\n"
        "be produced by this machine. That is a choice, not an error — pick one:\n"
        "\n"
        "  --mode agent       an agent reads the keyframes and writes its own\n"
        "                     descriptions and score back (SKILL.md Step 2b).\n"
        "                     No model, no API key. Recommended if you got here\n"
        "                     through Claude.\n"
        "  --mode transcript  transcript and structure only, no visual layer.\n"
        "  --mode full        after starting a local VLM (e.g. `ollama serve`).\n"
        "\n"
        "Re-run with one of those.")


# --- run -------------------------------------------------------------------

def self_cmd(*args: str) -> List[str]:
    """Invoke this same install, not whatever `reel-scout` PATH happens to hold.

    Shelling out to the bare name assumes the venv's bin directory is on PATH.
    It often isn't — `./env/bin/reel-scout batch ...` without activating the venv
    is a completely ordinary thing to do, and it used to die on a raw
    FileNotFoundError traceback partway through a batch.
    """
    return [sys.executable, "-m", "reel_scout.cli"] + list(args)


TIMED_OUT = 124
"""What `timeout(1)` returns, reused so a hang and a crash can be told apart.

The reason string reaching `batch_items.error_message` and the MCP `failed[]`
list is the whole point of the distinction: "timed out after 1800s" and "exited
non-zero" ask the operator to do completely different things.
"""


def _run(cmd: Sequence[str], verbose: bool, timeout: Optional[float] = None) -> int:
    """Run a child step, killing its whole process group if it overruns.

    `subprocess.run(..., stdout=PIPE, timeout=T)` cannot be used here, and the
    reason is worth stating because it fails in the worst possible way: on
    timeout it kills the *child* and then calls `communicate()`, which blocks
    until the pipe closes -- and the pipe does not close, because `analyze`'s
    grandchildren (ffmpeg, yt-dlp, whisper) inherited that same stdout handle.
    The timeout support would hang inside its own timeout handler, which is
    indistinguishable from the hang it was added to prevent.

    So: a new session, and a kill aimed at the group. `mcp/tools.py`'s
    `_spawn_worker` already carries the platform split this copies. Windows has
    no group to aim at; there the child goes into a job object instead.
    """
    if verbose:
        print("    $ " + " ".join(cmd))

    popen_kw = {}
    job = None
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        job = _WindowsJob()
        popen_kw["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | job.CREATE_SUSPENDED)
    else:
        popen_kw["start_new_session"] = True

    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **popen_kw)
        if job is not None:  # pragma: no cover - exercised on Windows only
            job.adopt(proc)
        try:
            out_bytes, _ = proc.communicate(timeout=timeout)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            _kill_group(proc, job)
            out_bytes = _drain(proc)
            rc = TIMED_OUT
    finally:
        if job is not None:  # pragma: no cover - exercised on Windows only
            job.close()
    if verbose:
        out = (out_bytes or b"").decode("utf-8", errors="replace").strip()
        if out:
            print("      " + out.replace("\n", "\n      "))
    return rc


class _WindowsJob(object):  # pragma: no cover - exercised on Windows only
    """The child and everything it goes on to start, as one thing to kill.

    `taskkill /T` looks like the shorter answer and is not a reliable one: it
    walks live parent links and kills leaves first, so a parent that answers a
    dead ffmpeg by starting another leaves that one running (5 tries in 6 when
    measured), and a process whose parent already exited is never found. Job
    membership is inherited at creation and ended by a single call.

    The child is started suspended and resumed once it is in the job, so
    nothing it starts can be born outside. The job does not kill on close: a
    step that finishes normally is left exactly as before.
    """

    CREATE_SUSPENDED = 0x00000004

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._kernel32 = ctypes.WinDLL("kernel32")
        self._ntdll = ctypes.WinDLL("ntdll")
        handle = wintypes.HANDLE
        self._kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        self._kernel32.CreateJobObjectW.restype = handle
        self._kernel32.AssignProcessToJobObject.argtypes = (handle, handle)
        self._kernel32.TerminateJobObject.argtypes = (handle, wintypes.UINT)
        self._kernel32.CloseHandle.argtypes = (handle,)
        self._ntdll.NtResumeProcess.argtypes = (handle,)
        self._handle = self._kernel32.CreateJobObjectW(None, None)
        self._holds_child = False

    def _assign(self, process: int) -> bool:
        return bool(self._handle
                    and self._kernel32.AssignProcessToJobObject(self._handle, process))

    def adopt(self, proc: "subprocess.Popen") -> None:
        """Put the suspended child in the job, then let it run."""
        process = int(proc._handle)  # type: ignore[attr-defined]
        self._holds_child = self._assign(process)
        if self._ntdll.NtResumeProcess(process) != 0:
            # Still frozen. Fail the step now rather than after its whole budget.
            proc.kill()

    def kill(self) -> bool:
        """End every process in the job. False when the child is not in it."""
        return self._holds_child and bool(
            self._kernel32.TerminateJobObject(self._handle, 1))

    def close(self) -> None:
        if self._handle:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None


#: How long to wait for a killed step's pipe to close on Windows.
_KILL_GRACE = 10.0


def _drain(proc: "subprocess.Popen") -> bytes:
    """What the killed step had printed.

    Unbounded on POSIX, where the group kill leaves nobody to hold the pipe.
    Windows may refuse the job object, and then a grandchild can outlive the
    kill: its output is not worth the rest of the batch.
    """
    try:
        return proc.communicate(timeout=_KILL_GRACE if os.name == "nt" else None)[0]
    except subprocess.TimeoutExpired:  # pragma: no cover - Windows only
        proc.poll()
        return b""


def _kill_group(proc: "subprocess.Popen", job: Optional[_WindowsJob] = None) -> None:
    """Take the grandchildren with it, and never take ourselves.

    Killing only the child leaves ffmpeg running and still holding the pipe,
    which is how a timeout turns into a permanent block -- hence the group kill.

    But a group kill aimed at the wrong group is catastrophic in a way an
    ordinary bug is not: if the child ever shares our process group, SIGKILL
    reaches this process, its parent, and whatever launched them, with no
    traceback and no exit message. `start_new_session=True` above is supposed to
    prevent that, and this check is here because "supposed to" is not a strong
    enough guarantee for an operation that cannot be undone or observed. Read the
    group and compare before firing; fall back to killing just the child, which
    is a smaller failure than killing the batch.
    """
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        if job is None or not job.kill():
            proc.kill()
        return
    pgid = _group_to_kill(proc)
    if pgid is None:
        proc.kill()
        return
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        proc.kill()


def _group_to_kill(proc: "subprocess.Popen") -> Optional[int]:
    """The child's process group, or None when killing it would kill us too.

    Split out from the kill so the decision can be tested without anyone having
    to actually fire a SIGKILL at their own process group to find out. That is
    not hypothetical: the guard was added after a mutation run set
    `start_new_session=False`, and the resulting group kill took down the test
    process, its parent, and the harness above them -- with no traceback,
    because there was nobody left to print one. The tooling then re-ran against
    a file it had never restored.
    """
    try:
        pgid = os.getpgid(proc.pid)
    except OSError:
        return None
    return None if pgid == os.getpgid(0) else pgid


def _video_ids(conn) -> Set[str]:
    return {r[0] for r in conn.execute("SELECT id FROM videos")}


def reported_video_id(report_path: str) -> Optional[str]:
    """The video id the `analyze` child says it produced, or None.

    This is the primary answer: the child knows which row it wrote, and no
    other process's writes can change what it reports. None when the report is
    missing, unreadable, or does not name exactly one video.
    """
    try:
        with open(report_path, "r", encoding="utf-8") as f:
            items = json.load(f).get("items") or []
    except (OSError, ValueError, AttributeError):
        return None
    ids = {it.get("video_id") for it in items if isinstance(it, dict)}
    ids.discard(None)
    if len(ids) == 1:
        return next(iter(ids))
    return None


def resolve_video_id(conn, before: Set[str], url: str) -> Optional[str]:
    """Fallback when the child's report is unavailable: which row is ours?

    A row only counts if its stored url is the url this entry passed to
    `analyze` -- the child stores exactly that string. Set difference alone is
    not enough: when this entry's video was already in the library, the child
    adds no row, and a row another process added in the same window (a second
    batch, MCP `analyze`, the CLI) was the only "new" one -- and got claimed,
    handing that video's analysis to this entry's label. None means the caller
    must skip: one bundle fewer beats a bundle under the wrong name.
    """
    new = _video_ids(conn) - before
    same_url = {r[0] for r in conn.execute("SELECT id FROM videos WHERE url = ?", (url,))}
    mine = new & same_url
    if len(mine) == 1:
        return next(iter(mine))
    if not mine and len(same_url) == 1:
        return next(iter(same_url))
    return None


def _report_path(out_root: str, index: int) -> str:
    """Where the analyze child writes the id it produced. Cleared first so a
    leftover from an earlier run can never be read as this one's answer."""
    path = os.path.join(out_root, ".analyze-ids-%d-%d.json" % (os.getpid(), index))
    _discard(path)
    return path


def _discard(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def needs_completion(conn, video_id: str) -> bool:
    """True when a video has keyframes but nothing has described them yet."""
    from . import db

    # Current frames only: nothing will ever describe one from another run.
    return (len(db.get_described_keyframe_ids(conn, video_id))
            < len(db.get_keyframes(conn, video_id)))


def has_score(conn, video_id: str) -> bool:
    """True when this video already carries a score row."""
    row = conn.execute(
        "SELECT 1 FROM scores WHERE video_id = ? LIMIT 1", (video_id,)).fetchone()
    return row is not None




def _step_failure(step: str, rc: int, timeout: float) -> str:
    """What to record when a child step did not succeed.

    A hang and a crash want different responses from whoever reads this, and
    until now both arrived as "exited non-zero".
    """
    if rc == TIMED_OUT:
        return "%s timed out after %gs" % (step, timeout)
    return "%s exited non-zero" % step


def _archive_manifest(out_root: str, result: Dict[str, Any]) -> str:
    """Keep this run's manifest under manifests/<stamp>.json; returns its path.

    manifest.json is "the latest run" and stays that way (MCP batch_status reads
    it). But the CLI writes every run into the same --out by default, so each run
    replaced the last one's record: seven chunks into one root on 2026-10-02 left
    a manifest describing only the seventh. The bundles accumulate; the record of
    which run produced which bundle did not.
    """
    folder = os.path.join(out_root, "manifests")
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d-%H%M%S")
    path = os.path.join(folder, stamp + ".json")
    n = 2
    while os.path.exists(path):
        path = os.path.join(folder, "%s-%d.json" % (stamp, n))
        n += 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return path


def run_batch(entries: List[Tuple[str, str]], out_root: str, mode: str,
              max_mb: str = "25", verbose: bool = False,
              on_progress: Optional[Callable[[Dict[str, Any]], Any]] = None,
              score: bool = True,
              deadline_sec: float = 0.0,
              ) -> Dict[str, Any]:
    """Analyze and bundle every entry. Returns the manifest it also writes.

    `on_progress` is called at each state transition with a dict carrying an
    "event" key. Without it nothing changes -- but with it a caller can persist
    progress as it happens, which is the difference between a run interrupted at
    15/20 leaving a recoverable record and leaving a database that says zero
    beside a directory holding fifteen finished bundles. Returning the string
    "cancel" from an item_start stops the run before the next entry; the one in
    flight is never interrupted, because half an analysis is worse than one more
    finished video.
    """
    from . import config, db
    import sqlite3

    def emit(event: str, **fields: Any) -> Any:
        if on_progress is None:
            return None
        fields["event"] = event
        try:
            return on_progress(fields)
        except Exception:
            # A broken progress sink must not take down a job that is working.
            return None

    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    db.init_db(conn)

    os.makedirs(out_root, exist_ok=True)
    done: List[Dict[str, str]] = []
    failed: List[Dict[str, str]] = []
    pending: List[Dict[str, str]] = []
    cancelled = False
    deadline_hit = False
    not_attempted: List[Dict[str, str]] = []

    # monotonic, not wall clock: an NTP correction must not move the deadline.
    started = time.monotonic()

    used_slugs: Set[str] = set()
    for i, (label, url) in enumerate(entries, 1):
        slug = slugify(label, i, url)
        # One student, two reels, same label: both slugged to one directory and
        # the second bundle overwrote the first (IG titles are "Video by
        # <handle>", so the page filenames collide too) while the manifest
        # listed both as done. The first keeps the plain name.
        if slug in used_slugs:
            base = "%s-%s" % (slug, _url_key(url) or "%02d" % i)
            slug, n = base, 2
            while slug in used_slugs:
                slug, n = "%s-%d" % (base, n), n + 1
        used_slugs.add(slug)
        # Checked here and nowhere else, matching the cancel contract exactly:
        # half an analysis is worse than one more finished video. Overshoot is
        # therefore bounded by one item, not by the deadline.
        if deadline_sec and (time.monotonic() - started) > deadline_sec:
            deadline_hit = True
            not_attempted = [{"label": lb, "url": u} for lb, u in entries[i - 1:]]
            print("\n  Deadline reached after %d/%d — %d not attempted"
                  % (i - 1, len(entries), len(not_attempted)))
            emit("deadline", attempted=i - 1, remaining=len(not_attempted))
            break
        if emit("item_start", index=i, total=len(entries),
                label=label, slug=slug, url=url) == "cancel":
            cancelled = True
            not_attempted = [{"label": lb, "url": u} for lb, u in entries[i - 1:]]
            break
        print("\n[%d/%d] %s" % (i, len(entries), label or slug))
        print("    %s" % url)

        before = _video_ids(conn)
        report = _report_path(out_root, i)
        cmd = self_cmd("analyze", url, "--report-ids", report)
        if mode != "full":
            cmd.append("--skip-vision")
        rc = _run(cmd, verbose, timeout=config.BATCH_ANALYZE_TIMEOUT)
        reported = reported_video_id(report)
        _discard(report)
        if rc != 0:
            reason = _step_failure("analyze", rc, config.BATCH_ANALYZE_TIMEOUT)
            print("    x %s" % reason)
            failed.append({"label": label, "url": url, "reason": reason})
            emit("item_failed", url=url, label=label, reason=reason)
            continue

        vid = reported or resolve_video_id(conn, before, url)
        if not vid:
            print("    x could not tell which video this produced — skipped, not guessed")
            failed.append({"label": label, "url": url, "reason": "video id unresolved"})
            emit("item_failed", url=url, label=label, reason="video id unresolved")
            continue
        emit("item_analyzed", url=url, label=label, slug=slug, video_id=vid)

        entry = {"label": label, "slug": slug, "url": url, "video_id": vid}
        if mode == "agent" and needs_completion(conn, vid):
            pending.append(entry)
            emit("item_needs_vision", url=url, video_id=vid)

        dest = os.path.join(out_root, slug)
        emit("item_exporting", url=url, video_id=vid, bundle_dir=dest)
        rc = _run(self_cmd("export", "--format", "bundle", "--video", vid,
                           "-o", dest, "--max-mb", str(max_mb)), verbose,
                  timeout=config.BATCH_EXPORT_TIMEOUT)
        if rc != 0:
            reason = _step_failure("export", rc, config.BATCH_EXPORT_TIMEOUT)
            print("    x %s" % reason)
            failed.append({"label": label, "url": url, "reason": reason})
            emit("item_failed", url=url, label=label, reason=reason)
            continue

        entry["bundle_dir"] = dest
        done.append(entry)
        print("    ok %s" % dest)
        emit("item_done", url=url, label=label, video_id=vid, bundle_dir=dest)

    # --- scoring pass -------------------------------------------------------
    #
    # Deliberately *after* the loop rather than inside it. Scoring uses a
    # different (larger) model than the visual layer, and on a machine that
    # cannot hold both resident every per-item score forces the pair to be
    # swapped out and back in — measured at ~2.2x the per-item cycle over a
    # 9-reel batch, while the scoring inference itself is 7-10 seconds. Run
    # once at the end and the scorer loads once for the whole batch.
    #
    # The retry is not defensive padding: the first call after a batch of VLM
    # work is the one that pays the model load, and that is exactly the call
    # observed hitting the backend's timeout. The same reel scored in under two
    # minutes once the model was warm.
    # Gated on the deadline for the same reason it is gated on cancel: the run
    # was told to stop, and a scoring pass over everything finished so far is
    # not a smaller version of stopping.
    if score and mode == "full" and not cancelled and not deadline_hit:
        todo = [e for e in done if not has_score(conn, e["video_id"])]
        if todo:
            print("\nScoring %d reel(s)..." % len(todo))
            emit("scoring_pass_start", count=len(todo))
            rescored = []
            for e in todo:
                emit("item_scoring", url=e["url"], video_id=e["video_id"])
                ok = _run(self_cmd("score", e["video_id"]), verbose,
                          timeout=config.batch_score_timeout()) == 0
                if not ok:
                    print("    ... scoring %s timed out or failed, retrying once"
                          % (e["label"] or e["slug"]))
                    ok = _run(self_cmd("score", e["video_id"]), verbose,
                          timeout=config.batch_score_timeout()) == 0
                if ok:
                    rescored.append(e)
                    emit("item_scored", url=e["url"], video_id=e["video_id"])
                else:
                    # The analysis is the expensive part and it is already safe
                    # in the database; a missing verdict is recoverable with
                    # `reel-scout score <id>` later.
                    print("    ! scoring failed for %s -- keeping the analysis"
                          % (e["label"] or e["slug"]))
                    emit("item_score_failed", url=e["url"], video_id=e["video_id"])
            # The bundles were written before the verdict existed, so refresh
            # exactly the ones that gained a score.
            for e in rescored:
                _run(self_cmd("export", "--format", "bundle", "--video", e["video_id"],
                              "-o", e["bundle_dir"], "--max-mb", str(max_mb)), verbose,
                     timeout=config.BATCH_EXPORT_TIMEOUT)

    conn.close()
    result = {"mode": mode, "done": done, "failed": failed, "pending_completion": pending}
    # Conditional, exactly like `cancelled` already was. A clean run keeps the
    # four-key manifest byte-identical, which is what `test_batch.py`'s exact
    # keyset assertion guards -- and that assertion is the only thing stopping
    # this schema from growing by accretion.
    if cancelled:
        result["cancelled"] = True
    if deadline_hit:
        result["deadline_exceeded"] = True
    if not_attempted:
        result["not_attempted"] = not_attempted
    with open(os.path.join(out_root, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    _archive_manifest(out_root, result)
    emit("batch_done", result=result, cancelled=cancelled)
    return result
