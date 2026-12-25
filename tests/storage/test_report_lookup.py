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


def test_report_detail_reads_object_fields_in_existing_query(pg):
    fields = dict(target="贵金属", industry="有色金属", region="北美", market="行业", symbols="GLD,SLV")
    pg.fetch_one.return_value = {"report_id": 7, **fields}
    pg.fetch_all.return_value = []

    detail = reports.report_detail(7)

    assert {field: detail[field] for field in fields} == fields
    pg.fetch_one.assert_called_once()
    pg.fetch_all.assert_called_once()
    sql, params = pg.fetch_one.call_args.args
    selected = sql.split("FROM fin.report_meta", 1)[0].removeprefix("SELECT ")
    assert {f"m.{field}" for field in fields} <= {column.strip() for column in selected.split(",")}
    assert params == (7,)


def test_catalog_filter_results(pg):
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE reports(report_id, source, ts_code, symbols, market, industry, tags_industries, analysis_status, title, author, org_name, publish_date, created_at)")
        db.executemany("INSERT INTO reports VALUES (?, 'test', ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL)", [
            (7, "ABC", None, "美股", "软件", "", "done", "周报"),
            (8, None, "X, abc ,Y", "美股", "", "软件,科技", "done", "第7期"),
            (9, None, "ABCD,XABC", "美股", "软件", "", "done", "周报"),
            (10, "ABC", None, "其他", "软件", "", "done", "周报"),
            (11, None, "ABC", "美股", "软件", "", "none", "周报"),
            (12, "ABC", None, "美股", "食品", "", "done", "周报"),
            (13, "ABC", None, "美股", "软件", "", "failed", "周报"),
            (14, "ABC", None, "美股", "软件", "", "no_llm", "周报"),
            (15, "ABC", None, "美股", "软件", "", None, "周报"),
        ])
        db.executemany("UPDATE reports SET org_name=?, publish_date=?, created_at=? WHERE report_id=?", [
            ("Alpha Research", "2026-12-01", "2026-12-03 23:59", 7),
            ("Beta Securities", "2026-12-02", "2026-12-05 00:00", 8),
            ("Alpha Research", "2026-12-03", "2026-12-04 00:00", 13),
            ("Beta Securities", None, "2026-12-04 12:00", 14),
        ])
        db.create_function("regexp_split_to_array", 2, lambda s, pattern: json.dumps(
            re.split(pattern.replace("[[:space:]]", r"\s"), s) if s else []))

        def matching(sql, args, projection="report_id"):
            where = sql.rsplit(" WHERE ", 1)[1].split(" ORDER BY ")[0].strip()
            where = where.replace("%s", "?").replace("ILIKE", "LIKE")
            where = where.replace("m.created_at::date", "date(m.created_at)")
            where = where.replace("= ANY(regexp_split_to_array(", "IN (SELECT value FROM json_each(regexp_split_to_array(")
            where = where.replace("*')))", "*'))))")
            params = tuple(value.isoformat() if isinstance(value, date) else value for value in args)
            return db.execute(f"SELECT {projection} FROM reports m WHERE {where}", params)

        def fetch_one(sql, args):
            projection = sql.split("FROM fin.report_meta")[0].removeprefix("SELECT ").strip()
            cursor = matching(sql, args, projection)
            return dict(zip((column[0] for column in cursor.description), cursor.fetchone()))

        def fetch_rows(sql, args):
            filters = args[:-2] if "OFFSET" in sql else args
            return [{"report_id": i} for (i,) in matching(sql, filters)]

        pg.fetch_one.side_effect = fetch_one
        pg.fetch_all.side_effect = fetch_rows

        def check(expected, **params):
            result = reports.list_reports(source="test", **params)
            assert result["total"] == len(expected)
            assert [row["report_id"] for row in result["items"]] == expected
            return result

        for keyword in ("7", " #007 "):
            assert check([7], keyword=keyword)["match_mode"] == "report_id"
        assert check([8], keyword="第7")["match_mode"] == "keyword"
        check([7, 8], ts_code=" abc ", market="美股", industry="软件", analysis="done")
        check([], ts_code="AB")
        check([], ts_code="ABC", keyword="#9")
        check([], keyword="#" + "9" * 5000)
        scope = dict(ts_code="ABC", market="美股", industry="软件")
        expected = {"all": 6, "done": 2, "pending": 3, "failed": 1}
        assert check([13], analysis="failed", **scope)["status_counts"] == expected
        assert check([11, 14, 15], analysis="pending", **scope)["status_counts"] == expected
        date_scope = dict(**scope, org=" alpha 、 ,； BETA ; ", date_from="2026-12-01", date_to="2026-12-03")
        assert check([7, 8, 13], date_basis="publish", **date_scope)["status_counts"] == {
            "all": 3, "done": 2, "pending": 0, "failed": 1,
        }
        check([7, 13, 14], date_basis="created", **{**date_scope, "date_to": "2026-12-04"})
        check([13], org="alpha", date_from="2026-12-03", **scope)
        check([7], org="alpha", date_to="2026-12-01", **scope)
        check([], org="alpha%", **scope)


@pytest.mark.parametrize("filters, field", [
    ({"date_from": "20261201"}, "date_from"),
    ({"date_from": ""}, "date_from"),
    ({"date_to": "2026-02-30"}, "date_to"),
    ({"date_basis": "other"}, "date_basis"),
])
def test_catalog_rejects_invalid_dates_without_querying(pg, filters, field):
    with pytest.raises(ValueError, match=field):
        reports.list_reports(**filters)
    assert pg.mock_calls == []


