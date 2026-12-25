"""Offline contract tests for industry-chain dates and main-business shares."""

import asyncio
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from psycopg2.errors import UndefinedTable

from skills.beta_alpha.analysis import chain_analysis as ca


class AnalysisDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 20)


@pytest.fixture
def inputs(monkeypatch):
    chain = {
        "chain_id": "scope_test",
        "nodes": [
            {"id": "servers", "keywords": ["服务器"]},
            {"id": "chips", "keywords": ["芯片"]},
            {"id": "single", "keywords": ["独有"]},
        ],
    }
    mainbz = {
        "A": {
            "end_date": date(2026, 6, 30),
            "items": [
                ("服务器", 48000000.12, False),
                ("服务器配件", 11000000.23, False),
                ("服务器其他", 1000000, False),  # below 5%
                ("芯片", 39999999.65, False),
            ],
            "total": 100000000.0,
        },
        "B": {"end_date": "2026-06-30", "items": [("独有服务器", 100, False)], "total": 100},
        "C": {"end_date": "2026-06-30", "items": [("芯片", 100, False)], "total": 100},
        "D": {"end_date": "2026-06-30", "items": [("芯片", 20, False)], "total": 100},
        "E": {"end_date": "2026-06-30", "items": [("芯片", 15, False)], "total": 100},
    }
    reports = [
        {"publish_date": day, "ts_code": code, "blob": "服务器", "blob_heat": "服务器"}
        for day, code in [
            (date(2026, 12, 18), "A"),
            (date(2025, 12, 20), "F"),
            (date(2026, 6, 23), "A"),
            (None, "F"),
        ]
    ]
    days = ca.pd.bdate_range("2026-11-09", periods=30).date.tolist()
    # The last day has only chip quotes. The server return drops out of wr.
    daily = [
        {"ts_code": code, "trade_date": day, "close": 100 + i, "adj_factor": 1}
        for i, day in enumerate(days)
        for code in ("ABCDE" if day != days[-1] else "CDE")
    ]
    bench = [{"trade_date": day, "close": 100} for day in days]
    indicators = [
        {"ts_code": "A", "or_yoy": 10, "end_date": date(2026, 9, 30), "ann_date": date(2026, 10, 20)},
        {"ts_code": "B", "or_yoy": 20, "end_date": date(2026, 9, 30), "ann_date": date(2026, 10, 28)},
        {"ts_code": "C", "or_yoy": 0, "end_date": date(2026, 6, 30), "ann_date": None},
        {"ts_code": "D", "or_yoy": None, "end_date": date(2026, 9, 30), "ann_date": date(2026, 10, 31)},
    ]
    market_inputs = Mock(return_value=(daily, bench, [], indicators))
    monkeypatch.setattr(ca, "date", AnalysisDate)
    monkeypatch.setattr(ca, "_result_cache", {})
    monkeypatch.setattr(ca, "_load_stock_names", lambda: {"A": "甲"})
    monkeypatch.setattr(ca, "_load_sw_members", lambda: {})
    monkeypatch.setattr(ca, "_load_latest_mainbz", lambda: mainbz)
    monkeypatch.setattr(ca, "_load_reports_index", Mock(return_value=reports))
    monkeypatch.setattr(ca, "industry_data", SimpleNamespace(
        market_inputs=market_inputs, chain_mentions=lambda keywords: 7,
    ))
    return chain, days, reports


