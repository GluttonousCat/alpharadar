"""Fixed inputs for both query plans. No database, server or external data."""
from datetime import datetime
from decimal import Decimal

import pandas as pd
import pytest

from skills.trend import compare_tracking, episodes, measure_tracking
from skills.trend.tracking_timing import TrackingTiming
from storage.repositories import trend
from tests.skills.trend.test_digest import row
from tests.skills.trend.test_episodes import snapshot

DAYS = [str(d.date()) for d in pd.bdate_range(end="2026-12-18", periods=46)]
END = DAYS[-1] + " 15:00:00"
NOW = datetime.fromisoformat(END)


@pytest.fixture
def history(monkeypatch):
    snapshots = []
    for index, codes in [(0, "AB"), (19, "A"), (26, "ABCDEF"), (39, "AG"), (40, "AH"), (45, "I")]:
        item = snapshot(DAYS[index], empty=True)
        if index in (39, 40):
            item["created_at"] = DAYS[index + 1] + "T03:00:00Z"
            item["metadata"]["reconstructed"] = index == 40
        for code in codes:
            candidate = row(code)
            candidate["trend60"]["origin"] = DAYS[index] + " 14:00:00"
            candidate["stop_price"] = 0 if code == "F" else 10
            item["data"].append(candidate)
        snapshots.append(item)

    daily, minute = {}, {}
    for code in "ABCDEFGHI":
        for i, day in enumerate(DAYS):
            if (i, code) in {(26, "D"), (44, "A")}:
                continue  # No traded daily bar, including a missing baseline.
            factor = None if (i, code) == (26, "E") else Decimal("1.00000")
            daily[code, day] = dict(ts_code=code, bar_end=pd.Timestamp(day + " 15:00:00"),
                                    high=12, low=11, close=Decimal("11.000"), adj_factor=factor)

    def add(code, i, clock, close="4.9", volume=1, factor=2):
        stamp = DAYS[i] + " " + clock + ":00"
        minute[code, stamp] = dict(ts_code=code, bar_end=pd.Timestamp(stamp), close=Decimal(close),
                                   adj_factor=factor, volume=volume)

    # First-day closes ignored. A exits on session 20 across days, B only on 21.
    for code in "AB":
        for clock in ("10:30", "11:30"):
            add(code, 0, clock)
    add("A", 19, "15:00")
    add("A", 20, "10:30")
    add("B", 21, "10:30")
    add("B", 21, "11:30")
    for code in "BCDEF":
        add(code, 27, "10:30")
        add(code, 27, "11:30", volume=0 if code == "B" else 1, factor=None if code == "C" else 2)
        add(code, 27, "14:00")
    add("B", 27, "15:00", close="4.999999999")  # isclose, not a second break
    for code, index in [("G", 40), ("H", 41)]:
        add(code, index, "10:30")
        add(code, index, "11:30")
    add("A", 44, "15:00")
    add("A", 45, "10:30")

    monkeypatch.setattr(episodes, "tracking_history", lambda end: list(reversed(snapshots)))
    monkeypatch.setattr(episodes, "tracking_calendar", lambda first, end: DAYS)
    monkeypatch.setattr(episodes, "completed_end", lambda now: END)

    def frame(source, codes, start, end):
        return pd.DataFrame([bar for (code, stamp), bar in sorted(source.items())
                             if code in codes and start <= stamp <= end])

    monkeypatch.setattr(episodes, "scan_daily_inputs", lambda *args: frame(daily, *args))
    monkeypatch.setattr(episodes, "scan_inputs", lambda *args: frame(minute, *args))
    reads = {"keys": [], "windows": []}

    class Reader:
        def __init__(self, *, read_only):
            assert read_only

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def fetch_all(self, sql, params, *, as_dict):
            assert as_dict is False
            measure_tracking._check_statement(sql)
            assert "LEFT JOIN stock.adj_factor" in sql
            if "stock.daily" in sql:
                assert "d.vol>0" in sql and "d.trade_date=k.day" in sql
                codes, days = params
                keys = list(zip(codes, days, strict=True))
                reads["keys"].extend(keys)
                return [(c, datetime.fromisoformat(d).date(), daily[c, d]["adj_factor"])
                        for c, d in reversed(keys) if (c, d) in daily]
            assert "b.interval_minutes=60" in sql and "b.source='akshare-sina'" in sql
            assert "b.adjustment='none'" in sql and "b.bar_end<=%s::timestamp" in sql
            assert "b.bar_end>=w.first_day" in sql and "b.bar_end<w.last_day+1" in sql
            codes, starts, ends, lower, cutoff = params
            assert lower == min(starts)
            windows = list(zip(codes, starts, ends, strict=True))
            reads["windows"].extend(windows)
            return [(c, bar["bar_end"].to_pydatetime(), bar["close"], bar["volume"], bar["adj_factor"])
                    for (c, stamp), bar in sorted(minute.items()) if stamp <= cutoff
                    and any(c == code and start <= stamp[:10] <= end for code, start, end in windows)]

    monkeypatch.setattr(trend, "PgClient", Reader)
    return reads


