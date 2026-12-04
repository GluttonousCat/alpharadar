
import pandas as pd

from skills.quant.stop_orders import StopBar, stop_reference


def native(stock):
    rows = []
    for i, day in enumerate(stock.times.normalize()):
        for hour, minute in [(10, 30), (11, 30), (14, 0), (15, 0)]:
            rows.append(
                dict(
                    bar_end=day + pd.Timedelta(hours=hour, minutes=minute),
                    adjustment="none",
                    **{
                        k: stock.data[k][i]
                        for k in ("open", "high", "low", "close", "volume")
                    },
                )
            )
    return pd.DataFrame(rows)


def test_gap_touches_and_activated_orders_never_guarantee_the_stop_price():
    end = pd.Timestamp("2026-01-06T10:30")
    assert stop_reference(StopBar(end, 9, 8.8, 1e6), 9.8) == 9
    assert stop_reference(StopBar(end, 10, 9.7, 1e6), 9.8) == 9.8
    assert stop_reference(StopBar(end, 10, 9.9, 1e6), 9.8) is None
    assert stop_reference(StopBar(end, 10, 9.9, 1e6), 9.8, True) == 10

