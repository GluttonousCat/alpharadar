# -*- encoding: utf-8 -*-
from core.helpers import reaches


def test_an_item_read_newest_first_reaches_the_frontier_once_it_is_no_longer_newer():
    frontier = "2026-11-26T19:19:51.772+0800"            # the newest item stored before the reading began
    assert reaches(frontier, frontier)
    assert reaches("2026-11-26T19:19:51.771+0800", frontier)
    assert not reaches("2026-11-26T19:19:51.773+0800", frontier)


def test_nothing_stored_before_or_no_time_read_means_the_frontier_is_not_reached():
    assert not reaches("2026-12-06T10:00:00.000+0800", None)
    assert not reaches(None, "2026-11-26T19:19:51.772+0800")
    assert not reaches("", "2026-11-26T19:19:51.772+0800")
    assert not reaches("not a time", "2026-11-26T19:19:51.772+0800")
