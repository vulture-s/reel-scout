"""YT_COOKIES_FILE must reach every yt-dlp call the YouTube crawler makes.

2026-12-20: five Shorts failed with "Sign in to confirm you're not a bot"
and the YouTube crawler had no way to pass cookies (only Instagram read
IG_COOKIES_FILE). Re-run with a jar, all five succeeded.
"""
from __future__ import annotations

import os

import pytest

from reel_scout import config
from reel_scout.crawl import youtube
from reel_scout.crawl.youtube import YouTubeCrawler

from tests.test_crawl_youtube import URL, _NoWait, _Recorder


@pytest.fixture
def no_rate_limit(monkeypatch):
    monkeypatch.setattr(youtube, "get_limiter", lambda platform: _NoWait())


@pytest.fixture
def no_yt_cookies(monkeypatch):
    monkeypatch.delenv("YT_COOKIES_FILE", raising=False)
    monkeypatch.setattr(config, "YT_COOKIES_FILE", "")


def _ytdlp_calls(rec):
    return [c for c in rec.calls if not any("ffprobe" in str(p) for p in c)]


def _cookie_value(cmd):
    cmd = list(cmd)
    return cmd[cmd.index("--cookies") + 1] if "--cookies" in cmd else None


def test_every_download_call_carries_a_private_cookie_copy(
        tmp_path, monkeypatch, no_rate_limit, no_yt_cookies):
    jar = tmp_path / "yt_cookies.txt"
    jar.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setenv("YT_COOKIES_FILE", str(jar))
    rec = _Recorder(str(tmp_path))
    monkeypatch.setattr(youtube.subprocess, "run", rec)

    YouTubeCrawler().download(URL, output_dir=str(tmp_path))

    calls = _ytdlp_calls(rec)
    assert len(calls) >= 3  # metadata, media, subtitles
    values = [_cookie_value(c) for c in calls]
    assert all(values), "a yt-dlp call went out without --cookies: %r" % calls
    # Never the user's own file: yt-dlp rewrites --cookies in place on exit.
    assert str(jar) not in values
    # One throwaway copy per invocation, not one shared copy.
    assert len(set(values)) == len(values)


def test_browse_carries_cookies(tmp_path, monkeypatch, no_yt_cookies):
    jar = tmp_path / "yt_cookies.txt"
    jar.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setenv("YT_COOKIES_FILE", str(jar))
    rec = _Recorder(str(tmp_path))
    monkeypatch.setattr(youtube.subprocess, "run", rec)

    YouTubeCrawler().browse("https://www.youtube.com/@someone/shorts", limit=1)

    assert _cookie_value(rec.calls[0])


def test_unset_sends_no_cookies(tmp_path, monkeypatch, no_rate_limit, no_yt_cookies):
    rec = _Recorder(str(tmp_path))
    monkeypatch.setattr(youtube.subprocess, "run", rec)

    YouTubeCrawler().download(URL, output_dir=str(tmp_path))

    assert not any("--cookies" in c for c in _ytdlp_calls(rec))


def test_missing_file_warns_and_fetches_without_cookies(
        tmp_path, monkeypatch, capsys, no_rate_limit, no_yt_cookies):
    monkeypatch.setenv("YT_COOKIES_FILE", str(tmp_path / "nope.txt"))
    rec = _Recorder(str(tmp_path))
    monkeypatch.setattr(youtube.subprocess, "run", rec)

    YouTubeCrawler().download(URL, output_dir=str(tmp_path))

    assert not any("--cookies" in c for c in _ytdlp_calls(rec))
    assert "YT_COOKIES_FILE does not exist" in capsys.readouterr().err


def test_ig_jar_is_never_sent_to_youtube(tmp_path, monkeypatch, no_rate_limit, no_yt_cookies):
    jar = tmp_path / "ig.txt"
    jar.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setenv("IG_COOKIES_FILE", str(jar))
    rec = _Recorder(str(tmp_path))
    monkeypatch.setattr(youtube.subprocess, "run", rec)

    YouTubeCrawler().download(URL, output_dir=str(tmp_path))

    assert not any("--cookies" in c for c in _ytdlp_calls(rec))


def test_config_show_lists_yt_cookies(monkeypatch, no_yt_cookies):
    monkeypatch.setenv("YT_COOKIES_FILE", os.path.join("~", "yt.txt"))
    assert config.yt_cookies_file() == os.path.expanduser(os.path.join("~", "yt.txt"))
