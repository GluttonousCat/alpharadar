
import pytest

from skills.quant.stop_orders import (
    IntradayProtection,
    completed_bar_protection,
)
from tests.skills.quant.test_tranches import fixture, config
from skills.quant.tranche_engine import simulate


def test_completed_close_must_meet_both_progress_gates_and_only_raise_the_stop():
    p = dict(stop=9.8, first_price=10, initial_risk=0.2)
    policy = IntradayProtection(0.5, 1.5)
    assert completed_bar_protection(p, 10.12, 10.01, policy) == 9.8
    assert completed_bar_protection(p, 10.2, 10.01, policy) == 10.01
    assert completed_bar_protection({**p, "stop": 10.1}, 10.2, 10.01, policy) == 10.1
    with pytest.raises(ValueError):
        completed_bar_protection(p, float("nan"), 10.01, policy)


def test_intraday_policy_cannot_run_without_explicit_execution_quotes():
    stock, clock = fixture([10, 10.3, 10.4])
    with pytest.raises(ValueError, match="显式"):
        simulate(
            [stock],
            clock,
            "swing_60f_v8",
            config(),
            intraday_protection=IntradayProtection(),
        )


def test_protection_is_invariant_to_an_adjusted_price_basis_change():
    policy = IntradayProtection(0.5, 1)
    p = dict(stop=9.8, first_price=10, initial_risk=0.2)
    factor = 0.987654321
    expected = completed_bar_protection(p, 10.2, 10.01, policy)
    actual = completed_bar_protection(
        {k: v * factor for k, v in p.items()}, 10.2 * factor, 10.01 * factor, policy
    )
    assert actual == pytest.approx(expected * factor)
