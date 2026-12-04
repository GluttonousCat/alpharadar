from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from skills.quant.online_priority import (
    OnlineConfig,
    FEATURES,
    auxiliary_outcome,
)
from tests.skills.quant.test_tranches import fixture


def record(code, i, signal, known, x, y):
    values = np.zeros(len(FEATURES))
    values[0] = x
    return (code, i, pd.Timestamp(signal), values, y, pd.Timestamp(known))


def test_auxiliary_exit_uses_next_open_and_respects_t1_and_limit_deferral():
    stock, times = fixture([10, 9.7, 9.6, 9.5])
    clock = {t: i for i, t in enumerate(times)}
    y, known = auxiliary_outcome(stock, stock.signals[0], clock)
    assert known == times[2] and y < 0
    stock.data["down_limit"][2] = stock.data["open"][2]
    _, known = auxiliary_outcome(stock, stock.signals[0], clock)
    assert known == times[3]


def test_auxiliary_label_cannot_enter_after_missing_next_session_or_use_an_unresolved_exit():
    stock, times = fixture([10, 9.7, 9.6, 9.5])
    clock = {t: i for i, t in enumerate(times)}
    indexes = [0, 2, 3]
    missing = replace(
        stock, times=times[indexes], data={k: v[indexes] for k, v in stock.data.items()}
    )
    y, known = auxiliary_outcome(missing, missing.signals[0], clock)
    assert np.isnan(y) and known == pd.Timestamp.max
    stock.data["down_limit"][2:] = stock.data["open"][2:]
    y, known = auxiliary_outcome(stock, stock.signals[0], clock)
    assert np.isnan(y) and known == pd.Timestamp.max


@pytest.mark.parametrize(
    "kwargs",
    [
        {"penalty": 0},
        {"min_samples": True},
        {"decision_max_risk_pct": 4},
        {"label_slippage": 1},
    ],
)
def test_online_configuration_rejects_invalid_or_looser_risk_parameters(kwargs):
    with pytest.raises(ValueError):
        OnlineConfig(**kwargs)