@pytest.mark.parametrize("view,cohort", [
    ("active", None), ("archive", "latest"), ("archive", None),
    ("archive", DAYS[0]), ("archive", DAYS[26]), ("archive", DAYS[-1]),
])
def test_full_payload_matches_legacy(history, view, cohort):
    old = episodes.episode_tracking(view, NOW, cohort=cohort, legacy=True)
    result = episodes.episode_tracking(view, NOW, cohort=cohort)
    assert result == old
    assert result["counts"] == {"active": 7, "archive": 7}
    if view == "active":
        assert {r["ts_code"] for r in result["data"]} == set("BCDEFGI")
        assert history["windows"] == [
            ("A", DAYS[27], DAYS[45]), ("B", DAYS[27], DAYS[45]), ("C", DAYS[27], DAYS[45]),
            ("G", DAYS[40], DAYS[45]), ("H", DAYS[41], DAYS[45]),
        ]
        assert len(history["keys"]) == 9
    if cohort == DAYS[0]:
        assert [r["retired_at"] for r in result["data"]] == [DAYS[20] + " 10:30:00", None]
    if cohort == "latest":
        assert result["cohort"] == DAYS[40]
        assert {r["ts_code"]: r["retired_at"] for r in result["data"]} == {
            "A": DAYS[45] + " 10:30:00", "H": DAYS[41] + " 11:30:00",
        }


@pytest.mark.parametrize("view,cohort", [("active", None), ("archive", "latest"),
                                         ("archive", None), ("archive", DAYS[-1])])
def test_wire_projection_preserves_order_summary_and_display_values(history, view, cohort):
    full = episodes.episode_tracking(view, NOW, cohort=cohort)
    wire = episodes.episode_tracking(view, NOW, cohort=cohort, compact=True)
    assert all(wire[key] == value for key, value in full.items() if key != "data")
    assert len(wire["data"]) == len(full["data"])
    assert {"reason", "observations", "metrics", "trend60"}.isdisjoint(wire["columns"])
    assert {"episode_id", "ts_code", "name", "score", "board", "context_pattern", "pattern", "family",
            "first_seen", "last_seen", "retired_at", "source_version", "in_latest_scan", "confirmed_at",
            "seen_count", "round_reason", "eligible", "ever_eligible", "follow_up"} <= set(wire["columns"])
    for i, values in enumerate(wire["data"]):
        original = full["data"][i]
        row = dict(zip(wire["columns"], values, strict=True))
        for key, dictionary in wire["dictionaries"].items():
            row[key] = dictionary[row[key]]
        assert wire["thresholds"][row.pop("threshold")] == original["threshold"]
        assert row.pop("startup_phase") == (original.get("startup") or {}).get("phase")
        follow = dict(zip(wire["follow_columns"], row.pop("follow_up"), strict=True))
        assert row == {key: original.get(key) for key in row}
        expected = original["follow_up"]
        assert follow.pop("path") == [point["return_pct"] for point in expected["path"]]
        for h, value in follow.pop("horizons").items():
            item = expected["horizons"][h]
            assert value == (item["return_pct"] if item["status"] == "ready" else item["status"])
        assert follow == {key: expected[key] for key in follow}


def test_single_stock_history_filters_only_signals_and_keeps_empty_days(monkeypatch):
    class Reader:
        def __init__(self, *, read_only):
            assert read_only

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def fetch_one(self, sql):
            measure_tracking._check_statement(sql)
            return {"name": "trend_scan"}

        def fetch_all(self, sql, params):
            measure_tracking._check_statement(sql)
            if "stock.trend_scan" in sql:
                assert params == (END, False, 120)
                return [dict(run_id=d, created_at=d, as_of=d) for d in DAYS[-3:]]
            assert "AND ts_code=%s" in sql and params == (DAYS[-3:], "600000.SH")
            return [dict(run_id=DAYS[-1], payload=row("600000.SH"))]

    monkeypatch.setattr(trend, "PgClient", Reader)
    scans = episodes.tracking_stock_history(END, "600000.SH")
    assert [len(scan["data"]) for scan in scans] == [0, 0, 1]


def test_disjoint_ranges_and_batch_limit(history, monkeypatch):
    sessions = {day: i for i, day in enumerate(DAYS)}
    assert episodes._exit_windows([("A", DAYS[0]), ("A", DAYS[21])], sessions, DAYS) == [
        ("A", DAYS[1], DAYS[20]), ("A", DAYS[22], DAYS[41]),
    ]
    monkeypatch.setattr(episodes, "EXIT_BATCH_SIZE", 2)
    timing = TrackingTiming()
    assert timing.run(episodes.episode_tracking, "active", NOW) == episodes.episode_tracking("active", NOW, legacy=True)
    assert timing.counts["exit_batches"] == 4


def test_comparison_measures_both_orders(history):
    for new_first in (False, True):
        report = compare_tracking.compare("active", NOW, None, new_first)
        assert report["diff_count"] == 0 and report["samples"] == []
        for version in ("old", "new"):
            assert report[version]["rows"] == 7
            assert report[version]["total_ms"] >= 0
            assert report[version]["serialization_ms"] >= 0
        assert report["old"]["stage_counts"]["exit_batches"] == 2
        assert report["new"]["stage_counts"]["exit_batches"] == 1
