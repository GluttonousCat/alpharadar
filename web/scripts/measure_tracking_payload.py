"""F01 acceptance: measure both representations of one read, never print rows."""
import argparse
from collections import Counter
from datetime import date, datetime, time, timedelta
import json
import logging
import os
import re
from time import perf_counter
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse


def size(value):
    return len(JSONResponse(value).body)


def profile(report):
    start = perf_counter()
    payload = jsonable_encoder(report)
    total = size(payload)
    ms = round((perf_counter() - start) * 1000, 3)
    fields = Counter()
    if "columns" in payload:
        for key, dictionary in payload["dictionaries"].items():
            fields[key] += size({key: dictionary}) - 2
        for row in payload["data"]:
            for key, value in zip(payload["columns"], row, strict=True):
                fields[key] += size(value)
    else:
        for row in payload["data"]:
            for key, value in row.items():
                fields[key] += size({key: value}) - 2
    fields["<header_and_separators>"] = total - sum(fields.values())
    return {"bytes": total, "serialization_ms": ms, "fields": {
        key: {"bytes": n, "pct": round(n * 100 / total, 3)} for key, n in fields.most_common()}}


def measure(view, now):
    from skills.trend import episodes
    from skills.trend.tracking_timing import TrackingTiming

    # Capture the pre-projection result from the same invocation, even if scans
    # are replaced between separate measurements.
    full = {}
    project = episodes.compact_episodes

    def capture(report, snapshot_id):
        full.update(report)
        return project(report, snapshot_id)

    timing = TrackingTiming()
    with patch.object(episodes, "compact_episodes", capture):
        wire = timing.run(episodes.episode_tracking, view, now, compact=True,
                          cohort="latest" if view == "archive" else None)
    diagnostics = dict(request_id=uuid4().hex, stage_timings=timing.finish(), stage_counts=timing.counts)
    identity = wire["columns"].index("episode_id")
    order_equal = [r["episode_id"] for r in full["data"]] == [r[identity] for r in wire["data"]]
    header_equal = all(wire[k] == v for k, v in full.items() if k != "data")
    return dict(view=view, as_of=wire["as_of"], rows=len(wire["data"]), counts=wire["counts"],
                summary=wire["summary"], order_equal=order_equal, header_equal=header_equal,
                stage_timings=diagnostics["stage_timings"],
                before=profile({**full, **diagnostics}), after=profile({**wire, **diagnostics}))


def synthetic():
    """Fixed size exercise only. No claim about the actual distribution of fields."""
    from skills.trend import episodes

    now = datetime(2026, 12, 18, 15)
    dates = [now.date() - timedelta(days=i) for i in range(30, -1, -1)]
    days = [str(d) for d in dates if d.weekday() < 5][-20:]
    scans = [dict(as_of=d + " 15:00:00", created_at=d + " 17:01:00+08", run_id=str(UUID(int=i + 1)),
                  version="60f-resonance-v2.0", metadata={"config": {"selection_mode": "resonance",
                                                                    "risk_setups": True}}, data=[])
             for i, d in enumerate(days)]
    for i in range(5049):
        j = i % len(days)
        row = dict(ts_code=f"{600000 + i}.SH", name="示例股票", board="主板", score=88.52, eligible=True,
                   reason="R" * 180, context_pattern="trend_pullback", state="entry",
                   trend60={"origin": days[j] + " 14:00:00"}, metrics={"close": 10})
        for scan in scans[j:j + 2]:
            scan["data"].append(row)

    class Quotes:
        empty = False

        def to_dict(self, orient):
            return [dict(ts_code=f"{600000 + i}.SH", bar_end=d + " 15:00:00", close=10 + k * .128,
                         high=11 + k * .14, low=9 + k * .15, adj_factor=1)
                    for i in range(5049) for k, d in enumerate(days)]

    with patch.multiple(episodes, completed_end=lambda dt: str(dt), tracking_history=lambda end: scans,
                        tracking_calendar=lambda start, end: days, scan_daily_inputs=lambda *args: Quotes()):
        return {"synthetic": True, **measure("active", now)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--allow-configured-db-readonly", action="store_true")
    mode.add_argument("--synthetic", action="store_true")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--view", choices=("active", "archive"), default="active")
    args = parser.parse_args()
    if args.synthetic:
        if args.view != "active" or args.as_of:
            parser.error("Synthetic data has a fixed active view and date.")
        result = synthetic()
        print(json.dumps(result))
        return int(not (result["order_equal"] and result["header_equal"] and result["rows"] == 5049
                        and result["after"]["bytes"] < 2_000_000))
    if not args.as_of:
        parser.error("--as-of is required for a database measurement")
    logging.disable(logging.CRITICAL)
    try:
        import psycopg2
        from core.config import get_config
        from skills.trend.measure_tracking import _readonly_connect

        get_config()
        target = {k: os.getenv("PG_" + k.upper(), "") for k in ("host", "port", "database", "user")}
        if (not all(re.fullmatch(r"[\w.:-]+", value) for value in target.values())
                or not re.fullmatch(r"[0-9]{1,5}", target["port"]) or not 1 <= int(target["port"]) <= 65535):
            parser.error("Explicit PG_HOST, PG_PORT, PG_DATABASE and PG_USER required.")
        target["port"] = int(target["port"])
        with patch.dict(os.environ), patch.object(psycopg2, "connect", _readonly_connect(psycopg2.connect, target)):
            os.environ.pop("PGHOSTADDR", None)
            os.environ.pop("PGSERVICE", None)
            result = measure(args.view, datetime.combine(args.as_of, time(15)))
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__}))
        return 1
    print(json.dumps(result))
    if not result["header_equal"] or not result["order_equal"]:
        return 3
    return 4 if args.view == "active" and result["after"]["bytes"] >= 2_000_000 else 0


if __name__ == "__main__":
    raise SystemExit(main())
