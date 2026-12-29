import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Event
from unittest.mock import Mock

import pandas as pd
import pytest

from skills.trend import episode_cache, episodes
from skills.trend.tracking_timing import TrackingTiming
from storage.repositories import trend
from tests.skills.trend.test_episodes import snapshot
from tools.market import trend_data

NOW = datetime(2026, 12, 18, 16)
END = "2026-12-18 15:00:00"


def test_fingerprint_matches_history_selection_without_signals(monkeypatch):
    runs = [dict(run_id=str(i), as_of=day, created_at=day, version="v6")
            for i, day in enumerate([END, "2026-12-17 15:00:00"])]
    queries = []

    class Reader:
        def __init__(self, *, read_only):
            assert read_only

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def fetch_one(self, sql):
            return {"name": "trend_scan"}

        def fetch_all(self, sql, params):
            queries.append((" ".join(sql.split()), params))
            if "trend_signal" in sql:
                assert params == (["0", "1"],)
                return []
            if "version,metadata" in sql:
                return [dict(r, metadata={"reconstructed": True}) for r in runs]
            return runs

    monkeypatch.setattr(trend, "PgClient", Reader)
    headers = trend_data.tracking_fingerprint(END)
    assert len(queries) == 1
    scans = trend_data.tracking_history(END)
    assert headers == [{k: s[k] for k in runs[0]} for s in scans] == runs
    (light, args), (full, full_args), _ = queries
    assert args == (END, 120) and full_args == (END, False, 120)
    # With published_only=False the optional replay filter is always true.
    assert "metadata" not in light and "trend_signal" not in light
    replay = " AND (NOT %s OR metadata->'reconstructed' IS DISTINCT FROM 'true'::jsonb)"
    assert full.replace(",metadata", "").replace(replay, "") == light


@pytest.fixture
def source(monkeypatch):
    scans = [dict(snapshot("2026-12-18", eligible=True), created_at="2026-12-18 16:00:00"),
             dict(snapshot("2026-12-17", version="60f-resonance-v1.6"), created_at="2026-12-17 16:00:00")]
    reader = Mock(return_value=scans)
    reader.fingerprint = Mock(return_value=scans)
    monkeypatch.setattr(episodes, "_cache", episode_cache.EpisodeCache())
    monkeypatch.setattr(trend, "tracking_history", reader)
    monkeypatch.setattr(trend, "tracking_fingerprint", reader.fingerprint)
    monkeypatch.setattr(episodes, "completed_end", lambda now: END)
    monkeypatch.setattr(episodes, "tracking_calendar", lambda *args: ["2026-12-17", "2026-12-18"])
    monkeypatch.setattr(episodes, "scan_daily_inputs", Mock(return_value=pd.DataFrame()))
    monkeypatch.setattr(episodes, "group_episodes", Mock(wraps=episodes.group_episodes))
    return reader


@pytest.mark.parametrize("compact", [False, True])
def test_report_hit_and_shared_history_across_views(source, compact):
    cold, hot = TrackingTiming(), TrackingTiming()
    first = cold.run(episodes.episode_tracking, now=NOW, compact=compact)
    archived = episodes.episode_tracking("archive", NOW, cohort="latest", compact=compact)
    assert archived["cohort"] == "2026-12-17" and archived["data"] != first["data"]
    assert not episodes.episode_tracking("archive", NOW, cohort="2026-12-18", compact=compact)["data"]
    second = hot.run(episodes.episode_tracking, now=NOW, compact=compact)
    assert first == second
    assert cold.counts == {**hot.counts, "cache": "miss"} and hot.counts["cache"] == "hit"
    first["data"].clear()
    first["threshold"]["label"] = "changed"
    weekend = episodes.episode_tracking(now=NOW + timedelta(days=1), compact=compact)
    assert weekend == {**second, "query_date": "2026-12-19"}
    assert source.call_count == episodes.group_episodes.call_count == 1
    assert episodes.scan_daily_inputs.call_count == 2 and source.fingerprint.call_count == 5


def test_new_replaced_republished_and_new_cutoff_invalidate(source, monkeypatch):
    scans = source.return_value
    episodes.episode_tracking(now=NOW)
    scans.append(dict(snapshot("2026-12-16", empty=True), created_at="2026-12-16"))
    episodes.episode_tracking(now=NOW)
    scans[0]["run_id"] = "replacement"
    assert episodes.episode_tracking(now=NOW)["data"][0]["first_run_id"] == "replacement"
    scans[0]["created_at"] = "2026-12-18 17:00:00"
    assert episodes.episode_tracking(now=NOW)["data"][0]["first_published_at"] == scans[0]["created_at"]
    monkeypatch.setattr(episodes, "completed_end", lambda now: "2026-12-21 15:00:00")
    episodes.episode_tracking(now=NOW + timedelta(days=3))
    assert source.call_count == episodes.group_episodes.call_count == 5


def test_publish_uses_actual_history_after_replacement(source):
    old = [dict(source.return_value[0], run_id="old")]
    source.fingerprint.side_effect = [old, source.return_value]
    assert episodes.episode_tracking(now=NOW) == episodes.episode_tracking(now=NOW)
    assert source.call_count == 1


def test_late_failure_publishes_neither_level(source):
    error = LookupError("行情缺失")
    episodes.scan_daily_inputs.side_effect = [error, pd.DataFrame()]
    with pytest.raises(LookupError) as exc:
        episodes.episode_tracking(now=NOW)
    assert exc.value is error
    assert episodes.episode_tracking(now=NOW) == episodes.episode_tracking(now=NOW)
    assert source.call_count == episodes.group_episodes.call_count == 2


def test_cancelled_awaiter_still_warms_cache(source):
    entered, resume = Event(), Event()

    def load(end):
        entered.set()
        assert resume.wait(5)
        return source.return_value

    async def cancel():
        task = asyncio.create_task(asyncio.to_thread(episodes.episode_tracking, now=NOW, compact=True))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            resume.set()

    source.side_effect = load
    asyncio.run(cancel())  # waits for the executor thread to finish
    timing = TrackingTiming()
    assert timing.run(episodes.episode_tracking, now=NOW, compact=True)["data"]
    assert timing.counts["cache"] == "hit" and source.call_count == 1


def test_cache_capacity_expiry_and_concurrent_publish(monkeypatch):
    clock = Mock(return_value=0)
    monkeypatch.setattr(episode_cache, "monotonic", clock)
    cache = episode_cache.EpisodeCache(ttl=5, max_reports=2)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: cache.publish(i, "view", i, i), range(20)))
    pairs = [cache.lookup(i, "view") for i in range(20)]
    assert sum(report is not None for report, _ in pairs) == 2
    cache.publish(20, "view", "history", "report")
    assert cache.lookup(20, "other") == (None, "history")
    assert cache.lookup(20, "view") == ("report", None)
    assert all(cache.lookup(i, "other") == (None, None) for i in range(20))
    clock.return_value = 5
    assert cache.lookup(20, "view") == (None, None)