def test_catalog_reversed_dates_return_empty_without_querying(pg):
    result = reports.list_reports(date_from="2026-12-02", date_to="2026-12-01", keyword="#7")
    assert result["items"] == [] and result["total"] == 0 and result["match_mode"] == "report_id"
    assert result["status_counts"] == {"all": 0, "done": 0, "pending": 0, "failed": 0}
    assert pg.mock_calls == []


@pytest.mark.parametrize("market,clause,values", [
    ("H股", "market = %s", ("H股",)),
    ("TW股", "market IN (%s, %s)", ("TW股", "台股")),
    ("台股", "market IN (%s, %s)", ("TW股", "台股")),
])
def test_market_preview_only_replaces_market_and_ignores_paging(pg, market, clause, values):
    counts = {"all": 10, "done": 5, "pending": 2, "failed": 3}
    pg.fetch_one.side_effect = [{"n": 2}, counts, {"n": 23}]
    preview = dict(report_id=3, title="中芯国际 0981.HK", publish_date=date(2026, 12, 20),
                   file_name="最新.pdf", analysis_status=None)
    pg.fetch_all.side_effect = [[{"report_id": 2}], [preview]]
    result = reports.list_reports(
        ts_code=" abc ", market=market, industry="芯片", region="HK", commodity="铜",
        theme="制造", target="中芯", keyword=" 中芯国际 ", analysis="pending", page=2, page_size=1,
    )
    assert result["total"] == 2 and [r["report_id"] for r in result["items"]] == [2]
    assert result["market_unclassified_count"] == 23
    assert result["market_unclassified"] == [dict(preview, publish_date="2026-12-20")]
    main, status, missing = pg.fetch_one.call_args_list
    page, sample = pg.fetch_all.call_args_list
    scope = ("ABC", "ABC")
    filters = ("芯片", "%,芯片,%", "HK", "%,HK,%", "%,铜,%", "%,制造,%", "%,中芯,%") + ("%中芯国际%",) * 3
    assert main.args[1] == scope + values + filters
    assert result["status_counts"] == counts
    assert status.args[1] == main.args[1]
    assert main.args[0].split(" WHERE ", 1)[1] == status.args[0].rsplit(" WHERE ", 1)[1] + " AND " + reports._ANALYSIS_FILTERS["pending"]
    assert page.args[1] == main.args[1] + (1, 1)
    assert missing.args[1] == sample.args[1] == scope + filters
    assert reports._VISIBLE in main.args[0] and clause in main.args[0]
    assert "analysis_status NOT IN ('done','failed')" in main.args[0]
    assert missing.args[0] == main.args[0].replace(clause, "(market IS NULL OR market = '')")
    assert missing.args[0].split(" WHERE ")[1] in sample.args[0]
    assert sample.args[0].startswith("SELECT report_id, title, publish_date, file_name, analysis_status")
    assert sample.args[0].split("ORDER BY ")[1] == page.args[0].split("ORDER BY ")[1].strip().split("\n")[0] + " LIMIT 20"


def test_market_preview_survives_empty_result_and_respects_explicit_source(pg):
    pg.fetch_one.side_effect = [{"n": 0}, {"all": 0, "done": 0, "pending": 0, "failed": 0}, {"n": 1}]
    pg.fetch_all.side_effect = [[], [{"report_id": 7, "publish_date": None}]]
    result = reports.list_reports(source="test", keyword="#007", market="H股", analysis="done")
    assert result["items"] == [] and result["total"] == 0
    assert result["market_unclassified_count"] == 1 and result["market_unclassified"][0]["report_id"] == 7
    for call in (pg.fetch_one.call_args, pg.fetch_all.call_args):
        sql, args = call.args
        assert "source = %s" in sql and reports._VISIBLE not in sql
        assert "report_id = %s" in sql and "analysis_status = 'done'" in sql
        assert args == ("test", 7)


def test_no_market_filter_skips_preview_queries(pg):
    pg.fetch_one.side_effect = [{"n": 0}, {"all": 0, "done": 0, "pending": 0, "failed": 0}]
    pg.fetch_all.return_value = []
    result = reports.list_reports(keyword="中芯国际")
    assert result["market_unclassified_count"] == 0 and result["market_unclassified"] == []
    assert pg.fetch_one.call_count == 2
    pg.fetch_all.assert_called_once()


def test_peers_require_same_title_and_date_even_across_pages(pg):
    row = dict(report_id=7, title="周报", publish_date=date(2026, 12, 1), page_count=None)
    pg.fetch_one.side_effect = [{"n": 1}, {"all": 1, "done": 0, "pending": 1, "failed": 0}]
    pg.fetch_all.side_effect = [[row], [row.copy(), dict(row, report_id=8, page_count=5),
                                       dict(row, report_id=9, publish_date=date(2026, 12, 2))]]
    result = reports.list_reports(keyword="#7", page_size=1)
    assert [peer["report_id"] for peer in result["items"][0]["same_editions"]] == [8]
    for call in pg.fetch_all.call_args_list:
        assert "LEFT JOIN fin.report_parse" in call.args[0] and "p.page_count > 0" in call.args[0]
