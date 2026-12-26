"""The /scout surface: board storage, the read API, and the write guard."""
from __future__ import annotations

import http.client
import json
import threading

import pytest

from reel_scout import annotate, boards, config, databank, db, marks, shelves
from reel_scout.inspector import make_inspect_server


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.db"))
    c = db.init_db()
    for vid, title in (("v1", "Video by someone"), ("v2", "A real title")):
        c.execute("INSERT INTO videos (id, url, platform, platform_id, title, uploader, duration_sec, status) "
                  "VALUES (?, ?, 'youtube', ?, ?, 'someone', 10, 'analyzed')",
                  (vid, "https://e.x/" + vid, vid, title))
        c.execute("INSERT INTO analyses (video_id, summary, opening_type) VALUES (?, ?, 'visual')",
                  (vid, "This video opens a box. Then it ends."))
        for i, ts in enumerate((0.0, 4.0, 8.0)):
            c.execute("INSERT INTO keyframes (video_id, frame_index, timestamp_sec, file_path) "
                      "VALUES (?, ?, ?, 'x.jpg')", (vid, i, ts))
    c.execute("INSERT INTO transcripts (video_id, text_full) VALUES ('v2', 'Hello Turntable')")
    c.commit()
    yield c
    c.close()


def _slot(video_id="v1", t=0.0, dur=2.0, note=""):
    return {"video_id": video_id, "t_sec": t, "dur_sec": dur, "note": note}


def _new(conn, *slots):
    b = boards.create_board(conn, "")
    for s in slots:
        b = boards.add_slot(conn, b["id"], s)
    return b


def test_reorder_keeps_each_slots_own_words(conn):
    b = _new(conn, _slot(t=0, note="one"), _slot("v2", 4, note="two"))
    out = boards.save_board(conn, b["id"],
                            {"rev": b["rev"], "title": "T", "slots": b["slots"][::-1]})
    assert [(s["video_id"], s["note"]) for s in out["slots"]] == [("v2", "two"), ("v1", "one")]
    assert boards.get_board(conn, b["id"])["title"] == "T"


def test_stale_save_is_refused_and_changes_nothing(conn):
    b = _new(conn, _slot(note="keep me"))
    boards.save_board(conn, b["id"], {"rev": b["rev"], "title": "first", "slots": b["slots"]})
    with pytest.raises(boards.BoardError) as exc:
        boards.save_board(conn, b["id"], {"rev": b["rev"], "title": "second", "slots": []})
    assert exc.value.status == 409
    now = boards.get_board(conn, b["id"])
    assert now["title"] == "first" and now["slots"][0]["note"] == "keep me"


@pytest.mark.parametrize("bad", [
    _slot("nope"), _slot(t=-1), _slot(dur=float("nan")), _slot(dur=10 ** 400), _slot(dur=True),
    _slot(dur=3601), _slot(note="x" * 1001), _slot(note=5), "slot"])
def test_a_bad_slot_refuses_the_whole_save(conn, bad):
    b = _new(conn, _slot(note="keep me"))
    with pytest.raises(boards.BoardError):
        boards.save_board(conn, b["id"], {"rev": b["rev"], "slots": [_slot(), bad]})
    assert [s["note"] for s in boards.get_board(conn, b["id"])["slots"]] == ["keep me"]


def test_still_is_looked_up_by_time_not_by_id(conn):
    """Re-extracting keyframes replaces every id; the board keeps its picture."""
    b = _new(conn, _slot(t=4.0))
    assert b["slots"][0]["keyframe_id"] is not None
    conn.execute("UPDATE keyframes SET id = id + 1000, timestamp_sec = timestamp_sec + 0.1")
    again = boards.get_board(conn, b["id"])["slots"][0]["keyframe_id"]
    assert again == b["slots"][0]["keyframe_id"] + 1000


def test_v25_library_gains_boards_and_keeps_its_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "old.db"))
    with monkeypatch.context() as m:
        m.setattr(db, "_BOARDS_SQL", "")
        m.setattr(db, "_SHELVES_SQL", "")
        c = db.init_db()
    c.execute("UPDATE schema_version SET version = 25")
    c.execute("INSERT INTO videos (id, url, platform, platform_id) "
              "VALUES ('v1', 'https://e.x/1', 'youtube', 'v1')")
    c.commit()
    with pytest.raises(db.sqlite3.OperationalError):
        boards.list_boards(c)
    db.init_db(c)
    assert c.execute("SELECT version FROM schema_version").fetchone()[0] == db.SCHEMA_VERSION
    assert c.execute("SELECT COUNT(*) FROM videos").fetchone()[0] == 1
    assert boards.list_boards(c) == [] and shelves.list_shelves(c) == []
    c.close()