def test_chain_scope_and_existing_metrics(inputs):
    chain, days, _ = inputs
    result = ca.map_chain_members(chain, use_cache=False)
    json.dumps(result, allow_nan=False)
    ca.industry_data.market_inputs.assert_called_once_with(list("ABCDE"), ca.BENCHMARK)
    ca._load_reports_index.assert_called_once_with()
    servers, chips, single = result["nodes"]
    assert [(m["ts_code"], m["tier"]) for m in servers["members"]] == [
        ("B", "强"), ("A", "强"), ("F", "弱"),
    ]
    _, member, report_only = servers["members"]
    assert member["mainbz_share"] == round((48000000.12 + 11000000.23) / 100000000 * 100, 1)
    assert member["mainbz_end_date"] == "2026-06-30"
    assert member["mainbz_sales"] == 59000000.35
    assert member["mainbz_total"] == 100000000
    assert member["report_hits"] == 2
    assert report_only["report_hits"] == 1
    assert servers["members"][0]["report_hits"] == 0
    for key in ("mainbz_share", "mainbz_end_date", "mainbz_sales", "mainbz_total"):
        assert report_only[key] is None
    assert servers["report_heat_6m"] == 2
    assert servers["chain_mentions"] == 7
    assert servers["chain_mentions_state"] == "ok"
    assert result["metrics_status"] == "ok"
    assert result["metrics_error"] is None
    _, rows = ca.nodes_to_table(result)
    assert all(type(row["report_heat_6m"]) is int for row in rows)
    latest = {"end_date": "2026-09-30", "ann_date": "2026-10-28", "members": 2}
    older = {"end_date": "2026-06-30", "ann_date": None, "members": 1}
    assert servers["metrics"] == {
        "members_used": ["B", "A"], "port_ret_120d": 28.0, "excess_120d": 28.0,
        "excess_20d": 18.52, "or_yoy_median": 15.0,
        "as_of": days[-2].isoformat(), "window_start": days[1].isoformat(),
        "trading_days": 28, "benchmark_as_of": days[-1].isoformat(),
        "fin_periods": [latest], "fin_missing": 0,
        "reasons": dict.fromkeys(("excess_120d", "excess_20d", "or_yoy_median"), "ok"),
    }
    assert chips["metrics"]["fin_periods"] == [
        {**latest, "ann_date": "2026-10-20", "members": 1}, older,
    ]
    assert chips["metrics"]["fin_missing"] == 2
    assert chips["metrics"]["or_yoy_median"] == 5.0
    assert single["metrics"] is None
    assert single["metrics_state"] == "no_constituents"
    assert single["coverage"] == {
        "members": 1, "constituents": 1, "trading_days": None,
        "fin_periods": 1, "fin_missing": 0,
    }
    assert chips["coverage"] == {
        "members": 4, "constituents": 4, "trading_days": 29,
        "fin_periods": 2, "fin_missing": 2,
    }
    scope = result["data_scope"]
    assert scope["market"] == {
        "as_of": days[-1].isoformat(), "window_start": days[1].isoformat(),
        "benchmark_as_of": days[-1].isoformat(), "trading_days_max": 29,
        "nodes_with_metrics": 2, "nodes_without_metrics": 1,
    }
    assert scope["financial"] == {"periods": [latest, older], "missing": 2}
    assert scope["reports"] == {
        "heat": {"start": "2026-06-23", "end": "2026-12-18"},
        "hits": {"start": "2025-12-20", "end": "2026-12-18"},
        "data_start": "2025-12-20", "data_end": "2026-12-18",
    }
    assert scope["chain_mentions"] == {
        "window": None, "source_table": "fin.chain_extract", "match_field": "segment",
        "deduplicate_by": "report_id", "account_filtered": False,
    }


def test_sales_include_all_qualifying_hits_without_changing_share_cap(monkeypatch):
    items = [("产品甲", 60, False), ("产品乙", 35, False), ("产品丙", 5, False),
             ("其中产品丁", 7, True), ("其中产品戊", 4, True)]
    monkeypatch.setattr(ca, "_load_latest_mainbz", lambda: {
        "A": {"items": items, "total": 100, "end_date": "2026-06-30"},
    })
    match = ca._map_mainbz(["产品"])["A"]
    assert match["items"] == ["产品甲", "产品乙", "其中产品丁"]
    assert match["sales"] == 107 and match["total"] == 100
    assert match["share"] == 100.0


def test_no_metrics_or_inventory_does_not_invent_cutoffs(inputs):
    chain, _, reports = inputs
    reports.clear()
    result = ca.map_chain_members(chain, node_filter=chain["nodes"][-1], use_cache=False)
    assert result["nodes"][0]["metrics"] is None
    scope = result["data_scope"]
    assert scope["market"] == {
        "as_of": None, "window_start": None, "benchmark_as_of": None,
        "trading_days_max": None, "nodes_with_metrics": 0, "nodes_without_metrics": 1,
    }
    assert scope["financial"] == {"periods": [], "missing": 0}
    assert scope["reports"]["data_start"] is scope["reports"]["data_end"] is None
    assert scope["reports"]["heat"]["end"] is scope["reports"]["hits"]["end"] is None


def test_api_passes_scope_without_changing_table(inputs, monkeypatch):
    from api.chains_api import get_chain_analysis

    chain, _, _ = inputs
    monkeypatch.setattr(ca, "get_chain", lambda chain_id: chain)
    result = asyncio.run(get_chain_analysis(chain["chain_id"]))
    assert result["data_scope"]["market"]["nodes_with_metrics"] == 2
    assert result["nodes"][0]["members"][1]["mainbz_sales"] == 59000000.35
    assert result["table"]["rows"][0]["report_heat_6m"] == 2
    assert result["metrics_status"] == "ok"
    assert result["metrics_error"] is None
    assert result["nodes"][0]["metrics_state"] == "ok"


@pytest.mark.parametrize("sparse", [False, True], ids=["short-window", "sparse-returns"])
def test_insufficient_history_keeps_actual_coverage(inputs, sparse):
    chain, days, _ = inputs
    source = ca.industry_data.market_inputs
    daily, bench, mv, indicators = source.return_value
    if sparse:
        daily = [row for row in daily if row["trade_date"] in days[::2]
                 or row["ts_code"] not in ("A", "B")]
    else:
        daily = [row for row in daily if row["trade_date"] in days[:10]]
    source.return_value = daily, bench, mv, indicators
    result = ca.map_chain_members(chain)
    node = result["nodes"][0]
    assert result["metrics_status"] == "ok"
    assert node["metrics_state"] == "insufficient_history"
    assert node["metrics"] is None
    assert node["coverage"] == {
        "members": 3, "constituents": 2, "trading_days": 0 if sparse else 9,
        "fin_periods": 1, "fin_missing": 0,
    }


