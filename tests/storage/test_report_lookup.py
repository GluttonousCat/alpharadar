"""Offline checks for the catalog's actual WHERE predicates, with PostgreSQL array syntax adapted for SQLite."""
import json
import re
import sqlite3
from datetime import date
from unittest.mock import MagicMock

import pytest

from storage.repositories import reports


@pytest.fixture
def pg(monkeypatch):
    mock = MagicMock()
    mock.__enter__.return_value = mock
    monkeypatch.setattr(reports, "PgClient", lambda *, read_only: mock if read_only else pytest.fail("write"))
    return mock


def test_catalog_filter_results(pg):
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE reports(report_id, source, ts_code, symbols, market, industry, tags_industries, analysis_status, title, author, org_name)")
        db.executemany("INSERT INTO reports VALUES (?, 'test', ?, ?, ?, ?, ?, ?, ?, NULL, NULL)", [
            (7, "ABC", None, "美股", "软件", "", "done", "周报"),
            (8, None, "X, abc ,Y", "美股", "", "软件,科技", "done", "第7期"),
            (9, None, "ABCD,XABC", "美股", "软件", "", "done", "周报"),
            (10, "ABC", None, "其他", "软件", "", "done", "周报"),
            (11, None, "ABC", "美股", "软件", "", "none", "周报"),
            (12, "ABC", None, "美股", "食品", "", "done", "周报"),
        ])
        db.create_function("regexp_split_to_array", 2, lambda s, pattern: json.dumps(
            re.split(pattern.replace("[[:space:]]", r"\s"), s) if s else []))

        def matching(sql, args):
            where = sql.split(" WHERE ")[1].split(" ORDER BY ")[0].strip()
            where = where.replace("%s", "?").replace("ILIKE", "LIKE")
            where = where.replace("= ANY(regexp_split_to_array(", "IN (SELECT value FROM json_each(regexp_split_to_array(")
            where = where.replace("*')))", "*'))))")
            return [r[0] for r in db.execute("SELECT report_id FROM reports WHERE " + where, args)]

        pg.fetch_one.side_effect = lambda sql, args: {"n": len(matching(sql, args))}
        pg.fetch_all.side_effect = lambda sql, args: [{"report_id": i} for i in matching(sql, args[:-2])]

        def check(expected, **params):
            result = reports.list_reports(source="test", **params)
            assert result["total"] == len(expected)
            assert [row["report_id"] for row in result["items"]] == expected
            return result["match_mode"]

        for keyword in ("7", " #007 "):
            assert check([7], keyword=keyword) == "report_id"
        assert check([8], keyword="第7") == "keyword"
        check([7, 8], ts_code=" abc ", market="美股", industry="软件", analysis="done")
        check([], ts_code="AB")
        check([], ts_code="ABC", keyword="#9")
        check([], keyword="#" + "9" * 5000)


def test_peers_require_same_title_and_date_even_across_pages(pg):
    row = dict(report_id=7, title="周报", publish_date=date(2026, 12, 1), page_count=None)
    pg.fetch_one.return_value = {"n": 1}
    pg.fetch_all.side_effect = [[row], [row.copy(), dict(row, report_id=8, page_count=5),
                                       dict(row, report_id=9, publish_date=date(2026, 12, 2))]]
    result = reports.list_reports(keyword="#7", page_size=1)
    assert [peer["report_id"] for peer in result["items"][0]["same_editions"]] == [8]
    for call in pg.fetch_all.call_args_list:
        assert "LEFT JOIN fin.report_parse" in call.args[0] and "p.page_count > 0" in call.args[0]