def test_placeholder_title_is_replaced_and_flagged(conn):
    clips = {c["id"]: c for c in databank.list_clips(conn)}
    assert (clips["v1"]["title"], clips["v1"]["title_by_model"]) == ("This video opens a box.", True)
    assert (clips["v2"]["title"], clips["v2"]["title_by_model"]) == ("A real title", False)


def test_find_covers_speech_and_treats_wildcards_literally(conn):
    found = databank.find_words(conn, ["turntable", "%"])
    assert found["turntable"]["said"] == ["v2"]
    assert found["%"] == {"said": [], "seen": []}


def test_cells_without_shots_say_the_length_is_not_measured(conn):
    cells = databank.get_clip(conn, "v1")["cells"]
    assert [(c["start_sec"], c["dur_sec"], c["measured"]) for c in cells] == [
        (0.0, 4.0, False), (4.0, 4.0, False), (8.0, 2.0, False)]


@pytest.fixture
def call(conn):
    srv = make_inspect_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def _call(method, path, body=None, **headers):
        h = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        data = json.dumps(body).encode() if body is not None else None
        h.request(method, path, data, dict({"Content-Type": "application/json"}, **headers))
        r = h.getresponse()
        raw = r.read()
        return r.status, raw
    yield _call
    srv.shutdown()
    srv.server_close()


def test_page_and_font_are_served_and_nothing_else_is(call):
    for path in ("/scout", "/scout/app.js", "/scout/app.css", "/scout/tv-red.webp",
                 "/scout/tv-orange.webp", "/scout/tv-trinitron.webp",
                 "/font/chiron-hei.woff2", "/font/tinos.woff2", "/font/tinos-b.woff2"):
        assert call("GET", path)[0] == 200
    assert call("GET", "/scout/../databank.py")[0] == 404


def test_board_round_trip_over_http(call):
    bid = json.loads(call("POST", "/api/boards", {"title": "x"})[1])["board"]["id"]
    assert call("POST", "/api/boards/%d/add" % bid, _slot())[0] == 200
    assert len(json.loads(call("GET", "/api/boards/%d" % bid)[1])["board"]["slots"]) == 1
    assert call("GET", "/api/boards/999")[0] == 404
    assert call("GET", "/api/boards/%C2%B2")[0] == 404


def test_board_writes_go_through_the_cross_site_guard(call, conn):
    assert call("POST", "/api/boards", {"title": "x"}, Origin="https://evil.example")[0] == 403
    assert call("POST", "/api/boards", {"title": "x"}, Host="evil.example")[0] == 403
    assert boards.list_boards(conn) == []


def _on(conn, shelf_id):
    return shelves.get_shelf(conn, shelf_id)["video_ids"]


def test_existing_groups_are_shelves_and_a_clip_can_be_on_several(conn):
    annotate.set_annotation(conn, "v1", note="why", group="Editing", create_group=True)
    old = shelves.list_shelves(conn)[0]
    assert (old["name"], old["video_ids"]) == ("Editing", ["v1"])
    new = shelves.create_shelf(conn, "Openings", " box ")
    assert new["query"] == "box"
    shelves.add_item(conn, new["id"], "v1")
    shelves.add_item(conn, new["id"], "v1")  # twice is once
    assert _on(conn, old["id"]) == _on(conn, new["id"]) == ["v1"]
    assert {g["name"]: g["video_count"] for g in annotate.list_groups(conn)} == {
        "Editing": 1, "Openings": 1}


def test_taking_a_clip_off_one_shelf_leaves_everything_else(conn):
    annotate.set_annotation(conn, "v1", note="why", group="A", create_group=True)
    a = shelves.list_shelves(conn)[0]["id"]
    b = shelves.create_shelf(conn, "B")["id"]
    shelves.add_item(conn, a, "v1")
    shelves.add_item(conn, b, "v1")
    assert shelves.remove_item(conn, a, "v1")["video_ids"] == []
    assert _on(conn, b) == ["v1"]
    assert annotate.get(conn, "v1")["note"] == "why"


