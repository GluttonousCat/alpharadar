"""Offline transaction checks for paired research publications."""

from copy import deepcopy
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from storage.pg import PgPool
from storage.repositories import backtest
from tools.market.backtest_data import publish_suite


@pytest.fixture
def reports():
    return [
        dict(run_id=str(UUID(int=i)), suite_id=str(UUID(int=9)), strategy_id="growth",
             timeframe="60F", start="2026-01-01", end="2026-12-09", universe_mode=mode,
             trades=[{"pnl": 2 * i}, {"pnl": i}])
        for i, mode in ((2, "combined"), (1, "main"))
    ]


@pytest.fixture
def db(monkeypatch):
    # Exercise PgClient's actual transaction handling with an offline connection.
    conn = MagicMock(closed=False)
    conn.cursor.return_value.rowcount = 1
    monkeypatch.setattr(PgPool, "_pool", MagicMock())
    monkeypatch.setattr(PgPool, "get_conn", MagicMock(return_value=conn))
    monkeypatch.setattr(PgPool, "put_conn", MagicMock())
    monkeypatch.setattr(backtest.PgClient, "fetch_all", MagicMock(return_value=[]))
    monkeypatch.setattr(backtest, "execute_values", MagicMock())
    return conn


def test_suite_publishes_both_reports_in_order_with_one_commit(db, reports):
    publish_suite(reports)
    PgPool.get_conn.assert_called_once()
    db.commit.assert_called_once()
    writes = backtest.execute_values.call_args_list
    assert len(writes) == 2
    for index, report in enumerate(reports):
        call = writes[index]
        assert call.args[0] is db.cursor.return_value
        assert [(run, n, t.adapted) for run, n, t in call.args[2]] == [
            (report["run_id"], i, trade) for i, trade in enumerate(report["trades"], 1)
        ]


def test_second_report_failure_rolls_back_both(db, reports):
    backtest.execute_values.side_effect = [None, RuntimeError("trade failure")]
    with pytest.raises(RuntimeError, match="trade failure"):
        publish_suite(reports)
    db.commit.assert_not_called()
    assert db.rollback.call_count == 2  # pool health check, then failed transaction


def test_existing_run_cannot_receive_trades_from_another_suite(db, reports, monkeypatch):
    monkeypatch.setattr(backtest.PgClient, "execute", MagicMock(side_effect=[1, 1, 0]))
    with pytest.raises(ValueError, match="run_id"):
        publish_suite(reports)
    backtest.execute_values.assert_called_once()
    db.commit.assert_not_called()
    assert db.rollback.call_count == 2


@pytest.mark.parametrize("change", ["none", "partial", "payload", "trade_order"])
def test_replay_requires_the_same_pair_and_ordered_trades(db, reports, change):
    stored = deepcopy(reports)
    if change == "partial":
        stored.pop()
    elif change == "payload":
        stored[0]["strategy_id"] = "earlier"
    elif change == "trade_order":
        stored[1]["trades"].reverse()
    backtest.PgClient.fetch_all.return_value = [
        dict(run_id=r["run_id"], trades=r.pop("trades"), payload=r) for r in reversed(stored)
    ]
    if change == "none":
        publish_suite(reports)
    else:
        with pytest.raises(ValueError, match="differs"):
            publish_suite(reports)
    backtest.execute_values.assert_not_called()
    assert db.cursor.return_value.execute.call_count == 2  # health check and suite lock only


def test_invalid_suite_rejected_before_connecting(db, reports):
    first, second = reports
    for invalid in ([], [first], [first, second, first], [first, first],
                    [first, dict(second, suite_id=str(UUID(int=8)))],
                    [first, dict(second, trades=None)], [first, {}]):
        with pytest.raises(ValueError):
            publish_suite(invalid)
    PgPool.get_conn.assert_not_called()
