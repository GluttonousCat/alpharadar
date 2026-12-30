"""Minute bars are served from PG, never fetched from suppliers in HTTP requests."""

import asyncio
import re
from time import perf_counter
from datetime import date
from uuid import UUID, uuid4
from typing import Annotated, Literal
from fastapi import APIRouter, Header, HTTPException, Path, Query
from core.logger import get_logger
from tools.market.limit_snapshots import limit_dashboard
from tools.market.queries import query_intraday, search_stocks, stock_industries
from skills.trend.closing_review import closing_review
from skills.trend.screen_version import is_release_config
from skills.trend.service import dashboard, freshness
from skills.trend.chart_history import stock_chart as stock_detail
from skills.trend.tracking import follow_up, follow_up_chart
from skills.trend.episodes import episode_detail, episode_tracking
from skills.trend.tracking_timing import TrackingTiming
from skills.trend.intraday import dashboard as intraday_dashboard, chart as intraday_chart
from skills.trend.intraday import half_probe_chart

market_router = APIRouter(prefix="/api/v1/market", tags=["market"])
logger = get_logger(__name__)
_MISSING_SNAPSHOT = "尚未生成趋势快照，请运行 python -m workflows.market.scan_trend"


def _validate_stock_code(code: str):
    if not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code):
        raise HTTPException(422, "股票代码必须包含SH/SZ/BJ后缀")


@market_router.get("/stocks/search")
async def market_stock_search(
    q: Annotated[str, Query(min_length=1, max_length=32)],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
    run_id: UUID | None = None,
):
    if not q.strip():
        raise HTTPException(422, "股票名称或代码不能为空")
    return await asyncio.to_thread(search_stocks, q, limit, str(run_id) if run_id else None)


@market_router.get("/industries")
async def market_industries():
    """Current SW level-2 display metadata; not historical signal inputs."""
    return await asyncio.to_thread(stock_industries)


@market_router.get("/closing-review")
async def market_closing_review(trade_date: date | None = None):
    try:
        return await asyncio.to_thread(closing_review, trade_date)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@market_router.get("/limit-board")
async def market_limit_board(trade_date: date | None = None):
    try:
        return await asyncio.to_thread(limit_dashboard, trade_date)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


def _project_list(report, excluded):
    """Strip only top-level row fields, leaving shared snapshots intact."""
    return {**report, "data": [
        {key: value for key, value in row.items() if key not in excluded}
        for row in report["data"]
    ]}


@market_router.get("/intraday")
async def market_intraday():
    result = await asyncio.to_thread(intraday_dashboard)
    if not result:
        return {"data": [], "as_of": None, "note": "尚未发布盘中观察结果，等待离线采集与扫描完成"}
    return _project_list(result, {"evidence", "observed_at", "today_bars", "reason"})


@market_router.get("/half-probes/{code}")
async def market_half_probe_chart(code: str, run_id: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}_(1000|1030|1100|1130|1330|1400|1430|1500)$"), at: str = Query(max_length=19)):
    _validate_stock_code(code)
    try:
        return await asyncio.to_thread(half_probe_chart, code, run_id, at)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@market_router.get("/intraday/{code}")
async def market_intraday_chart(code: str, run_id: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}_(1030|1130|1400|1500)$"), timeframe: Literal["1D", "60F", "30F"] = "60F"):
    _validate_stock_code(code)
    try:
        return await asyncio.to_thread(intraday_chart, code, run_id, timeframe)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


async def _timed_tracking(view, requested, request_id, read, *args, **kwargs):
    # The browser can correlate a timeout even when no response headers arrive.
    if not re.fullmatch(r"[0-9a-f]{32}", request_id or ""):
        request_id = uuid4().hex
    timing = TrackingTiming()
    result = None
    try:
        result = await asyncio.to_thread(timing.run, read, *args, **kwargs)
        result = {**result, "request_id": request_id}
    finally:
        stage = timing.stage
        try:
            timings = timing.finish()
            if result is not None:
                result.update(stage_timings=timings, stage_counts=timing.counts)
            logger.info("信号跟踪 request_id=%s view=%s cohort=%s requested=%s as_of=%s "
                        "status=%s last_stage=%s stage_ms=%s counts=%s",
                        request_id, view, timing.cohort, requested, timing.as_of,
                        "ok" if result is not None else "error", stage, timings, timing.counts)
        except Exception:
            # Diagnostics must never replace the business result or exception.
            pass
    return result


