from copy import deepcopy
from datetime import datetime, timezone

import pandas as pd
import pytest

from skills.trend import tracking
from skills.trend.digest import export_csv, select_stocks, tracking_threshold
from skills.trend.resonance import score_setup
from tests.skills.trend.test_digest import row


@pytest.mark.parametrize("mode,operator,meaning,scores", [
    ("resonance", "＞", "严格大于", [77.51]),
    ("mtf", "≥", "含临界分", [77.51, 77.50]),
    ("mature", "≥", "含临界分", [77.51, 77.50]),
])
def test_dashboard_threshold_matches_selection(monkeypatch, mode, operator, meaning, scores):
    from skills.trend import service
    from skills.trend.digest import score_threshold

    config = {"selection_mode": mode}
    source = {"metadata": {"config": config, "tracking_min_score": 77.5},
              "data": [row(str(i), score, eligible=True) for i, score in enumerate([77.49, 77.50, 77.51])]}
    monkeypatch.setattr(service, "load_dashboard", lambda *args, **kwargs: source)
    monkeypatch.setattr(service, "refresh_freshness", lambda snapshot: {})
    rule = service.dashboard()["metadata"]["threshold"]
    assert service.dashboard("old", False)["metadata"]["threshold"] == rule == tracking_threshold(source)
    assert "threshold" not in source["metadata"]
    assert [item["score"] for item in select_stocks(source)] == scores
    assert rule["operator"] == operator and rule["strict"] == (operator == "＞")
    assert score_threshold(config, 77.5) == f"{operator} 77.5"
    assert f"评分 {operator} 77.5 分" in rule["label"] and meaning in rule["label"]


def bar(day, close=10., factor=1., **fields):
    return {"ts_code": "600000.SH", "bar_end": day + " 15:00:00", "close": close,
            "high": close * 1.02, "low": close * .98, "adj_factor": factor, **fields}


def test_weekends_do_not_count_and_ex_rights_does_not_create_a_false_loss():
    result = tracking.performance([bar("2026-11-13"), bar("2026-11-16", 5.5, 2.)],
                                  "2026-11-13", ["2026-11-13", "2026-11-16"])
    assert result["horizons"]["1"] == {"date": "2026-11-16", "return_pct": 10., "status": "ready"}
    assert result["elapsed_sessions"] == 1 and result["horizons"]["3"]["status"] == "pending"
    assert result["latest_return_pct"] == 10.


def test_suspension_never_shifts_a_horizon_to_the_next_available_bar():
    days = ["2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"]
    result = tracking.performance([bar(days[0]), bar(days[2], 11.), bar(days[3], 12.)], days[0], days)
    assert result["horizons"]["1"]["status"] == "missing"
    assert result["horizons"]["3"]["return_pct"] == 20.
    assert result["path"][1]["return_pct"] is None
    assert "1个交易日" in result["issue"]


@pytest.mark.parametrize("factor", [None, 0, float("nan"), float("inf")])
def test_invalid_baseline_factor_never_becomes_zero_return(factor):
    result = tracking.performance([bar("2026-11-13", factor=factor), bar("2026-11-16")],
                                  "2026-11-13", ["2026-11-13", "2026-11-16"])
    assert result["latest_return_pct"] is None and result["path"] == []
    assert result["horizons"]["1"]["status"] == "missing"


def test_missing_future_factor_is_not_forward_filled():
    days = ["2026-11-13", "2026-11-16"]
    result = tracking.performance([bar(days[0]), bar(days[1], 20, None)], days[0], days)
    assert result["latest_return_pct"] is None and result["max_up_pct"] is None
    assert result["horizons"]["1"]["status"] == "missing"


def test_signal_day_extremes_are_excluded_and_no_future_data_is_pending():
    first = bar("2026-11-13", high=1000, low=.1)
    result = tracking.performance([first, bar("2026-11-16", high=11, low=9)], "2026-11-13", ["2026-11-13", "2026-11-16"])
    assert result["max_up_pct"] == 10. and result["max_down_pct"] == -10.
    waiting = tracking.performance([first], "2026-11-13", ["2026-11-13"])
    assert waiting["latest_return_pct"] is None
    assert all(v["status"] == "pending" for v in waiting["horizons"].values())


