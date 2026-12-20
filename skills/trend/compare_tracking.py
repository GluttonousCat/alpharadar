"""Compare legacy and optimized tracking on an authorized, stable read-only copy."""
import argparse
from collections import Counter
from datetime import date, datetime, time
import json
import logging
import os
import re
import sys
from time import perf_counter
from unittest.mock import patch

import psycopg2
from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse

from skills.trend.measure_tracking import _readonly_connect
from skills.trend.tracking_timing import TrackingTiming


def _index(rows):
    # Preserve duplicates and order even for malformed historical snapshots.
    counts = Counter()
    indexed = {}
    for pos, row in enumerate(rows):
        identity = row["episode_id"]
        counts[identity] += 1
        indexed[identity, counts[identity]] = (pos, row)
    return indexed


def _fields(left, right):
    # Compare the emitted JSON types too (Python treats True, 1 and 1.0 as equal).
    return sorted(key for key in left.keys() | right.keys()
                  if key not in left or key not in right
                  or json.dumps(left[key], sort_keys=True) != json.dumps(right[key], sort_keys=True))


def differences(old, new):
    header = _fields({k: v for k, v in old.items() if k != "data"},
                     {k: v for k, v in new.items() if k != "data"})
    fields = set(header)
    samples = []
    changed = 0
    left, right = _index(old["data"]), _index(new["data"])
    for key in sorted(left.keys() | right.keys()):
        if key not in left or key not in right:
            names = ["episode_id"]
        else:
            names = _fields(left[key][1], right[key][1])
            if left[key][0] != right[key][0]:
                names.append("data.order")
        if names:
            changed += 1
            fields.update(names)
            if len(samples) < 5:
                samples.append({"episode_id": key[0], "fields": names})
    return dict(diff_count=changed + len(header), changed_rows=changed, header_fields=header,
                diff_fields=sorted(fields), samples=samples)


def compare(view, now, cohort, new_first=False):
    from skills.trend.episodes import episode_tracking

    report = {"view": view, "cohort": cohort, "requested_as_of": now.isoformat(sep=" ")}
    results = {}
    for version in (("new", "old") if new_first else ("old", "new")):
        timing = TrackingTiming()
        try:
            result = timing.run(episode_tracking, view, now, cohort=cohort, legacy=version == "old")
            stages = timing.finish()
            started = perf_counter()
            body = JSONResponse(jsonable_encoder(result)).body
            encoding_ms = round((perf_counter() - started) * 1000, 3)
            results[version] = json.loads(body)
            report[version] = dict(rows=len(result["data"]), as_of=result["as_of"], cohort=result["cohort"],
                                   total_ms=stages["total"], serialization_ms=encoding_ms,
                                   stage_timings=stages, stage_counts=timing.counts)
            del result, body
        except Exception as exc:
            report.update(error=type(exc).__name__, version=version, stage=timing.stage or "serialization")
            if isinstance(exc, psycopg2.OperationalError):
                report["message"] = "Database connection or query failed. Check read access and connectivity."
            return report
    return {**report, **differences(results["old"], results["new"])}


def _close(value):
    stamp = datetime.fromisoformat(value)
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), time(15))
    if stamp.tzinfo is not None or stamp.time() != time(15):
        raise argparse.ArgumentTypeError("Use YYYY-MM-DD or YYYY-MM-DD 15:00:00 (Shanghai).")
    return stamp


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--allow-configured-db-readonly", action="store_true", required=True)
    parser.add_argument("--view", choices=("active", "archive"), required=True)
    parser.add_argument("--as-of", type=_close, required=True, help="Shanghai close YYYY-MM-DD")
    parser.add_argument("--cohort", help="archive only: latest (default), all, or YYYY-MM-DD")
    parser.add_argument("--new-first", action="store_true", help="Reverse order to check warm-cache effects.")
    args = parser.parse_args(argv)
    cohort = args.cohort
    if args.view == "active" and cohort is not None:
        parser.error("--cohort requires --view archive")
    if args.view == "archive":
        if cohort is None:
            cohort = "latest"
        elif cohort == "all":
            cohort = None
        elif cohort != "latest":
            try:
                cohort = date.fromisoformat(cohort).isoformat()
            except ValueError:
                parser.error("Use latest, all or YYYY-MM-DD for --cohort.")

    from core.config import get_config
    get_config()
    target = {k: os.getenv("PG_" + k.upper(), "") for k in ("host", "port", "database", "user")}
    if (not all(re.fullmatch(r"[\w.:-]+", value) for value in target.values())
            or not re.fullmatch(r"[0-9]{1,5}", target["port"]) or not 1 <= int(target["port"]) <= 65535):
        parser.error("Check PG_HOST, PG_PORT, PG_DATABASE and PG_USER. DSNs are not supported.")
    target["port"] = int(target["port"])
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with patch.dict(os.environ), patch.object(psycopg2, "connect", _readonly_connect(psycopg2.connect, target)):
            os.environ.pop("PGHOSTADDR", None)
            os.environ.pop("PGSERVICE", None)
            report = compare(args.view, args.as_of, cohort, args.new_first)
    finally:
        logging.disable(previous)
    if "error" in report:
        print(json.dumps(report), file=sys.stderr)
        return 1
    print(json.dumps(report))
    return 3 if report["diff_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
