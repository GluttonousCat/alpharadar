# -*- encoding: utf-8 -*-
"""tools/zsxq/downloader unit tests: temporary SQLite and download directory, no network"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.zsxq import downloader
from tools.zsxq.anti_detect import AntiDetectManager
from tools.zsxq.downloader import FileDownloader


@pytest.fixture
def downloader_(tmp_path, monkeypatch):
    # Built-in settings only: what config.yaml happens to say must not reach these tests
    monkeypatch.setattr("core.config.get_config",
                        lambda: SimpleNamespace(get=lambda key, default=None: default))
    instance = FileDownloader("cookie", "1", db_path=str(tmp_path / "files.db"),
                              download_dir=str(tmp_path / "downloads"))
    yield instance
    instance.close()


def _write(path, size):
    with open(path, "wb") as f:
        f.write(b"x" * size)
    return path


def test_same_name_file_of_another_size_gets_its_own_copy(downloader_):
    # The sanitizer drops the colon, so both names map to the same file name.
    first = _write(os.path.join(downloader_.download_dir, "高盛-英伟达目标价.pdf"), 100)
    assert downloader_._local_path(1, "高盛-英伟达：目标价.pdf", 100) == first
    other = downloader_._local_path(2, "高盛-英伟达目标价.pdf", 200)
    assert other == os.path.join(downloader_.download_dir, "2_高盛-英伟达目标价.pdf")
    assert not os.path.exists(other) and os.path.getsize(first) == 100


def test_failed_download_waits_longer_after_each_failure(downloader_):
    db = downloader_.db
    db.add_file(1, None, "a.pdf", 10)
    db.add_file(2, None, "b.pdf", 10)
    db.commit()
    db.update_status(1, "failed")
    db.update_status(2, "failed")
    assert db.get_stats() == {"files": 2, "pending": 0, "completed": 0, "failed": 2}
    assert db.count_by_status("failed") == 2
    assert db.get_retry_files() == []          # just failed: wait at least an hour
    db.cursor.execute("UPDATE files SET download_time = datetime('now', '-2 hours') WHERE file_id = 1")
    db.cursor.execute("UPDATE files SET download_time = datetime('now', '-13 hours'), fail_count = 2 "
                      "WHERE file_id = 2")
    db.commit()
    assert [row[0] for row in db.get_retry_files()] == [2, 1]     # longest-waiting first
    db.cursor.execute("UPDATE files SET fail_count = 9 WHERE file_id = 1")
    db.commit()
    assert [row[0] for row in db.get_retry_files()] == [2]        # the ninth failure waits the capped week


def test_file_store_lists_what_one_day_added_newest_first(downloader_):
    db = downloader_.db
    db.add_file(1, None, "a.pdf", 10, create_time="2026-11-30T08:00:00+08:00")
    db.add_file(2, None, "b.pdf", 2048, create_time="2026-11-30T09:00:00+08:00")
    db.add_file(3, None, "c.pdf", 5, create_time="2026-11-29T09:00:00+08:00")
    db.commit()
    added = db.get_files_added_on("2026-11-30")
    assert [(row["file_id"], row["name"], row["size"]) for row in added] == [(2, "b.pdf", 2048), (1, "a.pdf", 10)]


def test_retry_downloads_what_is_due_and_records_its_own_path(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(7, None, "a.pdf", 3)
    db.commit()
    db.update_status(7, "failed")
    db.cursor.execute("UPDATE files SET download_time = datetime('now', '-2 hours') WHERE file_id = 7")
    db.commit()
    monkeypatch.setattr(downloader_, "download_file", lambda info: None)
    assert downloader_.download_retry(limit=3) == {"total": 1, "success": 1, "failed": 0}
    row = db.get_file_by_id(7)
    assert (row["download_status"], row["local_path"]) == (
        "completed", os.path.join(downloader_.download_dir, "a.pdf"))
    assert downloader_.download_retry(limit=3) == {"total": 0, "success": 0, "failed": 0}


def test_failed_retry_stays_on_record_with_its_reason(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(8, None, "b.pdf", 4)
    db.commit()
    db.update_status(8, "failed", error="HTTP 503")
    db.cursor.execute("UPDATE files SET download_time = datetime('now', '-2 hours') WHERE file_id = 8")
    db.commit()
    monkeypatch.setattr(downloader_, "download_file", lambda info: "file_id=8 b.pdf HTTP 404")
    assert downloader_.download_retry(limit=3) == {"total": 1, "success": 0, "failed": 1}
    row = db.get_file_by_id(8)
    assert (row["download_status"], row["fail_count"], row["last_error"]) == ("failed", 2, "file_id=8 b.pdf HTTP 404")


def test_replaced_download_is_requested_again_without_touching_its_replacement(downloader_):
    db = downloader_.db
    db.add_file(1, None, "a.pdf", 10)
    db.add_file(2, None, "a.pdf", 20)
    db.add_file(3, None, "b.pdf", 5)
    db.commit()
    shared = _write(os.path.join(downloader_.download_dir, "a.pdf"), 20)     # file 2 replaced file 1
    own = _write(os.path.join(downloader_.download_dir, "3_b.pdf"), 5)
    db.update_status(1, "completed", shared)
    db.update_status(2, "completed", shared)
    db.update_status(3, "completed", own)
    assert downloader_.requeue_replaced() == 1
    assert (db.get_file_by_id(1)["download_status"], db.get_file_by_id(1)["last_error"]) == (
        "failed", "文件被同名下载替换，重新下载")
    assert db.get_file_by_id(2)["download_status"] == "completed"
    assert db.get_file_by_id(3)["download_status"] == "completed"
    assert downloader_.requeue_replaced() == 0


def test_failed_download_logs_its_reason(downloader_, monkeypatch):
    logger = Mock()
    monkeypatch.setattr(downloader, "logger", logger)
    monkeypatch.setattr(downloader_, "get_download_url", lambda file_id: "https://example.invalid/file")
    monkeypatch.setattr(downloader_, "session", SimpleNamespace(get=lambda *args, **kwargs: SimpleNamespace(status_code=404)))
    reason = downloader_.download_file({"file": {"id": 5, "name": "a.pdf", "size": 10}})
    assert reason == "file_id=5 a.pdf HTTP 404"
    assert logger.warning.call_args.args[0] == f"下载失败: {reason}"


def test_database_from_before_the_failure_columns_gets_them(tmp_path):
    from storage.sqlite.files import FilesDatabase

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE files (file_id INTEGER PRIMARY KEY, topic_id INTEGER, name TEXT, size INTEGER, "
                 "hash TEXT, download_count INTEGER DEFAULT 0, create_time TEXT, "
                 "download_status TEXT DEFAULT 'pending', local_path TEXT, download_time TIMESTAMP, "
                 "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    conn.commit()
    conn.close()
    db = FilesDatabase(str(path))
    db.add_file(1, None, "a.pdf", 10)
    db.commit()
    db.update_status(1, "failed", error="HTTP 404")
    assert (db.get_file_by_id(1)["fail_count"], db.get_file_by_id(1)["last_error"]) == (1, "HTTP 404")


def test_progress_reaches_the_tools_log_instead_of_print(downloader_, monkeypatch, capsys):
    """The monitor page reads the bucket logs; print only reached the stdout capture."""
    seen = Mock()
    monkeypatch.setattr(downloader, "logger", seen)
    callback = Mock()

    downloader_.log_callback = callback
    downloader_.log("📥 话题附件: 研报.pdf")
    seen.info.assert_called_once_with("📥 话题附件: 研报.pdf")
    callback.assert_called_once_with("📥 话题附件: 研报.pdf")
    assert capsys.readouterr().out == ""


def _page(*rows, index=None):
    """One page of the group's file list: a (file_id, create_time) pair per file."""
    return {"succeeded": True, "resp_data": {"index": index, "files": [
        {"file": {"file_id": file_id, "name": f"{file_id}.pdf", "size": 10, "create_time": created}}
        for file_id, created in rows]}}