def test_no_candidates_need_no_market_query(inputs):
    chain, _, _ = inputs
    chain["nodes"] = [{"id": "empty", "keywords": ["未匹配"]}]
    result = ca.map_chain_members(chain)
    ca.industry_data.market_inputs.assert_not_called()
    node, = result["nodes"]
    assert result["metrics_status"] == "ok"
    assert node["metrics_state"] == "no_constituents"
    assert node["coverage"] == {
        "members": 0, "constituents": 0, "trading_days": None,
        "fin_periods": 0, "fin_missing": 0,
    }


def test_zero_disclosure_and_benchmark_missing_are_distinct(inputs):
    chain, _, _ = inputs
    source = ca.industry_data.market_inputs
    daily, bench, _, indicators = source.return_value
    flat_daily = [dict(row, close=100) for row in daily]
    zero_disclosure = [dict(row, end_date=None) for row in indicators if row["ts_code"] == "C"]
    source.return_value = flat_daily, bench[-1:], [], zero_disclosure
    result = ca.map_chain_members(chain, use_cache=False)
    servers, chips, _ = result["nodes"]
    assert servers["metrics"]["or_yoy_median"] is None
    assert servers["metrics"]["reasons"]["or_yoy_median"] == "not_disclosed"
    assert servers["coverage"]["fin_missing"] == 2
    assert servers["coverage"]["fin_periods"] == 0
    assert chips["metrics"]["or_yoy_median"] == 0
    assert chips["metrics"]["reasons"]["or_yoy_median"] == "ok"
    assert chips["coverage"]["fin_periods"] == 0
    assert chips["coverage"]["fin_missing"] == 3
    assert chips["metrics_state"] == "ok"
    for key in ("excess_20d", "excess_120d"):
        assert chips["metrics"][key] is None
        assert chips["metrics"]["reasons"][key] == "benchmark_missing"

    source.return_value = flat_daily, bench, [], zero_disclosure
    recovered = ca.map_chain_members(chain, use_cache=False)
    for key in ("excess_20d", "excess_120d"):
        assert recovered["nodes"][1]["metrics"][key] == 0
        assert recovered["nodes"][1]["metrics"]["reasons"][key] == "ok"


@pytest.mark.parametrize("failure", ["exception", "empty-daily", "empty-benchmark"])
def test_market_batch_failure_survives_api_and_can_be_retried(inputs, failure, monkeypatch):
    from api.chains_api import get_chain_analysis

    chain, _, _ = inputs
    source = ca.industry_data.market_inputs
    original = source.return_value
    daily, bench, mv, indicators = original
    if failure == "exception":
        source.side_effect = RuntimeError("raw query error")
    else:
        source.return_value = (
            [] if failure == "empty-daily" else daily,
            [] if failure == "empty-benchmark" else bench,
            mv,
            indicators,
        )
    monkeypatch.setattr(ca, "get_chain", lambda chain_id: chain)
    failed = asyncio.run(get_chain_analysis(chain["chain_id"]))
    assert failed["metrics_status"] == "load_failed"
    assert "行情批量查询" in failed["metrics_error"]
    assert "raw query error" not in failed["metrics_error"]
    for node in failed["nodes"]:
        assert node["metrics_state"] == "load_failed"
        assert node["metrics"] is None
        assert all(node["coverage"][key] is None for key in (
            "constituents", "trading_days", "fin_periods", "fin_missing",
        ))
    assert failed["nodes"][0]["coverage"]["members"] == 3
    source.side_effect = None
    source.return_value = original
    restored = asyncio.run(get_chain_analysis(chain["chain_id"]))
    assert restored["metrics_status"] == "ok"
    assert restored["nodes"][0]["metrics_state"] == "ok"
    assert source.call_count == 2


def test_chain_mention_errors_are_not_zero_and_transient_errors_can_be_retried(inputs):
    chain, _, _ = inputs
    source = Mock(side_effect=[None, RuntimeError("query failed"), 0, 3, 1, 0])
    ca.industry_data.chain_mentions = source
    result = ca.map_chain_members(chain)
    assert [(n["chain_mentions"], n["chain_mentions_state"]) for n in result["nodes"]] == [
        (None, "unavailable"), (None, "load_failed"), (0, "ok"),
    ]
    restored = ca.map_chain_members(chain)
    assert [n["chain_mentions"] for n in restored["nodes"]] == [3, 1, 0]


def test_mention_repository_distinguishes_missing_table_from_failed_query(monkeypatch):
    from storage.repositories import industry_data as repo

    pg = Mock()
    client = Mock()
    client.__enter__ = Mock(return_value=pg)
    client.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(repo, "PgClient", lambda **kwargs: client)
    pg.fetch_one.side_effect = [UndefinedTable(), RuntimeError("failed"), {"c": 0}]
    assert repo.chain_mentions(["服务器"]) is None
    assert client.__exit__.call_args.args[0] is UndefinedTable
    with pytest.raises(RuntimeError, match="failed"):
        repo.chain_mentions(["服务器"])
    assert repo.chain_mentions(["服务器"]) == 0
