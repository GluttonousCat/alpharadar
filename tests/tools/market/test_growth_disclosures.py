from datetime import date
from unittest.mock import MagicMock

import pandas as pd
import pytest

from storage.repositories import backtest
from tools.market.backtest_data import growth_disclosures


def _source(monkeypatch, rows):
    pg = MagicMock()
    pg.fetch_df.return_value = pd.DataFrame(
        rows, columns=["ts_code", "end_date", "ann_date", "f_ann_date", "revenue", "net_profit"]
    )
    factory = MagicMock()
    factory.return_value.__enter__.return_value = pg
    monkeypatch.setattr(backtest, "PgClient", factory)
    return factory, pg


def test_disclosures_match_same_period_and_company_with_disclosure_lag(monkeypatch):
    factory, pg = _source(monkeypatch, [
        ("A", "2025-09-30", "2025-10-21", "2025-10-26", 120, 9),
        ("B", "2024-09-30", "2024-10-21", "2024-10-20", 200, 16),
        ("A", "2024-06-30", "2024-08-01", "2024-08-01", 90, 11),
        ("A", "2024-09-30", "2024-10-22", "2024-10-22", 100, 10),
        ("B", "2025-09-30", "2025-10-22", "2025-10-20", 220, 20),
        ("A", "2025-12-31", "2026-03-25", "2026-04-01", 200, 10),
    ])
    result = growth_disclosures("2026-01-05", "2026-03-31").set_index("ts_code")
    assert list(result.index) == ["A", "B"]
    assert result.loc["A", "ann_date"] == pd.Timestamp("2025-10-26")
    assert result.loc["B", "ann_date"] == pd.Timestamp("2025-10-22")
    assert result.revenue_yoy_pct.tolist() == pytest.approx([20., 10.])
    assert result.profit_yoy_pct.tolist() == pytest.approx([-10., 25.])
    factory.assert_called_once_with(read_only=True)
    sql, args = pg.fetch_df.call_args.args
    assert "report_type='1'" in sql and "2026" not in sql
    assert args == (date(2026, 1, 5), date(2026, 3, 31), date(2026, 3, 31))


def test_missing_or_late_values_cannot_supply_growth(monkeypatch):
    _source(monkeypatch, [
        ("A", "2024-09-30", "2024-10-22", "2026-02-01", 100, 10),
        ("A", "2025-09-30", "2025-10-22", "2025-10-22", 120, 12),
        ("B", "2024-09-30", "2024-10-22", "2024-10-22", 0, -5),
        ("B", "2025-09-30", "2025-10-22", "2025-10-22", 112, 50),
        ("C", "2025-09-30", "2025-10-22", None, 100, 10),
        ("D", "2025-09-30", "2025-09-01", "2025-09-01", 10, 20),
        ("E", "2025-09-30", "2025-10-22", "2025-10-22", None, 10),
    ])
    result = growth_disclosures("2026-01-05", "2026-12-09")
    assert result.ts_code.tolist() == ["A", "B", "E"]
    assert result[["revenue_yoy_pct", "profit_yoy_pct"]].isna().all().all()
    assert pd.isna(result.iloc[-1].revenue)


def test_empty_or_reversed_disclosure_window(monkeypatch):
    factory, _ = _source(monkeypatch, [])
    with pytest.raises(ValueError, match="window"):
        growth_disclosures("2026-01-02", "2026-01-01")
    factory.assert_not_called()
    assert growth_disclosures("2026-01-01", "2026-01-02").empty