@market_router.get("/tracking")
async def signal_tracking(signal_date: date | None = None,
                          x_request_id: Annotated[str | None, Header()] = None):
    try:
        return await _timed_tracking("daily", signal_date, x_request_id, follow_up, signal_date)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@market_router.get("/tracking/episodes")
async def signal_episodes(view: Literal["active", "archive"] = "active",
                          cohort: Annotated[str | None, Query(pattern=r"^(latest|\d{4}-\d{2}-\d{2})$")] = None,
                          x_request_id: Annotated[str | None, Header()] = None):
    try:
        return await _timed_tracking(view, cohort, x_request_id, episode_tracking, view, cohort=cohort, compact=True)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@market_router.get("/tracking/episodes/{episode_id}")
async def signal_episode_detail(
    episode_id: Annotated[str, Path(pattern=r"^[0-9a-f]{24}$")],
    ts_code: str, as_of: date, snapshot_id: Annotated[str, Query(pattern=r"^[0-9a-f]{24}$")],
):
    _validate_stock_code(ts_code)
    try:
        return await asyncio.to_thread(episode_detail, episode_id, ts_code, as_of, snapshot_id)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@market_router.get("/tracking/{code}")
async def signal_tracking_chart(
    code: str, run_id: UUID, timeframe: Literal["1D", "60F"] = "1D",
):
    _validate_stock_code(code)
    try:
        return await asyncio.to_thread(follow_up_chart, code, str(run_id), timeframe)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@market_router.get("/freshness")
async def market_freshness():
    """Warehouse, published cutoff and background progress; never fetch providers."""
    return await asyncio.to_thread(freshness)


@market_router.get("/dashboard")
async def trend_dashboard(min_numeric_score: int | None = Query(
    default=None, ge=0, le=100, description="仅对 JSON 数字评分预筛。历史格式由客户端按原规则处理。",
)):
    started = perf_counter()
    result = await asyncio.to_thread(dashboard, min_numeric_score=min_numeric_score)
    if result is None:
        raise HTTPException(503, _MISSING_SNAPSHOT)
    logger.info("行情看板快照读取 min_score=%s rows=%d elapsed_ms=%.1f",
                min_numeric_score, len(result["data"]), (perf_counter() - started) * 1000)
    return _project_list(result, {"evidence", "screen_events", "observed_at", "auction_limit"})


@market_router.get("/dashboard/{code}")
async def trend_stock(
    code: str, run_id: UUID | None = None, timeframe: Literal["60F", "1D"] = "60F"
):
    _validate_stock_code(code)
    snapshot = await asyncio.to_thread(
        dashboard, str(run_id) if run_id else None, False
    )
    if snapshot is None:
        raise HTTPException(503, _MISSING_SNAPSHOT)
    if timeframe == "1D" and "1D" not in snapshot["metadata"].get("timeframes", {}):
        raise HTTPException(404, "该历史快照尚未计算日K策略")
    cutoff = (
        snapshot["metadata"]
        .get("timeframes", {})
        .get(timeframe, {})
        .get("as_of", snapshot["as_of"])
    )
    config = snapshot["metadata"]["config"]
    if is_release_config(config):
        from tools.market.trend_data import load_dashboard
        from skills.trend.release_screen import chart_config
        source = await asyncio.to_thread(load_dashboard, snapshot["run_id"], code=code)
        if not source:
            raise HTTPException(404, "该快照已不可用")
        config = chart_config(config, next(iter(source["data"]), {}), snapshot["run_id"])
    return await asyncio.to_thread(
        stock_detail,
        code,
        snapshot["metadata"]["start"],
        cutoff,
        config,
        timeframe,
    )


@market_router.get("/bars")
async def bars(
    code: str = Query(pattern=r"^\d{6}\.(SH|SZ|BJ)$"),
    start: date = date(2026, 1, 1),
    end: date = date(2026, 12, 31),
    period: int = 60,
    limit: int = Query(default=1000, ge=1, le=1000),
):
    if period not in (5, 15, 30, 60) or start > end:
        raise HTTPException(422, "周期或日期范围不合法")
    frame = await asyncio.to_thread(
        query_intraday, code, str(start), str(end), period, limit
    )
    # PG NUMERIC remains decimal text, avoiding silent rounding in serialization.
    import json
    import pandas as pd

    data = frame.astype(object).where(pd.notna(frame), None).to_dict(orient="records")
    return {
        "columns": list(frame.columns),
        "data": json.loads(json.dumps(data, default=str)),
        "rows": len(frame),
        "time_zone": "Asia/Shanghai",
        "volume_unit": "share",
        "amount_unit": "CNY",
    }
