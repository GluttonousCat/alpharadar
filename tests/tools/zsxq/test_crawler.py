# -*- encoding: utf-8 -*-
"""tools/zsxq/crawler: the walk back through the topics; temporary SQLite, no network"""
from __future__ import annotations

import pytest

from tools.zsxq.anti_detect import AntiDetectManager
from tools.zsxq.crawler import ZSXQCrawler


@pytest.fixture
def crawler_(tmp_path):
    instance = ZSXQCrawler("cookie", "1", db_path=str(tmp_path / "topics.db"))
    yield instance
    instance.close()


def _page(*rows):
    """One page of topics: a (topic_id, create_time) pair per topic."""
    return {"succeeded": True, "resp_data": {"topics": [
        {"topic_id": topic_id, "create_time": created, "comments_count": 0} for topic_id, created in rows]}}


def test_topics_are_read_back_to_the_stored_ones_and_no_further(crawler_, monkeypatch):
    crawler_.db.import_topic({"topic_id": 1, "create_time": "2026-11-26T19:31:57.841+0800"})
    crawler_.db.commit()
    pages = iter([_page((31, "2026-12-06T10:00:00.000+0800"), (30, "2026-12-06T09:00:00.000+0800")),
                  _page((29, "2026-12-05T09:00:00.000+0800"), (1, "2026-11-26T19:31:57.841+0800")),
                  _page((0, "2026-11-01T00:00:00.000+0800"))])        # older than what was stored: never read
    ends = []

    def fetch(scope="all", count=20, end_time=None, is_historical=False):
        ends.append(end_time)
        return next(pages)

    monkeypatch.setattr(crawler_, "fetch_topics", fetch)
    first = crawler_.collect_topics()
    assert ends == [None] and not first["done"] and (first["new"], first["updated"]) == (2, 0)
    second = crawler_.collect_topics(walk=first["walk"])
    assert ends == [None, "2026-12-06T08:59:59.999+0800"]          # a millisecond before the oldest read
    assert second["done"] and (second["new"], second["updated"]) == (1, 1)


def test_a_topic_walk_whose_pages_keep_failing_starts_again_at_the_newest(crawler_, monkeypatch):
    walk = {"frontier": "2026-11-26T19:31:57.841+0800", "end_time": "2026-11-30T00:00:00.000+0800", "fails": 2}
    monkeypatch.setattr(crawler_, "fetch_topics", lambda **kwargs: None)
    outcome = crawler_.collect_topics(walk=walk)
    assert outcome["errors"] == 1 and not outcome["done"]
    assert outcome["walk"] == {"frontier": walk["frontier"], "end_time": None, "fails": 0}


def test_a_topic_page_that_no_longer_moves_back_is_left_alone(crawler_, monkeypatch):
    walk = {"frontier": "2026-11-26T19:31:57.841+0800", "end_time": "2026-11-30T00:00:00.000+0800", "fails": 0}
    monkeypatch.setattr(crawler_, "fetch_topics",
                        lambda **kwargs: _page((7, "2026-12-01T00:00:00.000+0800")))
    assert crawler_.collect_topics(walk=walk)["done"]             # newer than where the last page stopped


def test_the_session_names_the_browser(crawler_):
    assert crawler_.session.headers["User-Agent"] == AntiDetectManager.USER_AGENT
