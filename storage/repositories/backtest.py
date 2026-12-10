"""Quant SQL boundary. No provider calls, calculation, or request-time DDL."""

from uuid import UUID

from psycopg2.extras import Json, execute_values
from storage.pg import PgClient


def input_dates(start, end):
    with PgClient(read_only=True) as pg:
        days = pg.fetch_all(
            "SELECT cal_date FROM stock.trade_calendar WHERE exchange='SSE' AND is_open=1 AND cal_date BETWEEN %s AND %s ORDER BY cal_date",
            (start, end),
        )
        limits = pg.fetch_all(
            "SELECT DISTINCT trade_date FROM stock.daily_price_limit WHERE trade_date BETWEEN %s AND %s",
            (start, end),
        )
        daily = pg.fetch_all(
            "SELECT DISTINCT trade_date FROM stock.daily WHERE trade_date BETWEEN %s AND %s",
            (start, end),
        )
    return (
        [r["cal_date"] for r in days],
        {r["trade_date"] for r in limits},
        {r["trade_date"] for r in daily},
    )


def workspace_availability():
    with PgClient(read_only=True) as pg:
        return pg.fetch_one("""SELECT
            (SELECT max(trade_date) FROM stock.daily_price_limit) AS price_limits,
            (SELECT max(trade_date) FROM stock.daily) AS daily,
            (SELECT max(trade_date) FROM stock.adj_factor) AS factors,
            (SELECT max(bar_end)::date FROM stock.intraday_bar
              WHERE interval_minutes=60 AND source='akshare-sina' AND adjustment='none') AS minute"""
        )


def save_limits(frame):
    with PgClient() as pg:
        return pg.upsert_df(
            frame, "stock", "daily_price_limit", ["ts_code", "trade_date"]
        )


def save_daily(frame):
    with PgClient() as pg:
        return pg.upsert_df(frame, "stock", "daily", ["trade_date", "ts_code"])


def quotes(codes, start, end, timeframe):
    interval = {"30F": 30, "60F": 60}.get(timeframe)
    if interval is None and timeframe != "1D":
        raise ValueError(f"Unsupported quote timeframe: {timeframe}")
    with PgClient(read_only=True) as pg:
        if interval is not None:
            return pg.fetch_df_stream(
                """SELECT b.ts_code,b.bar_end,b.open,b.high,b.low,b.close,b.volume,b.amount,
                f.adj_factor,l.up_limit,l.down_limit
                FROM stock.intraday_bar b LEFT JOIN stock.adj_factor f ON f.ts_code=b.ts_code AND f.trade_date=b.bar_end::date
                LEFT JOIN stock.daily_price_limit l ON l.ts_code=b.ts_code AND l.trade_date=b.bar_end::date
                WHERE b.ts_code=ANY(%s) AND b.interval_minutes=%s AND b.source='akshare-sina' AND b.adjustment='none'
                AND b.bar_end >= %s::date AND b.bar_end < %s::date + interval '1 day'
                ORDER BY b.ts_code,b.bar_end""",
                (codes, interval, start, end),
            )
        return pg.fetch_df_stream(
            """SELECT d.ts_code,d.trade_date::timestamp+interval '15 hours' AS bar_end,
            d.open,d.high,d.low,d.close,d.vol*100 AS volume,d.amount*1000 AS amount,
            f.adj_factor,l.up_limit,l.down_limit FROM stock.daily d
            LEFT JOIN stock.adj_factor f USING(ts_code,trade_date)
            LEFT JOIN stock.daily_price_limit l USING(ts_code,trade_date)
            WHERE d.ts_code=ANY(%s) AND d.trade_date BETWEEN %s AND %s AND d.vol>0
            ORDER BY d.ts_code,d.trade_date""",
            (codes, start, end),
        )


def benchmarks(start, end):
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT ts_code,trade_date,close FROM stock.index_daily WHERE ts_code IN ('000300.SH','000852.SH') AND trade_date BETWEEN %s AND %s ORDER BY trade_date",
            (start, end),
        )


