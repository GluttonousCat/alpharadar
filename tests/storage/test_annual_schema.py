"""Offline tests for the annual DDL and SQL boundaries."""

from contextlib import contextmanager

from psycopg2.errors import UndefinedTable
import pytest

from storage.repositories import annual as repository
from storage.schema import annual


def test_annual_ddl_constraints():
    ddl = " ".join(" ".join(annual.DDL_ANNUAL).lower().split())
    for clause in (
        "doc_id bigint generated always as identity primary key",
        "parse_id bigint generated always as identity primary key",
        "check (category in ('ndbg', 'bndbg'))",
        "check (edition in ('original', 'revised', 'unknown'))",
        "check (source_key <> 'legacy' or announcement_id is null)",
        "unique (ts_code, report_year, category, source_key)",
        "on fin.annual_doc (ts_code, report_year, category) where is_latest",
        "references fin.annual_doc (doc_id) on delete cascade",
        "unique (doc_id, items_sha256)",
        "on fin.annual_parse (doc_id) where is_current",
        "check (check_status in ('pass', 'partial', 'empty'))",
        "references fin.annual_parse (parse_id) on delete cascade",
        "section_id char(16)",
        "primary key (parse_id, section_id)",
        "unique (parse_id, section_key, sub_idx)",
        "on fin.annual_section (section_id)",
    ):
        assert clause in ddl
    assert "comment on column" in ddl and "comment on table" in ddl
    assert "using gin" not in ddl and "tsvector" not in ddl


@pytest.mark.parametrize("present", [True, False])
def test_ensure_uses_ddl_connection_once(monkeypatch, present):
    statements = []

    class Cursor:
        execute = staticmethod(statements.append)

    @contextmanager
    def ddl_cursor():
        yield Cursor()

    def all_present(cur, schema, ddl):
        assert isinstance(cur, Cursor)
        assert schema == "fin" and ddl is annual.DDL_ANNUAL
        return present

    monkeypatch.setattr(annual, "_ensured", False)
    monkeypatch.setattr(annual, "ddl_cursor", ddl_cursor)
    monkeypatch.setattr(annual, "all_present", all_present)
    annual.ensure_annual_schema()
    annual.ensure_annual_schema()
    assert statements == ["SET lock_timeout='5s'", *(() if present else annual.DDL_ANNUAL)]


@pytest.mark.parametrize(("existing", "expected"), [
    (None, "inserted"),
    ({"parse_id": 8, "is_current": True}, "unchanged"),
    ({"parse_id": 8, "is_current": False}, "reactivated"),
])
@pytest.mark.parametrize("legacy", [None, {"doc_id": 4, "items_sha256": "a" * 64},
                                     {"doc_id": 4, "items_sha256": "d" * 64}])
def test_save_retains_previously_current_version(monkeypatch, existing, expected, legacy):
    calls = []
    replies = [{"doc_id": 7}, existing]
    if existing is None:
        replies.append({"parse_id": 10})
    if expected != "unchanged":
        replies.append({"parse_id": 9})
    replies.append(legacy)
    replies = iter(replies)

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            assert args == (None, None, None)

        def execute(self, sql, params):
            calls.append((sql, params))

        def fetch_one(self, sql, params):
            self.execute(sql, params)
            return next(replies)

        def executemany(self, sql, params):
            self.execute(sql, params)

    monkeypatch.setattr(repository, "ensure_annual_schema", lambda: None)
    monkeypatch.setattr(repository, "PgClient", Client)
    doc = {
        "ts_code": "688008.SH", "report_year": 2025, "category": "ndbg",
        "source_key": "aid:123", "announcement_id": "123", "title": "2025年年度报告",
        "announce_date": "2026-04-01", "edition": "original", "is_latest": True,
    }
    snapshot = {
        "parser_version": None, "items_path": "example.json", "items_sha256": "a" * 64,
        "check_status": "partial", "check_fails": {}, "repairs": {}, "section_titles": {},
    }
    section = {
        "section_id": "b" * 16, "section_key": "mdna", "sub_idx": 1, "title": "经营讨论",
        "body_text": "", "tables": [], "content_sha256": "c" * 64, "text_chars": 0,
    }
    retired = legacy is not None and legacy["items_sha256"] == snapshot["items_sha256"]
    kept = legacy is not None and not retired
    assert repository.save_snapshot(doc, snapshot, [section]) == repository.SnapshotResult(expected, retired, kept)
    assert "pg_advisory_xact_lock" in calls[0][0]
    assert calls[0][1] == ("annual:688008.SH:2025:ndbg",)
    assert "is_latest = false" in calls[1][0]
    if retired:
        assert calls.pop() == ("DELETE FROM fin.annual_doc WHERE doc_id = %s", (4,))
    legacy_sql, legacy_params = calls.pop()
    assert "d.source_key = 'legacy'" in legacy_sql and "p.is_current" in legacy_sql
    assert legacy_params == ("688008.SH", 2025, "ndbg")
    if expected == "unchanged":
        assert len(calls) == 4
        return
    parse_id = 10 if expected == "inserted" else 8
    if expected == "inserted":
        assert calls[5][1][0][0] == parse_id
        assert "INSERT INTO fin.annual_section" in calls[5][0]
    assert "SET is_current = false" in calls[-3][0]
    assert "SET is_current = true" in calls[-2][0]
    assert calls[-2][1] == (parse_id,)
    assert "DELETE FROM fin.annual_parse" in calls[-1][0]
    assert calls[-1][1] == (7, parse_id, 9)


@pytest.mark.parametrize("missing_table", [False, True])
def test_list_period_announcements_binds_read_only_parameters(monkeypatch, missing_table):
    rows = [{"announcement_id": "123", "title": "2025年年度报告"}]

    class Reader:
        def __init__(self, *, read_only):
            assert read_only

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def fetch_all(self, sql, params):
            assert "FROM fin.cninfo_announcement" in sql
            assert "ts_code = %s AND report_year = %s AND category = %s" in sql
            assert params == ("688008.SH", 2025, "ndbg")
            if missing_table:
                raise UndefinedTable()
            return rows

    monkeypatch.setattr(repository, "PgClient", Reader)
    assert repository.list_period_announcements("688008.SH", 2025, "ndbg") == ([] if missing_table else rows)


def test_search_binds_escaped_text_and_limits_transaction(monkeypatch):
    calls = []

    class Reader:
        def __init__(self, *, read_only):
            assert read_only

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, sql):
            calls.append(sql)

        def fetch_all(self, sql, params):
            assert calls == ["SET LOCAL statement_timeout = '5s'"]
            assert "p.is_current" in sql and "ILIKE %s" in sql
            assert params == ("688008.SH", 2025, "ndbg", r"%A\%\_\\%", r"%A\%\_\\%",
                              "mdna", 7, "A%_\\", "A%_\\", "A%_\\")
            return [{"section_id": "a" * 16}]

    monkeypatch.setattr(repository, "PgClient", Reader)
    assert repository.search_sections("A%_\\", "688008.SH", 2025, "ndbg", "mdna", 7)
