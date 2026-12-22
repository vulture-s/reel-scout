from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile

import pytest

from reel_scout import config, db


TMP_ROOT = os.path.join(os.path.dirname(__file__), "_tmp")


@pytest.fixture
def temp_db(monkeypatch, request):
    """Point every config path at a throwaway dir and hand back the db path.

    Patches config rather than passing a connection around, because the CLI
    handlers take only `args` and call db.init_db() themselves — they resolve
    the database through config.DB_PATH, so that is the only seam.
    """
    os.makedirs(TMP_ROOT, exist_ok=True)
    data_dir = os.path.join(TMP_ROOT, request.node.name[:60])
    shutil.rmtree(data_dir, ignore_errors=True)
    os.makedirs(data_dir, exist_ok=True)
    db_path = os.path.join(data_dir, "reel_scout.db")
    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "VIDEOS_DIR", os.path.join(data_dir, "videos"))
    monkeypatch.setattr(config, "KEYFRAMES_DIR", os.path.join(data_dir, "keyframes"))
    monkeypatch.setattr(config, "ANALYSIS_DIR", os.path.join(data_dir, "analysis"))
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    db.init_db(conn)
    conn.close()
    try:
        yield db_path
    finally:
        shutil.rmtree(data_dir, ignore_errors=True)


# --- the home directory ------------------------------------------------------

@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    """An empty, throwaway `~` on every platform. Returns its path.

    `~` is $HOME on POSIX and %USERPROFILE% on Windows, where Python has ignored
    HOME since 3.8. A test that moved only HOME was isolated on Linux and, on
    Windows, installed its stub skill into the real home. Set both here, once,
    instead of trusting each test to remember the other platform.
    """
    home = tmp_path / "home"
    home.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    return home


#: `~` as it was before any test could move it.
_REAL_HOME = os.path.realpath(os.path.expanduser("~"))

#: Places that may sit inside the home directory and are fair game anyway: the
#: checkout itself (tests/_tmp, caches) and the temp dir, which on Windows is
#: always under it. pytest_configure adds --basetemp.
_WRITABLE = [os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
             os.path.realpath(tempfile.gettempdir())]

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

#: audit event -> which of its arguments are paths it changes.
_WRITE_EVENTS = {
    "os.mkdir": (0,), "os.remove": (0,), "os.rmdir": (0,), "os.truncate": (0,),
    "os.rename": (0, 1), "os.link": (1,), "os.symlink": (1,),
    "shutil.copyfile": (1,), "_winapi.CopyFile2": (1,), "sqlite3.connect": (0,),
}

_home_guard = {"on": False, "writes": []}


def _inside(path, root):
    path, root = os.path.normcase(path), os.path.normcase(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _audit_home_writes(event, args):
    """Refuse a write under the real home directory before it happens."""
    if not _home_guard["on"]:
        return
    if event == "open":
        targets = args[:1] if (args[2] or 0) & _WRITE_FLAGS else ()
    else:
        targets = [args[i] for i in _WRITE_EVENTS.get(event, ())]
    for target in targets:
        if not isinstance(target, (str, bytes, os.PathLike)):
            continue  # an already-open file descriptor
        path = os.path.realpath(os.fsdecode(target))
        if (not _inside(path, _REAL_HOME) or "__pycache__" in path
                or any(_inside(path, ok) for ok in _WRITABLE)):
            continue
        _home_guard["writes"].append(path)
        raise AssertionError(
            "a test tried to write to the real home directory: %s (%s) -- "
            "use the `fake_home` fixture" % (path, event))


sys.addaudithook(_audit_home_writes)


def pytest_configure(config):
    basetemp = config.getoption("basetemp", None)
    if basetemp:
        _WRITABLE.append(os.path.realpath(str(basetemp)))


@pytest.fixture(autouse=True)
def _real_home_is_off_limits():
    """Fail any test that writes under the real `~`, even if it swallowed the error.

    In-process only: a child process is not watched, but it inherits the
    environment, so `fake_home` covers it. Off when `~` is the filesystem root
    (some containers), where every path would count as "inside home".
    """
    _home_guard.update(on=os.path.dirname(_REAL_HOME) != _REAL_HOME, writes=[])
    try:
        yield
    finally:
        _home_guard["on"] = False
    if _home_guard["writes"]:
        pytest.fail("wrote to the real home directory: %s"
                    % ", ".join(sorted(set(_home_guard["writes"]))))


def _opencc_importable() -> bool:
    try:
        import opencc  # noqa: F401  # type: ignore
    except ImportError:
        return False
    return True


@pytest.fixture
def need_opencc():
    """Skip when the optional `zh` extra is absent -- unless CI says it must be there.

    CI runs the suite twice: once without the extra (these tests skip, the
    no-opencc fallback is exercised for real) and once with
    REEL_SCOUT_REQUIRE_OPENCC=1, where a missing opencc is a failure rather
    than a quiet skip -- otherwise the "with zh" job could pass having tested
    nothing.
    """
    if not _opencc_importable():
        if os.environ.get("REEL_SCOUT_REQUIRE_OPENCC") == "1":
            pytest.fail("REEL_SCOUT_REQUIRE_OPENCC=1 but opencc is not importable")
        pytest.skip("optional zh extra (opencc) not installed")


@pytest.fixture
def no_opencc(monkeypatch):
    """Make `import opencc` fail, as on an install without the zh extra."""
    import sys

    from reel_scout import zh_convert

    monkeypatch.setitem(sys.modules, "opencc", None)
    monkeypatch.setattr(zh_convert, "_opencc_cache", {})
