"""Evaluate closed native bars on the execution series' adjustment basis."""

from dataclasses import replace

import pandas as pd

from skills.quant.prepare import swing_frame
from skills.quant.tranches import PLAN_532
from skills.trend.swing import ENTRY_PROFILES
from skills.trend.volume_trend import hourly_trend_signals, setup_risk_caps


def evaluate_volume_trend(hour, half, market, frozen):
    if hour.empty:
        return None, "没有原生60F"
    adjusted_hour, issue = swing_frame(hour, frozen)
    if issue:
        return None, issue
    if half.empty:
        adjusted_half = adjusted_hour.iloc[:0]
    else:
        adjusted_half, issue = swing_frame(half, frozen)
        if issue:
            return None, issue.replace("60F", "30F")
    return hourly_trend_signals(adjusted_hour, adjusted_half, market), None


def daily_orders(frame, stock, *, max_entry_risk_pct=PLAN_532.base.max_entry_risk_pct):
    """One end-of-day order per day and evidence arm, from completed 60F volume-trend evidence."""
    evidence = frame.set_index("bar_end").copy()
    day = evidence.index.normalize()
    valid_slots = set(pd.to_timedelta(["10:30:00", "11:30:00", "14:00:00", "15:00:00"]))
    offsets = pd.Series(evidence.index - day, index=day)
    complete = offsets.groupby(level=0).agg(
        lambda slots: len(slots) == 4 and set(slots) == valid_slots
    )
    groups = evidence.groupby(day)
    evidence["eod_close"] = groups.close.transform("last")
    # Only later bars can invalidate a stop first known at the signal close.
    intraday_min = evidence.low.iloc[::-1].groupby(day[::-1]).cummin().iloc[::-1]
    future_low = intraday_min.groupby(day).shift(-1)
    closing_risk = 100 * (1 - evidence.support / evidence.eod_close)
    caps = setup_risk_caps(evidence.setup, max_entry_risk_pct)
    amount = (
        pd.Series(stock.data["amount"], index=stock.times.normalize())
        .rolling(20)
        .mean()
    )
    profile = ENTRY_PROFILES["balanced"]
    possible = (
        evidence.setup.isin(["reversal", "pullback"])
        & evidence.support.gt(0) & evidence.risk_pct.gt(0) & evidence.risk_pct.le(caps)
        & day.map(complete)
        & (day.map(amount) >= profile.min_daily_amount)
        & (future_low.isna() | future_low.gt(evidence.support))
        & evidence.eod_close.ge(groups.ma8.transform("last"))
        & evidence.eod_close.ge(evidence.close - 0.5 * evidence.atr)
        & closing_risk.gt(0)
        & closing_risk.le(caps)
    )
    market_ok = evidence.market_state.isin(["strong", "neutral"])
    masks = dict(
        hourly=possible,
        hourly_30f=possible & evidence.confirmed_30f,
        hourly_market=possible & market_ok,
        hourly_30f_market=possible & evidence.eligible,
    )
    result = {}
    for arm, mask in masks.items():
        selected = evidence.loc[mask].groupby(day[mask]).tail(1)
        orders = []
        for row in selected.itertuples():
            i = stock.times.get_loc(row.Index.normalize() + pd.Timedelta(hours=15))
            orders.append(
                dict(
                    i=int(i),
                    family="base_rebound"
                    if row.setup == "reversal"
                    else "trend_pullback",
                    preferred=True,
                    leg=row.Index.isoformat(),
                    stop=float(row.support),
                    score=-float(row.risk_pct),
                    evidence=dict(
                        trigger=row.Index.isoformat(),
                        market=row.market_state,
                        confirmed_30f=bool(row.confirmed_30f),
                    ),
                )
            )
        result[arm] = replace(stock, signals=orders)
    return result
