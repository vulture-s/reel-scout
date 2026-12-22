"""A timed-out batch step takes everything it started down with it.

Real processes on purpose: the failure this guards against is invisible to a
mock. Killing only the direct child looks right, returns TIMED_OUT, and then
waits for a pipe the grandchild still holds -- so on Windows, where that is all
the timeout did, one wedged ffmpeg stopped the whole batch.

Liveness is judged by a heartbeat file each process appends to, not by pid:
probing a pid needs a different call on every platform and lies once the pid is
reused.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time

import pytest

from reel_scout import batch

#: Appends to argv[1] ten times a second for a minute and a half.
TICK = """
    import sys, time
    end = time.time() + 90
    while time.time() < end:
        with open(sys.argv[1], "a") as f:
            f.write(".")
        time.sleep(0.1)
"""

#: argv: own heartbeat, tick script, grandchild's heartbeat.
CHILDREN = {
    # ffmpeg under analyze: the child waits for it.
    "waits": """
        import subprocess, sys
        kid = subprocess.Popen([sys.executable, sys.argv[2], sys.argv[3]])
        while kid.poll() is None:
            with open(sys.argv[1], "a") as f:
                f.write(".")
            try:
                kid.wait(0.1)
            except subprocess.TimeoutExpired:
                pass
    """,
    # A fallback path: the child answers a dead grandchild with another one.
    # A kill that walks the tree leaf by leaf loses this race.
    "restarts": """
        import subprocess, sys
        for _ in range(3):
            with open(sys.argv[1], "a") as f:
                f.write(".")
            subprocess.Popen([sys.executable, sys.argv[2], sys.argv[3]]).wait()
    """,
    # The process in between is gone, so no parent link leads to the grandchild.
    "orphans": """
        import subprocess, sys, time
        middle = "import subprocess, sys; subprocess.Popen([sys.executable] + sys.argv[1:])"
        subprocess.call([sys.executable, "-c", middle, sys.argv[2], sys.argv[3]])
        for _ in range(600):
            with open(sys.argv[1], "a") as f:
                f.write(".")
            time.sleep(0.1)
    """,
}


def _size(path):
    return path.stat().st_size if path.exists() else 0


@pytest.mark.parametrize("kind", sorted(CHILDREN))
def test_a_timeout_ends_the_child_and_what_it_started(tmp_path, kind):
    tick = tmp_path / "tick.py"
    tick.write_text(textwrap.dedent(TICK), encoding="utf-8")
    child = tmp_path / "child.py"
    child.write_text(textwrap.dedent(CHILDREN[kind]), encoding="utf-8")

    # The kill proves nothing unless both were up when it came, and a loaded
    # machine can take seconds to start the interpreters.
    for budget in (3, 12, 40):
        mine, theirs = tmp_path / ("child-%d" % budget), tmp_path / ("grand-%d" % budget)
        started = time.monotonic()
        rc = batch._run([sys.executable, str(child), str(mine), str(tick), str(theirs)],
                        verbose=False, timeout=budget)
        elapsed = time.monotonic() - started
        if _size(mine) and _size(theirs):
            break
    assert _size(mine) and _size(theirs), "the process tree never came up"

    assert rc == batch.TIMED_OUT
    assert elapsed < budget + 15, (
        "_run came back %.0fs after a %ds timeout -- it waited for a survivor"
        % (elapsed, budget))
    before = (_size(mine), _size(theirs))
    time.sleep(1.5)
    assert (_size(mine), _size(theirs)) == before, "something is still running"


def test_a_step_that_finishes_is_reported_as_it_exited(capsys):
    """The Windows path starts the child frozen; it has to thaw, and its output
    and exit code have to arrive unchanged."""
    assert batch._run([sys.executable, "-c", "print('hello')"], verbose=True, timeout=60) == 0
    assert "hello" in capsys.readouterr().out
    assert batch._run([sys.executable, "-c", "raise SystemExit(3)"],
                      verbose=False, timeout=60) == 3


@pytest.mark.skipif(os.name != "nt", reason="job objects are Windows only")
def test_without_a_job_the_batch_still_moves_on(tmp_path, monkeypatch):
    """Windows can refuse a job object. Then only the direct child dies, which is
    the old behaviour -- but the wait for its pipe has to be bounded, or the one
    stuck clip is again the end of the batch."""
    monkeypatch.setattr(batch, "_KILL_GRACE", 1.0)
    monkeypatch.setattr(batch._WindowsJob, "_assign", lambda self, process: False)
    tick = tmp_path / "tick.py"
    tick.write_text(textwrap.dedent(TICK).replace("+ 90", "+ 25"), encoding="utf-8")

    started = time.monotonic()
    rc = batch._run([sys.executable, "-c",
                     "import subprocess, sys; subprocess.call([sys.executable] + sys.argv[1:])",
                     str(tick), str(tmp_path / "beat")], verbose=False, timeout=3)

    assert rc == batch.TIMED_OUT
    assert time.monotonic() - started < 15