def test_missing_calendar_does_not_invent_trading_day_counts():
    result = tracking.performance([bar("2026-11-13")], "2026-11-13", [])
    assert "交易日历缺失" in result["issue"]
    assert all(v["status"] == "missing" for v in result["horizons"].values())


def test_only_completed_shanghai_daily_bars_are_requested(monkeypatch):
    monkeypatch.setattr(tracking, "tracking_calendar", lambda start, end: [end])
    assert tracking.completed_end(datetime(2026, 11, 17, 6, 59, tzinfo=timezone.utc)) == "2026-11-16 15:00:00"
    assert tracking.completed_end(datetime(2026, 11, 17, 7, tzinfo=timezone.utc)) == "2026-11-17 15:00:00"


@pytest.mark.parametrize("now,expected", [
    (datetime(2026, 12, 20, 20), "2026-12-18"),
    (datetime(2026, 12, 21, 14, 59), "2026-12-18"),
    (datetime(2026, 12, 21, 15), "2026-12-21"),
    (datetime(2026, 10, 5, 16), "2026-09-30"),
])
def test_calendar_skips_closed_sessions(monkeypatch, now, expected):
    days = ["2026-09-30", "2026-12-18", "2026-12-21"]
    monkeypatch.setattr(tracking, "tracking_calendar", lambda start, end: [d for d in days if start <= d <= end])
    assert tracking.completed_end(now) == expected + " 15:00:00"
    monkeypatch.setattr(tracking, "tracking_calendar", lambda *args: [])
    with pytest.raises(LookupError, match="交易日历缺失"):
        tracking.completed_end(now)


def test_threshold_matches_frozen_scores_and_actual_quotes(monkeypatch):
    day = "2026-12-10"
    context = dict(breadth=0, board_advance=0, index_change_pct=0)
    assert [score_setup(dict(closing_risk_pct=2, close_location=location, effort_60f=1), context)
            for location in (.749, .750, .751)] == [None, None, 77.51]
    source = {"run_id": "a", "as_of": day + " 15:00:00",
              "metadata": {"config": {"selection_mode": "resonance", "risk_setups": True}},
              "data": [row(str(n), score, eligible=True) for n, score in enumerate([77.49, 77.50, 77.51])]}
    monkeypatch.setattr(tracking, "tracking_calendar", lambda *args: [day, "2026-12-17", "2026-12-18"])
    monkeypatch.setattr(tracking, "tracking_days", lambda end: [{"run_id": "a", "as_of": source["as_of"]}])
    monkeypatch.setattr(tracking, "load_dashboard", lambda *args, **kwargs: source)
    monkeypatch.setattr(tracking, "scan_daily_inputs", lambda *args: pd.DataFrame(
        [bar(day, ts_code="2"), bar("2026-12-17", ts_code="2")]))
    result = tracking.follow_up(day, datetime(2026, 12, 20))
    assert result["signal_date"] == day and result["query_date"] == "2026-12-20"
    assert result["as_of"] == "2026-12-18 15:00:00" and result["quote_as_of"] == "2026-12-17 15:00:00"
    assert [r["score"] for r in result["data"]] == [77.51]
    assert result["tracking_min_score"] == 60
    rule = result["threshold"]
    assert rule["label"] == "评分 ＞ 77.5 分（正式共振模式，严格大于）"
    assert (rule["operator"], rule["strict"], rule["precision"], rule["scope"]) == ("＞", True, 1, "观察候选和入场候选")
    exported = export_csv(select_stocks(source))
    assert "77.51" in exported and len(exported.splitlines()) == 2
    source["metadata"]["tracking_min_score"] = 77.51
    assert tracking_threshold(source)["operator"] == "≥" and tracking_threshold(source)["precision"] == 2
    assert [r["score"] for r in select_stocks(source)] == [77.51]
    source["metadata"].update(config={}, tracking_min_score=77.5)
    assert not tracking_threshold(source)["strict"] and tracking_threshold(source)["scope"] == "入场候选"
    assert [r["score"] for r in select_stocks(source)] == [77.51, 77.5]


