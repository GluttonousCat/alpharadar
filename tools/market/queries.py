"""Read-only market queries used by API/Agent clients; no provider network I/O."""

import re
from storage.repositories.market import read_bars, latest_daily_date as latest_daily_date
from storage.repositories.market import stock_industries as _stock_industries
from storage.repositories.stock_dictionary import search_stocks as _search_stocks
from storage.repositories.trend import snapshot_signals


_MATCHES = ("code", "symbol", "name", "alias", "name_prefix", "alias_prefix",
            "name_contains", "alias_contains")
_SCREEN_FIELDS = ("name", "state", "eligible", "score", "pattern_label")


def search_stocks(term: str, limit: int = 10, run_id: str | None = None):
    normalized = "".join(term.split()).upper()
    if not normalized or len(term) > 32 or not 1 <= limit <= 20:
        raise ValueError("请输入 1–32 个字符的股票名称或代码，返回数量应为 1–20")
    escaped = re.sub(r"([\\%_])", r"\\\1", normalized)
    matches = _search_stocks(escaped, limit + 1)
    rows = matches[:limit]
    snapshot = snapshot_signals(run_id, [row["ts_code"] for row in rows])
    items = []
    for row in rows:
        signal = snapshot["signals"].get(row["ts_code"])
        screen = {key: (signal or {}).get(key) for key in _SCREEN_FIELDS}
        screen["in_snapshot"] = signal is not None
        item = dict(row)
        item["match"] = _MATCHES[item.pop("rank")]
        items.append({**item, "screen": screen})
    return {"query": term, "items": items, "truncated": len(matches) > limit,
            "run_id": snapshot["run_id"], "as_of": snapshot["as_of"]}


def stock_industries():
    return {
        "data": {row["ts_code"]: row["industry_l2"] for row in _stock_industries()},
        "classification": "申万二级行业",
        "scope": "current",
    }


def query_intraday(
    code: str,
    start: str = "2026-01-01",
    end: str = "2026-12-31",
    period: int = 60,
    limit: int = 1000,
):
    validate_intraday_request(code, start, end, period)
    return read_bars(code.upper(), start, end, period, limit)


def validate_intraday_request(code: str, start: str, end: str, period: int = 60):
    if not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code.upper()):
        raise ValueError("股票代码必须包含SH/SZ/BJ后缀")
    if period not in (5, 15, 30, 60):
        raise ValueError("unsupported minute period")
    from datetime import date

    if date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError("开始日期晚于结束日期")
