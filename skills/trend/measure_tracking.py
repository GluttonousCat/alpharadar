"""Standalone read-only tracking measurements. No HTTP server or schedulers."""
import argparse
from datetime import date, datetime
from functools import lru_cache
import json
import logging
import os
import re
import sys
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg2
from psycopg2.extensions import cursor
from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse

from skills.trend.tracking_timing import TrackingTiming
from tools.finance.sql_guard import validate_sql


class ReadOnlyViolation(Exception):
    """Stop all views if a repository tries to leave the audited read path."""


@lru_cache(maxsize=64)
def _check_statement(statement):
    # PgClient's transaction control is the only non-query allowed.
    if statement == "SET TRANSACTION READ ONLY":
        return
    if (not isinstance(statement, str) or not statement.lstrip().upper().startswith("SELECT ")
            or not validate_sql(statement.replace("%s", "NULL")).valid):
        raise ReadOnlyViolation


def _guard(method):
    def checked(self, query, vars=None):
        _check_statement(query)
        return method(self, query, vars)
    return checked


class _ReadOnlyCursor(cursor):
    execute = _guard(cursor.execute)

    def _deny(self, *args, **kwargs):
        raise ReadOnlyViolation

    executemany = callproc = copy_from = copy_to = copy_expert = _deny


def _readonly_connect(connect, target):
    # The pool supplies its own options, so setting PGOPTIONS alone is ineffective.
    def open_connection(**kwargs):
        if any(kwargs.get(k) != v for k, v in target.items()):
            raise ReadOnlyViolation
        kwargs["options"] = kwargs.get("options", "") + " -c default_transaction_read_only=on"
        return connect(cursor_factory=_ReadOnlyCursor, **kwargs)
    return open_connection


def measure(now, signal_date=None):
    from skills.trend.episodes import episode_tracking
    from skills.trend.tracking import follow_up

    for view in ("active", "archive", "daily"):
        timing = TrackingTiming()
        request_id = uuid4().hex
        error = response_bytes = serialization_ms = None
        try:
            if view == "daily":
                result = timing.run(follow_up, signal_date, now)
            else:
                result = timing.run(episode_tracking, view, now, cohort="latest" if view == "archive" else None)
        except Exception as exc:
            error = type(exc).__name__
        last_stage = timing.stage
        timings = timing.finish()
        if not error:
            # Mirror the untyped FastAPI routes, without logging the response body.
            started = perf_counter()
            try:
                payload = dict(result, request_id=request_id, stage_timings=timings, stage_counts=timing.counts)
                response_bytes = len(JSONResponse(jsonable_encoder(payload)).body)
            except Exception as exc:
                error, last_stage = type(exc).__name__, "serialization"
            serialization_ms = round((perf_counter() - started) * 1000, 3)
        yield dict(view=view, request_id=request_id, as_of=timing.as_of, cohort=timing.cohort,
                   error=error, last_stage=last_stage, stage_timings=timings, stage_counts=timing.counts,
                   response_bytes=response_bytes, serialization_ms=serialization_ms)
        if error in {"ReadOnlyViolation", "ReadOnlySqlTransaction"}:
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local-test-copy", action="store_true",
                      help="Confirm the explicit PG_* environment points to a loopback test copy.")
    mode.add_argument("--allow-configured-db-readonly", action="store_true",
                      help="Explicitly authorize read-only measurement using the project PG_* configuration.")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Shanghai close, YYYY-MM-DD")
    parser.add_argument("--signal-date", type=date.fromisoformat)
    args = parser.parse_args()
    from core.config import get_config
    if args.allow_configured_db_readonly:
        get_config()
    elif os.getenv("PG_HOST") not in {"127.0.0.1", "::1"}:
        parser.error("Set explicit loopback PG_HOST for a local test copy.")
    target = {key: os.getenv("PG_" + key.upper(), "") for key in ("host", "port", "database", "user")}
    if (not all(re.fullmatch(r"[\w.:-]+", value) for value in target.values())
            or not re.fullmatch(r"[0-9]{1,5}", target["port"]) or not 1 <= int(target["port"]) <= 65535):
        parser.error("Set explicit PG_HOST, PG_PORT, PG_DATABASE and PG_USER, without a DSN.")
    target["port"] = int(target["port"])
    if args.local_test_copy:
        os.environ.setdefault("PG_PASSWORD", "")
        get_config()
        os.environ["PGHOSTADDR"] = target["host"]
    else:
        os.environ.pop("PGHOSTADDR", None)
    os.environ.pop("PGSERVICE", None)
    print("Read-only target", json.dumps(target), file=sys.stderr, flush=True)
    now = (datetime.combine(args.as_of, datetime.min.time()).replace(hour=15)
           if args.as_of else datetime.now(ZoneInfo("Asia/Shanghai")))
    failed = False
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with patch.object(psycopg2, "connect", _readonly_connect(psycopg2.connect, target)):
            for record in measure(now, args.signal_date):
                print(json.dumps(record, default=str), flush=True)
                failed |= record["error"] is not None
    finally:
        logging.disable(previous)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