def test_empty_day_skips_earlier_empty_and_rejected_snapshots(monkeypatch):
    days = ["2026-12-18", "2026-12-17", "2026-12-16", "2026-12-15"]
    snapshots = {day: {"as_of": day + " 15:00:00", "run_id": day,
                       "metadata": {"config": {}}, "data": []} for day in days}
    snapshots[days[1]]["data"] = [row("watch", 90, fresh=False)]
    snapshots[days[2]]["data"] = [row("entry", 80, eligible=True)]
    monkeypatch.setattr(tracking, "tracking_calendar", lambda *args: days[::-1])
    monkeypatch.setattr(tracking, "tracking_days", lambda end: list(snapshots.values()))
    monkeypatch.setattr(tracking, "load_dashboard", lambda run, **kwargs: snapshots[run])
    result = tracking.follow_up(days[0], datetime(2026, 12, 20))
    assert result["previous_candidate_date"] == days[2] and result["summary"]["measured"] == 0
    assert result["quote_as_of"] is None and not result["data"]
    assert tracking.follow_up(days[-1], datetime(2026, 12, 20))["previous_candidate_date"] is None


def test_cohort_uses_frozen_selection_and_defaults_to_a_date_with_forward_time(monkeypatch):
    snapshot = {"run_id": "old", "as_of": "2026-11-13 15:00:00", "version": "old-rules",
                "metadata": {"config": {"fresh_reversal": True}},
                "data": [row("600000.SH"), row("600001.SH", score=59)]}
    original = deepcopy(snapshot)
    monkeypatch.setattr(tracking, "tracking_days", lambda end: [
        {"run_id": "new", "as_of": "2026-11-16 15:00:00"},
        {"run_id": "old", "as_of": snapshot["as_of"]}])
    def cohort(run, *, min_numeric_score):
        assert (run, min_numeric_score) == ("old", 60)
        return snapshot

    monkeypatch.setattr(tracking, "load_dashboard", cohort)
    monkeypatch.setattr(tracking, "tracking_calendar", lambda *a: ["2026-11-13", "2026-11-16"])
    seen = []

    def inputs(codes, start, end):
        seen.append((codes, start, end))
        return pd.DataFrame([bar("2026-11-13"), bar("2026-11-16", 11.)])

    monkeypatch.setattr(tracking, "scan_daily_inputs", inputs)
    result = tracking.follow_up(now=datetime(2026, 11, 17, 10))
    assert result["run_id"] == "old" and result["version"] == "old-rules"
    assert result["summary"]["mean_return_pct"] == 10.
    assert seen == [(["600000.SH"], "2026-11-13", "2026-11-16 15:00:00")]
    assert snapshot == original and not result["data"][0]["eligible"]
    with pytest.raises(LookupError):
        tracking.follow_up("2026-10-01", now=datetime(2026, 11, 17, 10))


def test_chart_keeps_one_original_date_marker_without_new_trade_signals(monkeypatch):
    monkeypatch.setattr(tracking, "tracking_calendar", lambda *args: ["2026-11-16"])
    snapshot = {"run_id": "old", "as_of": "2026-11-13 15:00:00",
                "metadata": {"start": "2026-01-01", "config": {"fresh_reversal": True}}, "data": [row("600000.SH")]}
    def snapshot_for_code(run, *, code):
        assert run == "old"
        return {**snapshot, "data": [r for r in snapshot["data"] if r["ts_code"] == code]}

    monkeypatch.setattr(tracking, "load_dashboard", snapshot_for_code)
    seen = []

    def detail(*args):
        seen.append(args)
        return {"data": [{"bar_end": day + " 15:00:00", "close": price, "eligible": True, "reversal_ignition": True} for day, price in (("2026-11-13", 10.), ("2026-11-16", 12.))]}

    monkeypatch.setattr(tracking, "stock_detail", detail)
    result = tracking.follow_up_chart("600000.SH", "old", now=datetime(2026, 11, 17, 10))
    assert seen[0][2] == "2026-11-16 15:00:00"
    assert [r["tracking_signal"] for r in result["data"]] == [True, False]
    assert result["signal_close"] == 10.
    assert result["quote_as_of"] == "2026-11-16 15:00:00" and result["query_date"] == "2026-11-17"
    assert all(not r["eligible"] and not r["reversal_ignition"] for r in result["data"])
    with pytest.raises(LookupError):
        tracking.follow_up_chart("600001.SH", "old")
