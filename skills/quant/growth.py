"""Access, financial disclosure and pre-open priority for the v2.0 research accounts."""

from collections import defaultdict
from dataclasses import replace
from math import isfinite

import pandas as pd

from tools.market.universe import board_of, risk_name


GROWTH_BOARDS = ("创业板", "科创板")
MAX_REPORT_AGE_DAYS = 215
LIQUIDITY_YUAN = 50_000_000
PEAK_PROTECTION_TRIGGER = .05
PEAK_PROTECTION_SHARE = .5
ACCESS = {"pool": ("主板", *GROWTH_BOARDS, "北交所"),
          "main": ("主板",), "all": ("主板", *GROWTH_BOARDS)}  # Prior research accounts remain readable.


def pool_sizing(policy):
    if policy.state == "full":
        return replace(policy, entry_weights=(.7, .2, .1))
    if policy.state == "balanced":
        return replace(policy, risk_multiplier=policy.risk_multiplier * .5)
    return policy


def pool_member(member):
    """Permit all supported A-share boards before computing daily breadth and signals."""
    code = member.get("ts_code") or ""
    return (code.endswith((".SH", ".SZ", ".BJ")) and board_of(code, member.get("board")) in ACCESS["pool"]
            and not risk_name(member.get("name")))


def eligible(code, evidence, access, *, skip_banks=True):
    if access not in ACCESS:
        raise ValueError("Unknown market access")
    if access == "pool":
        # The dated name and listing checks run upstream, before signal generation.
        # Missing industry/financial data does not remove an executable proposal.
        return board_of(code, evidence.get("board")) in ACCESS[access]
    sector = evidence["resonance"]["sector"]
    if not sector or board_of(code) not in ACCESS[access]:
        return False
    return not skip_banks or not any(name in sector for name in ("银行", "城商行", "农商行"))


def priority(code, evidence, *, liquidity=LIQUIDITY_YUAN):
    """Prefer profitable growth on ChiNext/STAR. Other names retain a path to a reservation."""
    amount = evidence.get("prior_amount20")
    liquid = liquidity is not None and amount is not None and isfinite(amount) and amount >= liquidity
    preferred = board_of(code) in GROWTH_BOARDS and bool(evidence.get("growth"))
    return preferred, liquid


class GrowthScreen:
    """Only the latest period already disclosed before the signal day is eligible."""

    def __init__(self, disclosures):
        self._rows = defaultdict(list)
        for row in disclosures.sort_values("end_date", ascending=False).itertuples():
            self._rows[row.ts_code].append(row)

    def evidence(self, code, signal_time):
        day = pd.Timestamp(signal_time).normalize()
        row = next((r for r in self._rows.get(code, ()) if r.ann_date < day), None)
        if (row is None or not 0 <= (day - row.end_date).days <= MAX_REPORT_AGE_DAYS
                or not all(pd.notna(v) and isfinite(v) and v > 0 for v in (row.revenue_yoy_pct, row.net_profit))):
            return None
        growth = row.profit_yoy_pct
        return dict(end_date=str(row.end_date.date()), ann_date=str(row.ann_date.date()),
                    revenue_yoy_pct=row.revenue_yoy_pct, net_profit=row.net_profit,
                    profit_yoy_pct=growth if pd.notna(growth) and isfinite(growth) else None)

    def ranked(self, proposals, stamp, access, *, prefer_growth=True, liquidity=LIQUIDITY_YUAN):
        """Rank one close before funds or slots are reserved. Preserve the underlying bid and stop."""
        ranked = []
        for code, signal in proposals:
            if not eligible(code, signal["evidence"], access):
                continue
            proof = self.evidence(code, stamp)
            evidence = dict(signal["evidence"], growth=proof, style="营收增长且盈利" if proof else "其他机会")
            preferred, liquid = priority(code, evidence, liquidity=liquidity)
            order = (not (preferred and prefer_growth), not liquid, -signal["score"], code)
            ranked.append((order, code, dict(signal, evidence=evidence)))
        ranked.sort(key=lambda row: row[0])
        return [(code, dict(signal, score=-rank)) for rank, (_, code, signal) in enumerate(ranked)]
