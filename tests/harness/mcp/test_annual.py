"""Read-only annual document tools, tested through the registry without a database."""

from datetime import date

import pytest

from harness.mcp import get_registry
from harness.mcp.tools import annual


ANCHOR = "a" * 16


@pytest.fixture
def doc(monkeypatch):
    monkeypatch.setattr(annual, "resolve_one", lambda stock: {"ts_code": "688008.SH", "name": stock})
    data = {
        "doc_id": 1, "parse_id": 2, "source_key": "aid:123", "announcement_id": "123",
        "title": "2025年年度报告", "announce_date": date(2026, 4, 1), "edition": "original",
        "is_latest": True, "has_latest_announcement": True, "items_sha256": "a" * 64,
        "check_status": "partial", "check_fails": {"governance": "整节缺失"},
        "section_titles": {"mdna": "管理层讨论与分析", "bonds": "债券"},
        "sections": [
            {"section_id": ANCHOR, "section_key": "mdna", "sub_idx": 3, "title": "经营讨论",
             "text_chars": 10000, "table_count": 1},
        ],
        "section": {
            "section_key": "mdna", "sub_idx": 3, "title": "经营讨论", "text_chars": 10000,
            "body_text": "甲" * 9999 + "乙",
            "tables": [{"name": "原表", "header": ["指标", ""], "rows": [["甲"], ["乙", "", "3"], ["丙"]]}],
        },
    }

    def load(ts_code, year, category, section_id):
        assert (ts_code, year, category) == ("688008.SH", 2025, "ndbg")
        return {**data, "section": data["section"] if section_id == ANCHOR else None}

    monkeypatch.setattr(annual.annual_data, "load_document", load)
    return data


def get(**kwargs):
    return get_registry().call("get_annual_document", {"stock": "澜起科技", "year": 2025, **kwargs})


@pytest.mark.parametrize(("is_latest", "has_latest", "source_key", "reason"), [
    (True, True, "aid:123", None),
    (False, True, "aid:123", "最新公告暂无当前解析快照"),
    (False, False, "aid:123", "最近公告"),
    (False, True, "legacy", "归属待核"),
    (False, False, "legacy", "归属待核"),
])
def test_catalog_and_version_fallback(doc, is_latest, has_latest, source_key, reason):
    doc.update(is_latest=is_latest, has_latest_announcement=has_latest, source_key=source_key)
    result = get()["data"]
    assert result["served_source"] == source_key
    if reason is None:
        assert result["fallback_reason"] is None
    else:
        assert reason in result["fallback_reason"]
    assert result["announcement"]["announce_date"] == "2026-04-01"
    assert result["check_fails"] == {"governance": "整节缺失"}
    group = next(g for g in result["sections"] if g["section_key"] == "mdna")
    assert group["title"] == "管理层讨论与分析"
    assert group["subsections"][0]["display_no"] == "mdna#3"
    assert group["subsections"][0]["table_count"] == 1


def test_independent_section_and_table_pagination(doc):
    first = get(section_id=ANCHOR, table_no=1, text_offset=5, text_limit=9000,
                row_offset=1, row_limit=1)["data"]
    assert len(first["body_text"]) == 8000 and first["next_offset"] == 8005
    assert first["tables"][0]["row_count"] == 3
    assert first["tables"][0]["col_count"] == 3
    assert first["table"]["header"] == ["指标", ""]
    assert first["table"]["header_row_no"] == 0
    assert first["table"]["rows"] == [{"row_no": 2, "cells": ["乙", "", "3"]}]
    assert "col_no 从 1" in first["table_coordinates"]
    second = get(section_id=ANCHOR, table_no=1, text_offset=first["next_offset"],
                 row_offset=first["table"]["next_row_offset"])["data"]
    assert len(second["body_text"]) == 1995 and second["body_text"].endswith("乙")
    assert second["next_offset"] is None
    assert second["table"]["rows"] == [{"row_no": 3, "cells": ["丙"]}]
    assert second["table"]["next_row_offset"] is None


@pytest.mark.parametrize("args", [
    {"text_offset": -1}, {"text_limit": 0}, {"row_offset": -1}, {"row_limit": True},
    {"table_no": 1}, {"section_id": ANCHOR, "table_no": 2}, {"section_id": "b" * 16},
    {"category": "yjdbg"},
])
def test_bad_document_parameters(doc, args):
    assert get(**args)["ok"] is False


def test_document_missing_gives_ingest_hint(doc, monkeypatch):
    monkeypatch.setattr(annual.annual_data, "load_document", lambda *args: None)
    assert "fetch_annual_report" in get()["error"]


def test_search_limit_filters_and_read_only_listing(doc, monkeypatch):
    def search(keyword, ts_code, year, category, section_key, limit):
        assert (keyword, ts_code, year, category, section_key, limit) == (
            "风险", "688008.SH", 2025, "bndbg", "mdna", 50,
        )
        return [
            {"ts_code": ts_code, "report_year": year, "category": category, "section_key": section_key,
             "section_id": ANCHOR, "sub_idx": 2, "title": "经营风险", "snippet": "汇率风险说明"},
        ]

    monkeypatch.setattr(annual.annual_data, "search_sections", search)
    registry = get_registry()
    tool_names = {entry["function"]["name"] for entry in registry.openai_manifest(include_write=False)}
    assert {"get_annual_document", "search_annual_sections"} <= tool_names
    result = registry.call("search_annual_sections", {
        "keyword": "风险", "stock": "688008", "year": 2025, "category": "bndbg",
        "section_key": "mdna", "limit": 500,
    })["data"]
    assert result["sections"][0]["display_no"] == "mdna#2"
    assert result["sections"][0]["snippet"] == "汇率风险说明"


def test_search_empty_and_timeout_notes(doc, monkeypatch):
    registry = get_registry()
    monkeypatch.setattr(annual.annual_data, "search_sections", lambda *args: [])
    assert "ingest" in registry.call("search_annual_sections", {"keyword": "风险"})["data"]["note"]
    assert not registry.call("search_annual_sections", {"keyword": "  "})["ok"]

    def timeout(*args):
        raise annual.annual_data.SearchTimeout

    monkeypatch.setattr(annual.annual_data, "search_sections", timeout)
    assert "缩小范围" in registry.call("search_annual_sections", {"keyword": "风险"})["error"]
