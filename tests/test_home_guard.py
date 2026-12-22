"""The suite must never write to the home directory of whoever runs it.

One test did: it moved `~` by setting HOME, which Windows ignores, so its stub
skill was installed into the real home. CI could not notice, because CI is
Linux, where HOME alone is enough.

The guard lives in conftest.py. A guard is only worth having if it fires, so
most of these commit the offence for real -- in a child pytest session with a
stand-in home.
"""
from __future__ import annotations

import ast
import ntpath
import os
import posixpath
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

#: The variable this platform does *not* read `~` from.
IGNORED_HERE = "HOME" if os.name == "nt" else "USERPROFILE"


def _session(home, scratch, body):
    """Run `body` as a test file under this repo's conftest, with `home` as `~`."""
    home.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True)
    case = scratch / "test_case.py"
    case.write_text("import os\n" + body, encoding="utf-8")
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
               TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch))
    env.pop("PYTEST_ADDOPTS", None)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.conftest", "-p", "no:cacheprovider",
         "--rootdir", str(scratch), str(case)],
        cwd=str(REPO), env=env, timeout=120,
        capture_output=True, text=True, encoding="utf-8", errors="replace")


def _files_under(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def test_fake_home_moves_tilde_on_both_platforms(fake_home):
    """ntpath and posixpath both import everywhere, so Linux CI checks the half
    of this that only Windows would otherwise see."""
    assert ntpath.expanduser("~") == str(fake_home)
    assert posixpath.expanduser("~") == str(fake_home)


@pytest.mark.parametrize("body", [
    pytest.param("""
def test_moves_the_wrong_variable(tmp_path, monkeypatch):
    monkeypatch.setenv(%r, str(tmp_path))
    os.makedirs(os.path.expanduser("~/.claude/skills/x"))
""" % IGNORED_HERE, id="mkdir-after-moving-the-wrong-variable"),
    pytest.param("""
def test_swallows_the_refusal():
    try:
        open(os.path.expanduser("~/notes.txt"), "w").close()
    except Exception:
        pass
""", id="open-with-the-error-swallowed"),
    pytest.param("""
def test_opens_a_database():
    import sqlite3
    sqlite3.connect(os.path.expanduser("~/library.db")).execute("create table t (x)")
""", id="sqlite"),
])
def test_a_write_to_the_real_home_is_refused_and_reported(tmp_path, body):
    home = tmp_path / "real_home"
    done = _session(home, tmp_path / "scratch", body)

    assert done.returncode == 1, done.stdout + done.stderr
    assert "real home directory" in done.stdout
    assert _files_under(home) == []        # refused, not cleaned up afterwards


def test_fake_home_is_the_way_out(tmp_path):
    home = tmp_path / "real_home"
    done = _session(home, tmp_path / "scratch", """
def test_isolated(fake_home):
    os.makedirs(os.path.expanduser("~/.claude/skills/x"))
    assert (fake_home / ".claude" / "skills" / "x").is_dir()
""")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _files_under(home) == []


def test_a_temp_dir_inside_home_is_not_an_offence(tmp_path):
    """The normal layout on Windows: %TEMP% is %USERPROFILE%\\AppData\\Local\\Temp."""
    home = tmp_path / "real_home"
    done = _session(home, home / "AppData" / "Local" / "Temp", """
def test_uses_tmp_path(tmp_path):
    (tmp_path / "x").write_text("fine")
""")
    assert done.returncode == 0, done.stdout + done.stderr


def test_no_test_moves_home_by_hand():
    """The Linux half of the check: setting HOME alone works there, so CI can
    only see this mistake in the source."""
    offenders = []
    for path in sorted((REPO / "tests").glob("*.py")):
        if path.name == "conftest.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call)
                    and getattr(node.func, "attr", "") in ("setenv", "delenv")
                    and node.args and getattr(node.args[0], "value", None)
                    in ("HOME", "USERPROFILE")):
                offenders.append("%s:%d" % (path.name, node.lineno))
    assert not offenders, "use the `fake_home` fixture instead: %s" % ", ".join(offenders)