def test_removing_a_shelf_keeps_the_clips(conn):
    s = shelves.create_shelf(conn, "A", "box")["id"]
    shelves.add_item(conn, s, "v1")
    annotate.remove_group(conn, s)
    assert shelves.list_shelves(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM shelf_items").fetchone()[0] == 0
    assert db.get_video(conn, "v1") is not None


def test_shelves_over_http(call):
    sid = json.loads(call("POST", "/api/shelves", {"name": "A"})[1])["shelf"]["id"]
    assert call("POST", "/api/shelves", {"name": "a"})[0] == 409
    assert call("POST", "/api/shelves/%d/add" % sid, {"video_id": "v2"})[0] == 200
    assert call("POST", "/api/shelves/%d/add" % sid, {"video_id": "nope"})[0] == 404
    assert call("POST", "/api/shelves/%d/add" % sid, {"video_id": 5})[0] == 404
    assert call("POST", "/api/shelves/99/add", {"video_id": "v2"})[0] == 404
    assert call("POST", "/api/shelves/%d" % sid, {})[0] == 404
    assert call("POST", "/api/shelves", {"name": "B"}, Origin="https://evil.example")[0] == 403
    got = json.loads(call("GET", "/api/shelves")[1])["shelves"]
    assert [(s["name"], s["video_ids"]) for s in got] == [("A", ["v2"])]


def test_mcp_group_filter_sees_every_shelf(conn):
    from reel_scout.mcp import tools
    annotate.set_annotation(conn, "v1", group="A", create_group=True)
    b = shelves.create_shelf(conn, "B")["id"]
    for v in ("v1", "v2"):
        shelves.add_item(conn, b, v)
    out = json.loads(tools._tool_list_annotations({"group": "B"})["content"][0]["text"])
    assert [r["video_id"] for r in out["annotations"]] == ["v1", "v2"]


def test_a_clip_on_a_board_is_marked_used(conn):
    _new(conn, _slot("v1"))
    assert {c["id"]: c["used"] for c in databank.list_clips(conn)} == {"v1": 1, "v2": 0}

def test_clip_page_carries_everything_the_old_inspector_showed(conn, call):
    segs = [{"start": 0.0, "end": 2.0, "text": "<b>hello</b> there"},
            {"start": 2.0, "end": 4.0, "text": "a < b"}]
    conn.execute("UPDATE transcripts SET segments_json = ? WHERE video_id = 'v2'", (json.dumps(segs),))
    conn.execute("INSERT INTO shots (video_id, idx, start_sec, end_sec) VALUES ('v1', 0, 0, 5)")
    conn.execute("UPDATE analyses SET full_json = ? WHERE video_id = 'v1'",
                 (json.dumps({"hook": {"opening_type": "visual"}}),))
    marks.add(conn, "v1", 1.5, "cut here", "why")
    conn.commit()
    clip = json.loads(call("GET", "/api/clips/v2")[1])["clip"]
    # Styling goes, a real less-than stays.
    assert [(s["text"], s["end"]) for s in clip["segments"]] == [("hello there", 2.0), ("a < b", 4.0)]
    how = json.loads(call("GET", "/api/clips/v1")[1])["clip"]["how"]
    assert [(s["start"], s["end"], s["family"], s["size"]) for s in how["shots"]] == [(0, 5, "none", "")]
    assert [(m["t"], m["label"], m["note"]) for m in how["marks"]] == [(1.5, "cut here", "why")]
    assert ["開場方式", "畫面"] in how["facts"]
    assert how["score"] is None and clip["post"] is None
    # The old page still works and points here.
    page = call("GET", "/inspect/v2")[1].decode()
    assert "/scout#/v/v2" in page and "&lt;b&gt;" not in page


def test_a_title_taken_from_the_summary_reads_as_a_title():
    def title(summary):
        return databank._display_title("Video by someone", summary)[0]

    assert title("這段影片講述了南希的故事，她是花店的老闆。後面還有。") == "南希的故事，她是花店的老闆。"
    assert title("This video discusses how sound works. More.") == "How sound works."
    # Nothing we recognise to strip: the sentence stays whole, never headless.
    assert title("這段影片展示和解釋剪接。") == "這段影片展示和解釋剪接。"
    assert title("The video by Ann features a logo.") == "The video by Ann features a logo."
    assert databank._display_title("這段影片講述了我", "x") == ("這段影片講述了我", False)


def test_the_front_page_is_the_new_one_only_for_chinese_browsers(call):
    assert call("GET", "/", **{"Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"})[0] == 302
    assert call("GET", "/", **{"Accept-Language": "en-US,en;q=0.9"})[0] == 200
    assert call("GET", "/")[0] == 200
    # the bilingual list stays reachable whatever the browser speaks
    assert call("GET", "/inspect", **{"Accept-Language": "zh-TW"})[0] == 200
