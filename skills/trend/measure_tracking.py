"""Read-only tracking measurements against an explicitly selected local test copy."""
import argparse
from datetime import date, datetime
import json
import os
from uuid import uuid4
from zoneinfo import ZoneInfo

from skills.trend.tracking_timing import TrackingTiming


def measure(now, signal_date=None):
    from skills.trend.episodes import episode_tracking
    from skills.trend.tracking import follow_up

    for view in ("active", "archive", "daily"):
        timing = TrackingTiming()
        request_id = uuid4().hex
        error = None
        try:
            if view == "daily":
                timing.run(follow_up, signal_date, now)
            else:
                timing.run(episode_tracking, view, now, cohort="latest" if view == "archive" else None)
        except Exception as exc:
            error = type(exc).__name__
        yield dict(view=view, request_id=request_id, as_of=timing.as_of, cohort=timing.cohort,
                   error=error, last_stage=timing.stage, stage_timings=timing.finish(), stage_counts=timing.counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-test-copy", action="store_true", required=True,
                        help="Confirm that the explicit PG_* environment points to a non-production copy.")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Shanghai close, YYYY-MM-DD")
    parser.add_argument("--signal-date", type=date.fromisoformat)
    args = parser.parse_args()
    # Never fall back to the application's remote database or its credentials.
    if (os.getenv("PG_HOST") not in {"127.0.0.1", "::1"}
            or not all(os.getenv(key) for key in ("PG_DATABASE", "PG_USER", "PG_PORT"))
            or not os.getenv("PG_PORT", "").isdigit()):
        parser.error("Set explicit loopback PG_HOST, PG_PORT, PG_DATABASE and a read-only PG_USER.")
    os.environ.setdefault("PG_PASSWORD", "")
    os.environ["PGHOSTADDR"] = os.environ["PG_HOST"]
    from core.config import get_config
    get_config()
    os.environ.pop("PGSERVICE", None)
    now = (datetime.combine(args.as_of, datetime.min.time()).replace(hour=15)
           if args.as_of else datetime.now(ZoneInfo("Asia/Shanghai")))
    failed = False
    for record in measure(now, args.signal_date):
        print(json.dumps(record, default=str), flush=True)
        failed |= record["error"] is not None
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
