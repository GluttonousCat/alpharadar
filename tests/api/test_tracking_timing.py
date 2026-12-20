import json
import re
from datetime import datetime

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import market_api
from skills.trend import episodes, measure_tracking, tracking, tracking_timing
from tests.skills.trend.test_episodes import snapshot

NOW = datetime(2026, 11, 16, 15)
END = "2026-11-16 15:00:00"


@pytest.fixture
def frozen(monkeypatch):
    snapshots = [snapshot("2026-11-13"), snapshot("2026-10-01", origin="older")]
    for item in snapshots:
        item["data"][0]["stop_price"] = 8
    calendar = [str(d.date()) for d in pd.bdate_range("2026-10-01", "2026-11-16")]

    def inputs(codes, start, end):
        return pd.DataFrame([dict(ts_code=code, bar_end=day + " 15:00:00", close=10,
                                  high=11, low=9, adj_factor=1, volume=1)
                             for code in codes for day in calendar if start <= day <= end])

    for module in (episodes, tracking):
        monkeypatch.setattr(module, "completed_end", lambda now: END)
        monkeypatch.setattr(module, "tracking_calendar", lambda start, end: [d for d in calendar if start <= d <= end])
        monkeypatch.setattr(module, "scan_daily_inputs", inputs)
    monkeypatch.setattr(episodes, "scan_inputs", inputs)
    monkeypatch.setattr(episodes, "tracking_exit_factors", lambda keys: [(c, d, 1) for c, d in keys])
    monkeypatch.setattr(episodes, "tracking_exit_bars", lambda windows, cutoff: [
        (code, day + " 15:00:00", 10, 1, 1)
        for code, first, last in windows for day in calendar if first <= day <= last
    ])
    monkeypatch.setattr(episodes, "tracking_history", lambda end: snapshots)
    monkeypatch.setattr(tracking, "tracking_days", lambda end: [dict(as_of=s["as_of"], run_id=s["run_id"]) for s in snapshots])
    monkeypatch.setattr(tracking, "load_dashboard", lambda run, **kw: next(s for s in snapshots if s["run_id"] == run))
    app = FastAPI()
    app.include_router(market_api.market_router)
    return TestClient(app)


@pytest.mark.parametrize("view,batches", [("active", 1), ("archive", 2), ("daily", 0)])
def test_timing_preserves_complete_payload_and_logs_once(frozen, monkeypatch, view, batches):
    logs = []
    monkeypatch.setattr(market_api.logger, "info", lambda fmt, *args: logs.append(fmt % args))
    cohort = "latest" if view == "archive" else None
    if view == "daily":
        path, expected = "", tracking.follow_up()
    else:
        path = f"/episodes?view={view}" + ("&cohort=latest" if cohort else "")
        expected = episodes.episode_tracking(view, cohort=cohort, compact=True)
    headers = {"X-Request-ID": "a" * 32} if view == "active" else {}
    response = frozen.get("/api/v1/market/tracking" + path, headers=headers)
    assert response.status_code == 200
    payload = response.json()
    request_id = payload.pop("request_id")
    assert re.fullmatch("[a-f0-9]{32}", request_id)
    if headers:
        assert request_id == headers["X-Request-ID"]
    counts, times = payload.pop("stage_counts"), payload.pop("stage_timings")
    assert payload == expected
    assert counts["exit_batches"] == batches and counts["stocks"] == counts["rows"] == 1
    assert counts["episodes"] == (0 if view == "daily" else 2)
    assert counts["snapshots"] == (1 if view == "daily" else 2)
    assert {"total", "dispatch", "calendar", "scan_daily_inputs", "group_daily", "performance", "summary"} <= times.keys()
    assert all(ms >= 0 for ms in times.values())
    if view != "daily":
        assert {"tracking_history", "group_episodes", "exit_daily", "exit_minute", "exit_compute"} <= times.keys()
    else:
        assert {"tracking_days", "load_dashboard", "select_stocks"} <= times.keys()
    assert len(logs) == 1 and "600000.SH" not in logs[0]
    for field in (request_id, f"view={view}", "cohort=", END, "exit_batches", "stage_ms=", "status=ok"):
        assert field in logs[0]


def test_failed_stage_keeps_404_and_invalid_request_id_out_of_log(frozen, monkeypatch):
    logs = []
    monkeypatch.setattr(market_api.logger, "info", lambda fmt, *args: logs.append(fmt % args))
    response = frozen.get("/api/v1/market/tracking?signal_date=2026-01-01", headers={"X-Request-ID": "bogus"})
    assert response.status_code == 404
    assert len(logs) == 1 and "last_stage=tracking_days" in logs[0] and "status=error" in logs[0]
    assert "bogus" not in logs[0]


def test_broken_diagnostics_do_not_mask_success_or_error(frozen, monkeypatch):
    def unavailable(*args):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(tracking_timing, "perf_counter", unavailable)
    monkeypatch.setattr(market_api.logger, "info", unavailable)
    monkeypatch.setattr(tracking, "tracking_days", lambda end: [])
    response = frozen.get("/api/v1/market/tracking")
    assert response.status_code == 200 and response.json()["data"] == []
    assert response.json()["stage_timings"] == {}
    monkeypatch.setattr(tracking_timing.TrackingTiming, "finish", unavailable)
    monkeypatch.setattr(tracking, "tracking_days", lambda end: [{"run_id": "a", "as_of": END}])
    assert frozen.get("/api/v1/market/tracking?signal_date=2026-01-01").status_code == 404


def test_repeated_stages_accumulate(monkeypatch):
    ticks = iter([0, 1, 3, 6, 10])
    monkeypatch.setattr(tracking_timing, "perf_counter", lambda: next(ticks))
    timing = tracking_timing.TrackingTiming()
    timing.start("exit_daily")
    timing.start("exit_minute")
    timing.start("exit_daily")
    assert timing.finish() == {"dispatch": 1000, "exit_daily": 6000, "exit_minute": 3000, "total": 10000}


def test_measure_three_fixture_paths(frozen):
    records = list(measure_tracking.measure(NOW))
    assert [r["view"] for r in records] == ["active", "archive", "daily"]
    assert all(r["as_of"] == END and not r["error"] for r in records)
    for record in records:
        print(json.dumps(record))


def test_measure_refuses_unverified_host(monkeypatch):
    monkeypatch.setattr("sys.argv", ["measure_tracking", "--local-test-copy"])
    monkeypatch.setenv("PG_HOST", "remote.invalid")
    with pytest.raises(SystemExit) as error:
        measure_tracking.main()
    assert error.value.code == 2
