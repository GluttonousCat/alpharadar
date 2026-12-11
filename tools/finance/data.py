"""Financial data operations shared by skills and protocol adapters."""

from storage.repositories import financial as repo
from storage.repositories.financial import (
    stock_profile_row,
    daily_bars_frame,
    valuation_history,
    dividend_history,
    audit_history,
    cashflow_history,
    dupont_history,
    share_history,
    risk_inputs,
    main_business,
    top_holders,
    industry_members,
    industry_financials,
    disclosures_on,
    stock_disclosures,
    verification_forecasts,
    forecast_actuals,
    FORECAST_ACTUAL,
    stock_name,
    holder_snapshot,
)
from tools.finance.forecast_rows import merge_forecast_candidates

__all__ = [
    "stock_profile_row",
    "daily_bars_frame",
    "valuation_history",
    "dividend_history",
    "audit_history",
    "cashflow_history",
    "dupont_history",
    "share_history",
    "risk_inputs",
    "sell_side_forecasts",
    "main_business",
    "top_holders",
    "industry_members",
    "industry_financials",
    "disclosures_on",
    "stock_disclosures",
    "verification_forecasts",
    "forecast_actuals",
    "FORECAST_ACTUAL",
    "alpha_inputs",
    "stock_name",
    "forecast_context",
    "holder_snapshot",
]


def sell_side_forecasts(ts_code, days, *, name=None):
    return merge_forecast_candidates(repo.sell_side_candidates(ts_code, name, days), ts_code, name)


def _forecast_divergence_rows(rows):
    # The divergence direction compares older reports with more recent ones.
    return sorted(
        rows,
        key=lambda row: (row["publish_date"] is None, str(row["publish_date"]), row["report_id"]),
    )


def forecast_context(ts_code, name):
    candidates, views = repo.forecast_context_candidates(ts_code, name)
    rows, _ = merge_forecast_candidates(candidates, ts_code, name)
    recent = sorted(rows, key=lambda row: row["forecast_period"] or "", reverse=True)[:20]
    return _forecast_divergence_rows(rows), recent, views


def alpha_inputs(ts_code, name):
    candidates, momentum, valuation, views = repo.alpha_input_candidates(ts_code, name)
    rows, _ = merge_forecast_candidates(candidates, ts_code, name)
    return _forecast_divergence_rows(rows), momentum, valuation, views
