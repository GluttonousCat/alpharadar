"""CLI safety and measurement format, with no database or network."""
import json
import os
import sys
from datetime import datetime

import pytest
from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse

from skills.trend import episodes, measure_tracking as cli, tracking


@pytest.fixture
def configured(monkeypatch):
    target = dict(host="database.invalid", port=5432, database="sample", user="reader")
    for key, value in target.items():
        monkeypatch.setenv("PG_" + key.upper(), str(value))
    monkeypatch.setenv("PG_PASSWORD", "never-print-this")
    monkeypatch.setenv("PGHOSTADDR", "192.0.2.1")
    monkeypatch.setenv("PGSERVICE", "other")
    monkeypatch.setattr("core.config.get_config", lambda: None)
    monkeypatch.setattr(cli.psycopg2, "connect", lambda **kw: pytest.fail("unexpected connection"))
    return target


@pytest.mark.parametrize("flags", [
    [], ["--local-test-copy"], ["--allow-configured-db"],
    ["--local-test-copy", "--allow-configured-db-readonly"],
])
def test_remote_requires_exact_authorization(configured, monkeypatch, flags):
    monkeypatch.setattr(sys, "argv", ["measure_tracking", *flags])
    monkeypatch.setattr("core.config.get_config", lambda: pytest.fail("loaded project settings"))
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2


@pytest.mark.parametrize("local", [False, True])
def test_authorized_cli_guards_connections_and_reports_only_sizes(configured, monkeypatch, capsys, local):
    flag = "--local-test-copy" if local else "--allow-configured-db-readonly"
    monkeypatch.setattr(sys, "argv", ["measure_tracking", flag])
    if local:
        configured["host"] = "127.0.0.1"
        monkeypatch.setenv("PG_HOST", configured["host"])
    else:
        monkeypatch.delenv("PG_HOST")
        monkeypatch.setattr("core.config.get_config", lambda: monkeypatch.setenv("PG_HOST", configured["host"]))
    connections = []
    monkeypatch.setattr(cli.psycopg2, "connect", lambda **kw: connections.append(kw))
    result = {"data": [{"name": "仅供内存编码"}]}

    def read(*args, **kwargs):
        assert "PGSERVICE" not in os.environ
        assert os.getenv("PGHOSTADDR") == ("127.0.0.1" if local else None)
        cli.psycopg2.connect(**configured, options="-c statement_timeout=180000")
        return result

    monkeypatch.setattr(episodes, "episode_tracking", read)
    monkeypatch.setattr(tracking, "follow_up", read)
    assert cli.main() == 0
    out, err = capsys.readouterr()
    assert err.splitlines() == ["Read-only target " + json.dumps(configured)]
    assert "never-print-this" not in err + out
    records = [json.loads(line) for line in out.splitlines()]
    assert [r["view"] for r in records] == ["active", "archive", "daily"]
    assert len(connections) == 3
    for conn in connections:
        assert conn["options"] == "-c statement_timeout=180000 -c default_transaction_read_only=on"
        assert conn["cursor_factory"] is cli._ReadOnlyCursor
    for record in records:
        assert record["error"] is None and record["serialization_ms"] >= 0
        assert "data" not in record and "仅供内存编码" not in str(record)
        payload = {**result, **{k: record[k] for k in ("request_id", "stage_timings", "stage_counts")}}
        assert record["response_bytes"] == len(JSONResponse(jsonable_encoder(payload)).body)


@pytest.mark.parametrize("query", [
    "UPDATE x SET id=1", "CREATE TEMP TABLE x(id int)", "SELECT 1 INTO TEMP x",
    "SELECT 1; DELETE FROM x", "SET TRANSACTION READ WRITE", "SELECT set_config('x','1',false)",
])
def test_guard_rejects_before_driver(query):
    guarded = cli._guard(lambda *_: pytest.fail("unsafe statement reached driver"))
    with pytest.raises(cli.ReadOnlyViolation):
        guarded(None, query)


def test_read_guard_preserves_bound_parameters():
    statement = "SELECT cal_date FROM stock.trade_calendar WHERE cal_date >= %s::date"
    guarded = cli._guard(lambda _, query, params: (query, params))
    assert guarded(None, statement, ("2026-12-18",)) == (statement, ("2026-12-18",))
    assert guarded(None, "SET TRANSACTION READ ONLY") == ("SET TRANSACTION READ ONLY", None)


@pytest.mark.parametrize("error,expected", [(LookupError, 3), (cli.ReadOnlyViolation, 1)])
def test_records_failure_stage_and_stops_only_on_violation(monkeypatch, error, expected):
    def fail(*args, **kwargs):
        cli.TrackingTiming.current().start("completed_calendar")
        raise error("sensitive detail")

    monkeypatch.setattr(episodes, "episode_tracking", fail)
    monkeypatch.setattr(tracking, "follow_up", fail)
    records = list(cli.measure(datetime(2026, 12, 20)))
    assert len(records) == expected
    assert "sensitive detail" not in str(records)
    for record in records:
        assert record["error"] == error.__name__ and record["last_stage"] == "completed_calendar"
        assert record["response_bytes"] is record["serialization_ms"] is None
