from skills.trend.intraday_followup import _change


def test_absence_and_missing_do_not_read_as_lost_signal():
    assert _change("candidate", None, {}, None) is None
    assert _change("candidate", "data_missing", {}, None) is None
    assert _change("candidate", "filtered", {}, None) == "退出盘中观察"
    assert _change("filtered", "candidate", {}, {}) == "转入盘中观察"
    old = {"trend60": {"origin": "2026-11-19T10:30:00"}}
    new = {"trend60": {"origin": "2026-11-19 11:30:00"}}
    assert _change("candidate", "candidate", old, new) == "60F 结构起点更新"