def _serve(monkeypatch, downloader_, pages):
    """Answer each page request from ``pages`` by the cursor asked for; returns the cursors."""
    asked = []

    def fetch(count=20, index=None, sort="by_create_time"):
        asked.append(index)
        return pages.get(index)

    monkeypatch.setattr(downloader_, "fetch_file_list", fetch)
    monkeypatch.setattr(downloader.time, "sleep", lambda seconds: None)
    return asked


def test_the_list_is_read_back_to_the_files_listed_before_and_no_further(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(1, None, "stored.pdf", 10, create_time="2026-11-26T19:19:51.772+0800")
    db.commit()
    asked = _serve(monkeypatch, downloader_, {
        None: _page((11, "2026-12-06T10:00:00.000+0800"), (10, "2026-12-06T09:00:00.000+0800"), index="p2"),
        "p2": _page((9, "2026-12-05T09:00:00.000+0800"), (1, "2026-11-26T19:19:51.772+0800"), index="p3"),
        "p3": _page((0, "2026-11-01T00:00:00.000+0800")),      # older than what was listed before: never read
    })
    listed = downloader_.collect_files(max_pages=10)
    assert asked == [None, "p2"]
    assert listed["done"] and listed["total"] == 4 and listed["unknown"] == 3
    assert [row[0] for row in db.cursor.execute("SELECT file_id FROM files ORDER BY file_id")] == [1, 9, 10, 11]


def test_a_list_stopped_by_its_page_budget_is_continued_where_it_stopped(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(9, None, "stored.pdf", 10, create_time="2026-12-05T09:00:00.000+0800")
    db.commit()
    asked = _serve(monkeypatch, downloader_, {
        None: _page((3, "2026-12-06T10:00:00.000+0800"), (2, "2026-12-06T09:00:00.000+0800"), index="p2"),
        "p2": _page((1, "2026-12-06T08:00:00.000+0800"), (9, "2026-12-05T09:00:00.000+0800")),
    })
    first = downloader_.collect_files(max_pages=1)
    assert asked == [None] and not first["done"]
    assert first["walk"] == {"frontier": "2026-12-05T09:00:00.000+0800", "index": "p2", "first": 3, "fails": 0}
    second = downloader_.collect_files(max_pages=1, walk=first["walk"])
    assert asked == [None, "p2"] and second["done"] and second["unknown"] == 1


def test_a_walk_whose_pages_keep_failing_starts_again_at_the_newest_one(downloader_, monkeypatch):
    """The place the list stopped may have gone stale. It is left for the newest page, but
    the walk still ends where it began, so what lies behind is not passed over."""
    frontier = "2026-11-26T19:19:51.772+0800"
    _serve(monkeypatch, downloader_, {})
    walk = {"frontier": frontier, "index": "p40", "first": 400, "fails": 0}
    outcomes = []
    for _ in range(3):
        outcomes.append(downloader_.collect_files(max_pages=1, walk=walk))
        walk = outcomes[-1]["walk"]
    assert [outcome["walk"]["fails"] for outcome in outcomes] == [1, 2, 0]
    assert outcomes[-1]["walk"] == {"frontier": frontier, "index": None, "first": None,
                                    "fails": 0, "restarts": 1}
    assert not any(outcome["done"] for outcome in outcomes)


def test_a_walk_sent_back_twice_without_getting_through_is_given_up(downloader_, monkeypatch):
    """Asking for the same unreadable page over and over is the one thing the account
    must be spared; the part that was not reached is put on record instead."""
    frontier = "2026-11-26T19:19:51.772+0800"

    def failing(walk):
        for _ in range(3):
            outcome = downloader_.collect_files(max_pages=1, walk=walk)
            walk = outcome["walk"]
        return outcome, walk

    _serve(monkeypatch, downloader_, {})
    first, walk = failing({"frontier": frontier, "index": "p9", "first": 9, "fails": 0})
    assert not first["done"] and walk["index"] is None                 # sent back to the newest page
    _serve(monkeypatch, downloader_, {None: _page((5, "2026-12-06T10:00:00.000+0800"), index="p2")})
    served = downloader_.collect_files(max_pages=1, walk=walk)
    assert not served["done"] and served["walk"]["index"] == "p2"     # read again from the newest page
    asked = _serve(monkeypatch, downloader_, {})
    second, _ = failing(served["walk"])
    assert second["done"] and second["error"] == "文件清单无法翻页, 回补中止"
    assert second["unfilled"] == frontier and len(asked) == 3         # then no page is asked for again


def test_a_list_failing_from_the_newest_page_is_tried_again_a_round_at_a_time(downloader_, monkeypatch):
    """A list that cannot be read at all is an outage, not a stale place: it is left for
    the next round and never given up on."""
    walk = {"frontier": "2026-11-26T19:19:51.772+0800", "index": None, "first": None, "fails": 2}
    asked = _serve(monkeypatch, downloader_, {})
    for _ in range(4):
        outcome = downloader_.collect_files(max_pages=1, walk=walk)
        walk = outcome["walk"]
        assert not outcome["done"] and "unfilled" not in outcome
    assert len(asked) == 4 and walk == {"frontier": "2026-11-26T19:19:51.772+0800", "index": None,
                                        "first": None, "fails": 0}


def test_a_list_that_serves_the_same_page_again_is_left_alone(downloader_, monkeypatch):
    asked = _serve(monkeypatch, downloader_, {
        None: _page((5, "2026-12-06T10:00:00.000+0800"), index="p2"),
        "p2": _page((5, "2026-12-06T10:00:00.000+0800"), index="p3"),
    })
    first = downloader_.collect_files(max_pages=1)
    second = downloader_.collect_files(max_pages=1, walk=first["walk"])
    assert asked == [None, "p2"] and second["done"]


def test_an_answer_from_the_api_is_final_and_is_not_asked_for_again(downloader_, monkeypatch):
    asked = []

    def get(url, **kwargs):
        asked.append(url)
        return SimpleNamespace(status_code=200, json=lambda: {"succeeded": False, "error": "没有找到文件"})

    monkeypatch.setattr(downloader_, "session", SimpleNamespace(get=get))
    monkeypatch.setattr(downloader.time, "sleep", lambda seconds: None)
    assert downloader_.get_download_url(8) is None
    assert len(asked) == 1 and downloader_.last_refusal == "接口返回 没有找到文件"


def test_a_failing_server_is_asked_again(downloader_, monkeypatch):
    asked = []

    def get(url, **kwargs):
        asked.append(url)
        return SimpleNamespace(status_code=503, json=lambda: {})

    monkeypatch.setattr(downloader_, "session", SimpleNamespace(get=get))
    monkeypatch.setattr(downloader.time, "sleep", lambda seconds: None)
    assert downloader_.get_download_url(8) is None
    assert len(asked) == 3 and downloader_.last_refusal is None


def test_a_file_the_api_would_not_serve_is_counted_as_refused(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(8, None, "b.pdf", 4)
    db.commit()

    def get_download_url(file_id):
        downloader_.last_refusal = "接口返回 没有找到文件"
        return None

    monkeypatch.setattr(downloader_, "get_download_url", get_download_url)
    stats = downloader_.download_pending(max_files=1)
    assert stats == {"total": 1, "success": 0, "failed": 1, "refused": 1}
    assert "没有找到文件" in db.get_file_by_id(8)["last_error"]
    assert db.get_file_by_id(8)["download_status"] == "failed"      # waits with the other failures


def test_an_inner_error_is_not_held_against_the_file(downloader_, monkeypatch):
    """内部错误 comes at random, one ask in five, whatever the file: the next ask gets an
    address four times in five, so the file is asked for again first in the next round."""
    db = downloader_.db
    db.add_file(8, None, "b.pdf", 4, create_time="2026-12-25T10:00:00+08:00")
    db.commit()
    asked = []

    def download_file(info):
        asked.append(info["file"]["id"])
        if len(asked) == 1:
            downloader_.last_refusal, downloader_.transient = "接口返回 内部错误", True
            return "file_id=8 b.pdf 无法获取下载链接: 接口返回 内部错误"
        return None

    monkeypatch.setattr(downloader_, "download_file", download_file)
    assert downloader_.download_pending(max_files=1) == {"total": 1, "success": 0, "failed": 1, "refused": 1}
    row = db.get_file_by_id(8)
    assert (row["download_status"], row["fail_count"], row["reask_count"]) == ("pending", 0, 1)
    assert "内部错误" in row["last_error"]
    db.add_file(9, None, "c.pdf", 5, create_time="2026-12-25T11:00:00+08:00")     # newer, arrived since
    db.commit()
    assert downloader_.download_pending(max_files=1) == {"total": 1, "success": 1, "failed": 0}
    assert asked == [8, 8] and db.get_file_by_id(8)["download_status"] == "completed"
    assert db.get_file_by_id(9)["download_status"] == "pending"


def test_a_file_is_asked_again_at_most_twice_a_day(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(8, None, "b.pdf", 4)
    db.commit()

    def refused(info):
        downloader_.last_refusal, downloader_.transient = "接口返回 内部错误", True
        return f"file_id={info['file']['id']} b.pdf 无法获取下载链接: 接口返回 内部错误"

    monkeypatch.setattr(downloader_, "download_file", refused)
    for count in (1, 2):
        assert downloader_.download_pending(max_files=1)["failed"] == 1
        row = db.get_file_by_id(8)
        assert (row["download_status"], row["reask_count"]) == ("pending", count)
    assert downloader_.download_pending(max_files=1)["failed"] == 1
    row = db.get_file_by_id(8)
    assert (row["download_status"], row["fail_count"], row["reask_count"]) == ("failed", 1, 2)
    assert db.get_retry_files() == []                         # an hour at least, like any failure
    assert downloader_.download_pending(max_files=1) == {"total": 0, "success": 0, "failed": 0}


def test_an_old_failure_answered_inner_error_is_asked_again_before_its_next_wait(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(7, None, "a.pdf", 3)
    db.commit()
    db.update_status(7, "failed", error="HTTP 503")
    db.cursor.execute("UPDATE files SET download_time = datetime('now', '-2 hours') WHERE file_id = 7")
    db.commit()

    def refused(info):
        downloader_.last_refusal, downloader_.transient = "接口返回 内部错误", True
        return "file_id=7 a.pdf 无法获取下载链接: 接口返回 内部错误"

    monkeypatch.setattr(downloader_, "download_file", refused)
    assert downloader_.download_retry(limit=3) == {"total": 1, "success": 0, "failed": 1, "refused": 1}
    assert db.get_file_by_id(7)["download_status"] == "pending"
    monkeypatch.setattr(downloader_, "download_file", lambda info: None)
    assert downloader_.download_pending(max_files=1) == {"total": 1, "success": 1, "failed": 0}


def test_the_asks_again_are_counted_by_day_and_put_the_file_first(downloader_):
    db = downloader_.db
    db.add_file(8, None, "b.pdf", 4, create_time="2026-12-25T10:00:00+08:00")
    db.add_file(9, None, "c.pdf", 5, create_time="2026-12-25T11:00:00+08:00")
    db.commit()
    assert db.set_ask_again(8, "2026-12-25", "内部错误", 2) and db.set_ask_again(8, "2026-12-25", "内部错误", 2)
    assert not db.set_ask_again(8, "2026-12-25", "内部错误", 2)             # had them both that day
    assert [row[0] for row in db.get_pending_files(limit=5, day="2026-12-25")] == [8, 9]
    assert db.set_ask_again(8, "2026-12-26", "内部错误", 2)                 # a new day
    assert [row[0] for row in db.get_pending_files(limit=5, day="2026-12-26")] == [8, 9]
    assert [row[0] for row in db.get_pending_files(limit=5, day="2026-12-25")] == [9, 8]
    assert [row[0] for row in db.get_pending_files(limit=5)] == [9, 8]
    assert (db.get_file_by_id(8)["reask_day"], db.get_file_by_id(8)["reask_count"]) == ("2026-12-26", 1)


def test_the_api_s_inner_error_is_told_from_its_other_answers(downloader_, monkeypatch):
    def answering(error):
        return SimpleNamespace(get=lambda url, **kwargs: SimpleNamespace(
            status_code=200, json=lambda: {"succeeded": False, "error": error}))

    monkeypatch.setattr(downloader_, "session", answering("内部错误"))
    assert downloader_.get_download_url(8) is None and downloader_.transient
    monkeypatch.setattr(downloader_, "session", answering("没有找到文件"))
    assert downloader_.get_download_url(8) is None and not downloader_.transient
    assert downloader_.last_refusal == "接口返回 没有找到文件"


def test_database_from_before_the_ask_again_columns_gets_them(tmp_path):
    from storage.sqlite.files import FilesDatabase

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE files (file_id INTEGER PRIMARY KEY, topic_id INTEGER, name TEXT, size INTEGER, "
                 "hash TEXT, download_count INTEGER DEFAULT 0, create_time TEXT, "
                 "download_status TEXT DEFAULT 'pending', local_path TEXT, download_time TIMESTAMP, "
                 "fail_count INTEGER DEFAULT 0, last_error TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    conn.commit()
    conn.close()
    db = FilesDatabase(str(path))
    db.add_file(1, None, "a.pdf", 10)
    db.commit()
    assert db.set_ask_again(1, "2026-12-25", "接口返回 内部错误", 2)
    assert [row[0] for row in db.get_pending_files(day="2026-12-25")] == [1]


def test_the_session_names_the_browser_even_where_no_headers_are_passed(downloader_):
    """A file download passes no headers of its own and used to announce python-requests."""
    assert downloader_.session.headers["User-Agent"] == AntiDetectManager.USER_AGENT
    assert downloader_.session.headers["Referer"] == "https://wx.zsxq.com/"


def test_files_listed_before_a_date_are_left_alone(downloader_):
    db = downloader_.db
    db.add_file(1, None, "september.pdf", 10, create_time="2026-09-20T10:00:00.000+0800")
    db.add_file(2, None, "october.pdf", 10, create_time="2026-10-02T10:00:00.000+0800")
    db.add_file(3, None, "september-failure.pdf", 10, create_time="2026-09-21T10:00:00.000+0800")
    db.commit()
    db.update_status(3, "failed")
    db.cursor.execute("UPDATE files SET download_time = datetime('now', '-2 days') WHERE file_id = 3")
    db.commit()
    assert [row[0] for row in db.get_pending_files(limit=5)] == [2, 1]
    assert [row[0] for row in db.get_retry_files()] == [3]
    since = "2026-10-01T00:00:00.000+0800"
    assert [row[0] for row in db.get_pending_files(limit=5, since=since)] == [2]
    assert db.get_retry_files(since=since) == []             # an old failure is not asked for either


def test_the_downloader_keeps_to_the_date_it_is_configured_with(tmp_path, monkeypatch):
    settings = {"zsxq.download_since": "2026-10-01T00:00:00.000+0800"}
    monkeypatch.setattr("core.config.get_config",
                        lambda: SimpleNamespace(get=lambda key, default=None: settings.get(key, default)))
    held = FileDownloader("cookie", "1", db_path=str(tmp_path / "files.db"),
                          download_dir=str(tmp_path / "downloads"))
    try:
        db = held.db
        db.add_file(1, None, "september.pdf", 10, create_time="2026-09-20T10:00:00.000+0800")
        db.add_file(2, None, "october.pdf", 10, create_time="2026-10-02T10:00:00.000+0800")
        db.add_file(3, None, "september-failure.pdf", 10, create_time="2026-09-21T10:00:00.000+0800")
        db.commit()
        db.update_status(3, "failed")
        db.cursor.execute("UPDATE files SET download_time = datetime('now', '-2 days') WHERE file_id = 3")
        db.commit()
        monkeypatch.setattr(held, "download_file", lambda info: None)
        assert held.download_retry() == {"total": 0, "success": 0, "failed": 0}
        assert held.download_pending(max_files=5) == {"total": 1, "success": 1, "failed": 0}
        assert (db.get_file_by_id(1)["download_status"], db.get_file_by_id(3)["download_status"]) == (
            "pending", "failed")
    finally:
        held.close()


def test_the_download_of_a_day_is_counted_by_when_it_ended(downloader_):
    db = downloader_.db
    assert db.add_file(1, None, "a.pdf", 10) and not db.add_file(1, None, "a.pdf", 10)
    db.commit()
    db.update_status(1, "completed", "somewhere/a.pdf")
    db.cursor.execute("UPDATE files SET download_time = datetime('now', '-1 day') WHERE file_id = 1")
    db.commit()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    assert db.downloaded_since(now) == 0
    assert db.downloaded_since(now - timedelta(hours=25)) == 1


def _shorten(path, apply=False):
    """Stand-in for taking the marks off: what is left of the file is shorter than it was."""
    with open(path, "r+b") as f:
        f.truncate(60)
    return {"pages": 1, "changed": 2, "advertisement": 1, "name": 1, "diagonal": 0, "wording": 0}


def test_a_cleaned_download_is_still_known_for_its_file(downloader_, monkeypatch):
    db = downloader_.db
    db.add_file(1, None, "a.pdf", 100)
    db.add_file(2, None, "a.pdf", 100)            # the same file listed a second time
    db.commit()
    original = downloader_.download_file

    def download(info):
        _write(downloader_._local_path(1, "a.pdf", 100), 100)
        return None

    monkeypatch.setattr(downloader_, "download_file", download)
    monkeypatch.setattr(downloader, "clean_pdf", _shorten)
    assert downloader_.download_pending(max_files=1) == {"total": 1, "success": 1, "failed": 0}
    path = db.get_file_by_id(1)["local_path"]
    assert (db.get_file_by_id(1)["size"], db.get_file_by_id(1)["local_size"]) == (100, 60)
    assert downloader_.requeue_replaced() == 0    # shorter on disk, but not another file under the name
    monkeypatch.setattr(downloader_, "download_file", original)
    monkeypatch.setattr(downloader_, "get_download_url", lambda file_id: pytest.fail("asked for a file it has"))
    assert downloader_.download_pending(max_files=1) == {"total": 1, "success": 1, "failed": 0}
    assert (db.get_file_by_id(2)["local_path"], db.get_file_by_id(2)["local_size"]) == (path, 60)
    assert downloader_._local_path(3, "a.pdf", 200).endswith("3_a.pdf")     # another file of that name


def test_another_file_under_the_name_is_still_seen_after_a_cleaned_download(downloader_):
    db = downloader_.db
    db.add_file(1, None, "a.pdf", 100)
    db.commit()
    path = _write(downloader_._local_path(1, "a.pdf", 100), 100)
    _shorten(path)
    db.update_status(1, "completed", path, local_size=downloader_._rewritten(path, 100))
    assert db.get_file_by_id(1)["local_size"] == 60 and downloader_.requeue_replaced() == 0
    _write(path, 80)                              # a same-name download wrote over it
    assert downloader_.requeue_replaced() == 1


def test_cleaning_is_for_pdfs_and_keeps_the_download_when_it_cannot_be_done(downloader_, monkeypatch):
    pdf = _write(os.path.join(downloader_.download_dir, "a.pdf"), 30)
    docx = _write(os.path.join(downloader_.download_dir, "a.docx"), 30)
    asked = []

    def clean(path, apply=False):
        asked.append(path)
        raise ValueError("not a PDF")

    monkeypatch.setattr(downloader, "clean_pdf", clean)
    downloader_._clean(docx)
    downloader_._clean(pdf)
    assert asked == [pdf] and os.path.getsize(pdf) == 30


def test_the_file_as_it_was_downloaded_is_kept_beside_the_cleaned_one(downloader_, monkeypatch):
    pdf = _write(os.path.join(downloader_.download_dir, "a.pdf"), 100)
    monkeypatch.setattr(downloader, "clean_pdf", _shorten)
    downloader_._clean(pdf)
    kept = os.path.join(downloader_.originals_dir, "a.pdf")
    assert os.path.getsize(pdf) == 60 and os.path.getsize(kept) == 100      # the cleaned one to download, the original beside


def test_no_original_is_kept_for_a_file_nothing_was_taken_off_of_and_the_file_is_cleaned_when_it_cannot_be_kept(downloader_, monkeypatch):
    plain = _write(os.path.join(downloader_.download_dir, "b.pdf"), 100)
    monkeypatch.setattr(downloader, "clean_pdf", lambda path, apply=False: {"changed": 0})
    downloader_._clean(plain)
    assert os.listdir(downloader_.originals_dir) == []                     # nothing was done to it: it is the original
    marked = _write(os.path.join(downloader_.download_dir, "c.pdf"), 100)
    monkeypatch.setattr(downloader, "clean_pdf", _shorten)

    def no_room(one, other):
        raise OSError("disk full")

    monkeypatch.setattr(downloader.shutil, "copy2", no_room)
    downloader_._clean(marked)
    assert os.path.getsize(marked) == 60                                   # cleaned all the same: nobody is to see the marks


def test_a_download_that_carried_marks_is_said_by_kind_and_one_that_carried_none_is_not(downloader_, monkeypatch):
    pdf = _write(os.path.join(downloader_.download_dir, "a.pdf"), 30)
    plain = _write(os.path.join(downloader_.download_dir, "b.pdf"), 30)
    marks = {pdf: {"changed": 2, "advertisement": 1, "name": 1, "diagonal": 1, "wording": 1}, plain: {"changed": 0}}
    monkeypatch.setattr(downloader, "clean_pdf", lambda path, apply=False: marks[path])
    lines = []
    monkeypatch.setattr(downloader_, "log", lines.append)
    downloader_._clean(pdf)
    downloader_._clean(plain)
    assert len(lines) == 1 and "广告 1 页" in lines[0] and "署名 1 页" in lines[0] and "斜排署名 1 页" in lines[0]
    assert "文字层 1 页" in lines[0]
