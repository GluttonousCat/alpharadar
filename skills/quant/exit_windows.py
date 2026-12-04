"""Staged-exit windows: profit targets, break-even protection and minimum trend holding."""

from dataclasses import replace


# Targets, break-even threshold and minimum duration before a structural exit.
EXIT_WINDOWS = {
    "original": None,
    "ride": ((8, 14, 5), (5, 9, 4), 5),
    "patient": ((9, 16, 6), (6, 10, 4), 6),
    "early_lock": ((6, 10, 3), (4, 7, 2), 4),
    "quick_harvest": ((5, 9, 3), (3, 5, 2), 3),
    "range_harvest": ((8, 12, 4), (3, 6, 2.5), 4),
    "protect_runner": ((8, 15, 3), (5, 10, 2.5), 5),
    "keep_tail": ((8, 14, 4), (6, 9, 3), 4),
}


def exit_terms(ctx, name, plan, *, max_entry_risk_pct=None):
    """Apply an exit window (and optionally a lower entry-distance ceiling) to the policies and plan."""
    if max_entry_risk_pct is not None:
        if not 0 < max_entry_risk_pct <= 10:
            raise ValueError("Invalid entry-distance ceiling")
        policies = {
            day: replace(policy, max_entry_risk_pct=max_entry_risk_pct)
            if policy.state == "full" and policy.max_entry_risk_pct == 4.0 else policy
            for day, policy in ctx.policies.items()
        }
        ctx = replace(ctx, policies=policies)
        plan = replace(plan, base=replace(plan.base, max_entry_risk_pct=max_entry_risk_pct))
    if name == "original":
        return ctx, plan
    trend, sideways, minimum = EXIT_WINDOWS[name]
    policies = {}
    for d, p in ctx.policies.items():
        if p.state not in ("full", "balanced"):
            policies[d] = p
            continue
        first, second, protect = trend if p.regime == "trend_up" else sideways
        weights = (0.4, 0.4, 0.2) if name == "keep_tail" else p.exit_weights
        policies[d] = replace(
            p,
            take_profit_pct=(first, second),
            protect_at_pct=protect,
            exit_weights=weights,
        )
    return replace(ctx, policies=policies), replace(
        plan, base=replace(plan.base, min_trend_holding_bars=minimum)
    )