def income_disclosures(start, end):
    """Read consolidated YTD statements, including warm-up and prior-year comparables."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_df(
            """SELECT ts_code, end_date, ann_date, f_ann_date, revenue, n_income_attr_p AS net_profit
               FROM fin.income
               WHERE report_type='1' AND right(ts_code, 3) IN ('.SH', '.SZ')
                 AND end_date BETWEEN %s::date - interval '2 years' AND %s::date
                 AND greatest(ann_date, f_ann_date) <= %s::date
               ORDER BY ts_code, end_date""",
            (start, end, end),
        )


def observed_dates(codes, end):
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(
            """SELECT ts_code,min(fetched_at AT TIME ZONE 'Asia/Shanghai') AS observed_at
            FROM stock.index_membership_snapshot WHERE ts_code=ANY(%s) AND as_of_date<=%s AND source='tushare' GROUP BY ts_code""",
            (codes, end),
        )
    return {r["ts_code"]: r["observed_at"] for r in rows}


def publish(result, trade_page_size=500):
    """Publish atomically; allow smaller transport batches for nested fill data."""
    if type(trade_page_size) is not int or not 1 <= trade_page_size <= 500:
        raise ValueError("trade_page_size must be 1..500")
    with PgClient() as pg:
        _insert_report(pg, result, trade_page_size)


def _insert_report(pg, result, trade_page_size, *, require_new=False):
    payload = {k: v for k, v in result.items() if k != "trades"}
    inserted = pg.execute(
        """INSERT INTO stock.backtest_run(
               run_id,suite_id,strategy_id,timeframe,start_date,end_date,universe_mode,payload)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(run_id) DO NOTHING""",
        (result["run_id"], result["suite_id"], result["strategy_id"], result["timeframe"],
         result["start"], result["end"], result["universe_mode"], Json(payload)),
    )
    if require_new and inserted == 0:
        raise ValueError("Backtest run_id already belongs to another report")
    if result["trades"]:
        execute_values(
            pg.cur,
            "INSERT INTO stock.backtest_trade(run_id,trade_no,payload) VALUES %s ON CONFLICT(run_id,trade_no) DO NOTHING",
            [(result["run_id"], i, Json(t)) for i, t in enumerate(result["trades"], 1)],
            page_size=trade_page_size,
        )


def publish_suite(reports):
    """Append a pair in one transaction. Only an identical replay is a no-op."""
    reports = tuple(reports)
    required = {"run_id", "suite_id", "strategy_id", "timeframe", "start", "end",
                "universe_mode", "trades"}
    if len(reports) != 2 or any(
        not isinstance(r, dict) or not required.issubset(r) or not isinstance(r["trades"], list)
        for r in reports
    ):
        raise ValueError("Expected two complete backtest reports with ordered trades")
    suites = {str(UUID(str(r["suite_id"]))) for r in reports}
    by_run = {str(UUID(str(r["run_id"]))): r for r in reports}
    if len(suites) != 1 or len(by_run) != 2:
        raise ValueError("Reports must share one suite_id and have distinct run_ids")

    suite_id = suites.pop()
    with PgClient() as pg:
        # Two publishers could otherwise both observe an empty suite with different run IDs.
        pg.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("backtest:" + suite_id,))
        existing = pg.fetch_all(
            """SELECT r.run_id::text, r.payload, COALESCE((
                   SELECT jsonb_agg(t.payload ORDER BY t.trade_no)
                   FROM stock.backtest_trade t WHERE t.run_id=r.run_id
               ), '[]'::jsonb) AS trades
               FROM stock.backtest_run r WHERE r.suite_id=%s::uuid""",
            (suite_id,),
        )
        if existing:
            saved = {r["run_id"]: dict(r["payload"], trades=r["trades"]) for r in existing}
            if saved != by_run:
                raise ValueError("Stored backtest suite is incomplete or differs from reports")
            return
        for report in reports:
            _insert_report(pg, report, 500, require_new=True)


def list_runs(limit=50, *, strategy_id=None, strategy_ids=None):
    """Apply the strategy filter before the shared chronological limit."""
    if strategy_id is not None:
        if strategy_ids is not None:
            raise ValueError("Specify either strategy_id or strategy_ids")
        strategy_ids = [strategy_id]
    ids = list(strategy_ids) if strategy_ids is not None else None
    with PgClient(read_only=True) as pg:
        if not pg.fetch_one("SELECT to_regclass('stock.backtest_run') AS name")["name"]:
            return []
        return pg.fetch_all(
            """SELECT run_id::text,suite_id::text,created_at::text,strategy_id,timeframe,
            start_date::text,end_date::text,universe_mode,payload->'metrics' AS metrics,
            payload->'diagnostics' AS diagnostics,payload->>'strategy_version' AS strategy_version,
            payload->>'execution_version' AS execution_version FROM stock.backtest_run
            WHERE (%s::text[] IS NULL OR strategy_id=ANY(%s::text[])) ORDER BY created_at DESC,run_id LIMIT %s""",
            (ids, ids, limit),
        )


def mark_suite_superseded(suite_id, reason):
    """Keep all historical values; explicitly label a research run with a defect."""
    with PgClient() as pg:
        pg.execute(
            """UPDATE stock.backtest_run SET payload=jsonb_set(
            jsonb_set(payload,'{diagnostics,superseded}','true'::jsonb),
            '{diagnostics,superseded_reason}',to_jsonb(%s::text)) WHERE suite_id=%s::uuid""",
            (reason, suite_id),
        )


def annotate_diagnostics(run_id, diagnostics):
    """Complete report context without changing returns, equity or trades."""
    with PgClient() as pg:
        pg.execute(
            """UPDATE stock.backtest_run SET payload=jsonb_set(
            payload,'{diagnostics}',coalesce(payload->'diagnostics','{}'::jsonb) || %s::jsonb)
            WHERE run_id=%s::uuid""",
            (Json(diagnostics), run_id),
        )


def release_fills(code, cutoff, *, include_resonance=False, allocation_revision=None, reconstructed=False):
    with PgClient(read_only=True) as pg:
        if not pg.fetch_one("SELECT to_regclass('stock.backtest_run') AS name")["name"]:
            return []
        return pg.fetch_all("""
            WITH run AS (
                SELECT DISTINCT ON (payload->>'strategy_version') run_id,payload,
                       payload->>'strategy_version' AS version FROM stock.backtest_run
                WHERE (strategy_id='dual_volume_release' OR
                       (strategy_id='dual_volume_elastic' AND %s='elastic-2-0-pool'
                        AND payload->>'execution_version'='elastic-2-0-pool'
                        AND payload#>>'{diagnostics,access_mode}'='pool'))
                  AND (end_date<=%s::date OR
                      (%s AND start_date<=%s::date AND payload->>'execution_version'=%s))
                  AND (universe_mode='all' OR (%s AND universe_mode='combined'
                       AND (%s::text IS NULL OR payload->>'execution_version'=%s)))
                ORDER BY payload->>'strategy_version',end_date DESC,created_at DESC,run_id
            ), campaigns AS (
                SELECT t.payload AS p,run.version FROM stock.backtest_trade t JOIN run USING(run_id)
                WHERE t.payload->>'ts_code'=%s
                UNION ALL
                SELECT p,run.version FROM run, jsonb_array_elements(run.payload->'open_positions') p
                WHERE p->>'ts_code'=%s
            )
            SELECT f->>'time' AS at, f->>'side' AS side, p->>'family' AS family,version
            FROM campaigns, jsonb_array_elements(p->'fills') f
            WHERE (f->>'time')::timestamp<=%s::timestamp ORDER BY at
        """, (allocation_revision, cutoff, reconstructed, cutoff, allocation_revision, include_resonance, allocation_revision,
              allocation_revision, code, code, cutoff))


def load_run(run_id, offset=0, limit=100):
    with PgClient(read_only=True) as pg:
        if not pg.fetch_one("SELECT to_regclass('stock.backtest_run') AS name")["name"]:
            return None
        row = pg.fetch_one(
            "SELECT payload FROM stock.backtest_run WHERE run_id=%s", (run_id,)
        )
        if row is None:
            return None
        trades = pg.fetch_all(
            "SELECT payload FROM stock.backtest_trade WHERE run_id=%s ORDER BY trade_no LIMIT %s OFFSET %s",
            (run_id, limit, offset),
        )
    return {**row["payload"], "trades": [r["payload"] for r in trades],
            "offset": offset, "limit": limit}
