"""A link that appears twice in a queue is analyzed once.

`batch_items` is keyed (batch_id, url), so the second copy raised IntegrityError
while the batch was being created: a hand-kept list with one repeated line ran
none of its links.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from reel_scout import cli
from reel_scout.analyze import pipeline
from reel_scout.mcp import tools

A = "https://www.instagram.com/reel/AAAAAAAAAAA/"
B = "https://www.instagram.com/reel/BBBBBBBBBBB/"


@pytest.fixture
def analyzed(temp_db, monkeypatch):
    seen = []

    def fake(conn, url, options):
        seen.append(url)
        return None

    monkeypatch.setattr(pipeline, "_process_single", fake)
    return seen


def _items(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return (conn.execute("SELECT total_urls FROM batches").fetchall(),
                conn.execute("SELECT url, status FROM batch_items ORDER BY rowid").fetchall())
    finally:
        conn.close()


def test_a_repeated_line_in_a_queue_file(analyzed, temp_db, tmp_path, capsys):
    queue = tmp_path / "queue.txt"
    queue.write_text("%s\n%s\n%s\n" % (B, A, B), encoding="utf-8")
    cli.main(["analyze", "--file", str(queue)])

    assert analyzed == [B, A], "each link once, in the order it was listed"
    assert _items(temp_db) == ([(2,)], [(B, "done"), (A, "done")])
    assert "1 repeated" in capsys.readouterr().out


def test_two_spellings_of_one_local_file(analyzed, temp_db, tmp_path, monkeypatch):
    """Local paths are made absolute first, so they can become equal on the way in."""
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    assert pipeline.run(["clip.mp4", str(clip)]) == 0
    assert len(analyzed) == 1


def test_the_mcp_tool(analyzed, temp_db):
    result = tools._tool_analyze({"urls": [B, A, B]})
    assert analyzed == [B, A]
    assert [i["url"] for i in json.loads(result["content"][0]["text"])["items"]] == [B, A]
