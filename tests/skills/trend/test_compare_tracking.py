"""Read-only CLI, failure and redacted difference reporting."""
import json

import pytest

from skills.trend import compare_tracking as cli, episodes

ARGS = ["--allow-configured-db-readonly", "--view", "archive", "--as-of", "2026-12-18 15:00:00"]


@pytest.mark.parametrize("args", [
    ARGS[1:], ["--allow-configured-db-read", *ARGS[1:]], [*ARGS, "--cohort", "bad"],
    [*ARGS[:-1], "2026-12-18 14:00:00"], [*ARGS, "--view", "active", "--cohort", "latest"],
])
def test_invalid_arguments_never_load_settings(monkeypatch, args):
    monkeypatch.setattr("core.config.get_config", lambda: pytest.fail("unexpected configuration access"))
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2


@pytest.fixture
def configured(monkeypatch):
    target = dict(host="127.0.0.1", port=5432, database="fixture", user="reader")
    for name, value in target.items():
        monkeypatch.setenv("PG_" + name.upper(), str(value))
    monkeypatch.setattr("core.config.get_config", lambda: None)
    return target


def test_connection_failure_has_stage_and_no_credentials(configured, monkeypatch, capsys):
    def fail(**kwargs):
        assert "default_transaction_read_only=on" in kwargs["options"]
        raise cli.psycopg2.OperationalError("private connection detail")

    monkeypatch.setattr(cli.psycopg2, "connect", fail)

    def read(*args, **kwargs):
        cli.TrackingTiming.current().start("completed_calendar")
        cli.psycopg2.connect(**configured)

    monkeypatch.setattr(episodes, "episode_tracking", read)
    assert cli.main(ARGS) == 1
    out, err = capsys.readouterr()
    assert not out and "private" not in err
    failure = json.loads(err)
    assert failure["error"] == "OperationalError" and failure["stage"] == "completed_calendar"
    assert "diff_count" not in failure


def test_diff_only_prints_ids_and_field_names(configured, monkeypatch, capsys):
    calls = []

    def read(view, now, *, cohort, legacy):
        calls.append((view, cohort, legacy))
        return {"as_of": str(now), "cohort": cohort, "counts": {"archive": 6},
                "summary": {"positive": int(legacy)},
                "data": [{"episode_id": str(i), "name": "private stock",
                          "follow_up": {"path": [1 if legacy else True]}} for i in range(6)]}

    monkeypatch.setattr(episodes, "episode_tracking", read)
    assert cli.main([*ARGS, "--new-first"]) == 3
    assert calls == [("archive", "latest", False), ("archive", "latest", True)]
    output = capsys.readouterr().out
    assert "private" not in output
    report = json.loads(output)
    assert report["diff_count"] == 7 and report["changed_rows"] == 6
    assert report["diff_fields"] == ["follow_up", "summary"]
    assert report["samples"] == [{"episode_id": str(i), "fields": ["follow_up"]} for i in range(5)]


def test_missing_duplicate_and_reordered_rows_are_visible():
    a, b = {"episode_id": "a"}, {"episode_id": "b"}
    diff = cli.differences({"data": [a, b, a]}, {"data": [b, {**a, "retired_at": None}]})
    assert diff["changed_rows"] == 3
    assert diff["diff_fields"] == ["data.order", "episode_id", "retired_at"]
    assert cli.differences({"data": [], "counts": {}}, {"data": []})["diff_count"] == 1
