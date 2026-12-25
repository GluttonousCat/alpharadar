import asyncio
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi import BackgroundTasks, FastAPI
from fastapi.testclient import TestClient
import pytest

from api.deps import get_current_user
from api.reports_api import reports_router
from storage.repositories import reports as repo


def client():
    app = FastAPI()
    app.include_router(reports_router)
    app.dependency_overrides[get_current_user] = lambda: object()
    return TestClient(app)


def test_verify_reports_returns_only_requested_identities(monkeypatch, tmp_path):
    original = tmp_path / "original.pdf"
    original.write_bytes(b"file")
    pg = MagicMock()
    pg.__enter__.return_value = pg
    pg.fetch_all.return_value = [
        dict(report_id=8, page_count=None, file_path=str(tmp_path / "absent")),
        dict(report_id=7, page_count=4, file_path=str(original), org_name="甲", publish_date=date(2026, 12, 1)),
    ]
    factory = MagicMock(return_value=pg)
    monkeypatch.setattr(repo, "PgClient", factory)
    http = client()
    response = http.get("/api/reports/verify?ids=7&ids=9&ids=8&ids=7")
    assert response.status_code == 200
    assert response.json()["items"] == [
        dict(report_id=7, page_count=4, org_name="甲", publish_date="2026-12-01", exists=True, has_file=True),
        dict(report_id=9, exists=False),
        dict(report_id=8, page_count=None, exists=True, has_file=False),
    ]
    factory.assert_called_once_with(read_only=True)
    sql, args = pg.fetch_all.call_args.args
    assert "LEFT JOIN fin.report_parse" in sql and "p.page_count > 0" in sql and args == ([7, 9, 8],)
    for ids in ([], [0], [2**31], [1] * 101):
        assert http.get("/api/reports/verify", params={"ids": ids}).status_code == 422


@pytest.mark.parametrize("page, expected", [(2, None), (3, "第三页原文")])
def test_citation_page_uses_original_before_translation_and_truncation(monkeypatch, page, expected):
    pg = MagicMock()
    pg.__enter__.return_value = pg
    pg.fetch_one.return_value = dict(report_id=7, content_text_cn="译文",
        content_text="[[PDF_PAGE:1]]\n" + "a" * 8500 + "\n[[PDF_PAGE:3]]\n第三页原文\n[[PDF_PAGE:4]]\n其他")
    pg.fetch_all.return_value = []
    monkeypatch.setattr(repo, "PgClient", lambda **kwargs: pg)
    data = client().get(f"/api/reports/7?citation_page={page}").json()
    assert data["page_excerpt"] == expected and data["content_text"] == "译文"


def test_report_reads_execute_outside_event_loop_and_preserve_filter_contract(
    monkeypatch,
):
    seen = []
    counts = {"all": 9, "done": 3, "pending": 5, "failed": 1}

    def lookup(**params):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        seen.append(params)
        return {
            "total": 0,
            "page": params["page"],
            "page_size": params["page_size"],
            "items": [],
            "status_counts": counts,
        }

    monkeypatch.setattr("api.reports_api.catalog.list_reports", lookup)
    filters = dict(keyword="test", market="A股", ts_code="000001.SZ", analysis="failed",
                   org="中金公司、中信证券", industry="软件", date_basis="created",
                   date_from="2026-12-01", date_to="2026-12-31", page=2, page_size=15)
    response = client().get("/api/reports", params=filters)
    assert response.status_code == 200 and response.json()["page"] == 2
    assert response.json()["status_counts"] == counts
    assert {key: seen[0][key] for key in filters} == filters


@pytest.mark.parametrize("field, value", [("date_from", "2026/12/01"), ("date_to", "2026-02-30")])
def test_invalid_report_dates_return_422(monkeypatch, field, value):
    pg = MagicMock()
    monkeypatch.setattr(repo, "PgClient", pg)
    response = client().get("/api/reports", params={field: value})
    assert response.status_code == 422
    assert field in response.json()["detail"] and "YYYY-MM-DD" in response.json()["detail"]
    pg.assert_not_called()


def test_reversed_report_dates_return_empty_page(monkeypatch):
    pg = MagicMock()
    monkeypatch.setattr(repo, "PgClient", pg)
    response = client().get("/api/reports", params={"date_from": "2026-12-02", "date_to": "2026-12-01"})
    assert response.status_code == 200
    assert response.json()["items"] == [] and response.json()["total"] == 0
    assert response.json()["status_counts"] == {"all": 0, "done": 0, "pending": 0, "failed": 0}
    pg.assert_not_called()


def test_detail_not_found_and_original_download_contract(tmp_path, monkeypatch):
    def missing(**kwargs):
        raise LookupError("研报不存在")

    monkeypatch.setattr("api.reports_api.catalog.report_detail", missing)
    assert client().get("/api/reports/7").status_code == 404
    report = tmp_path / "原文.pdf"
    report.write_bytes(b"original report")
    monkeypatch.setattr(
        "api.reports_api.catalog.report_file",
        lambda _: {"file_name": "原文.pdf", "file_path": str(report)},
    )
    response = client().get("/api/reports/7/download")
    assert response.content == b"original report"
    assert (
        "filename*=UTF-8''%E5%8E%9F%E6%96%87.pdf"
        in response.headers["content-disposition"]
    )


def test_catalog_retains_pagination_date_format_and_parameterized_filters(monkeypatch):
    pg = MagicMock()
    pg.__enter__.return_value = pg
    pg.fetch_one.return_value = {"n": 1}
    pg.fetch_all.return_value = [
        {
            "report_id": 7,
            "publish_date": date(2026, 11, 16),
            "created_at": datetime(2026, 11, 16, 9, 12),
        }
    ]
    factory = MagicMock(return_value=pg)
    monkeypatch.setattr(repo, "PgClient", factory)
    keyword = "x' OR 1=1 --"
    result = repo.list_reports(
        keyword=keyword, page=-1, page_size=200, analysis="pending", industry="软件"
    )
    assert result["page"] == 1 and result["page_size"] == 100
    assert result["items"][0]["publish_date"] == "2026-11-16"
    assert result["items"][0]["created_at"] == "2026-11-16 09:12"
    sql, args = pg.fetch_all.call_args.args
    assert keyword not in sql and f"%{keyword}%" in args
    assert "pending_ocr" in sql and "NOT IN ('done','failed')" in sql
    assert args[-2:] == (100, 0)
    factory.assert_called_once_with(read_only=True)


def test_catalog_translation_preference_and_forecasts_remain_unchanged(monkeypatch):
    pg = MagicMock()
    pg.__enter__.return_value = pg
    pg.fetch_one.return_value = {
        "report_id": 7,
        "content_text": "original",
        "content_text_cn": "中文" * 5000,
    }
    pg.fetch_all.return_value = [{"forecast_type": "eps", "forecast_value": 1.2}]
    monkeypatch.setattr(repo, "PgClient", lambda **kwargs: pg)
    result = repo.report_detail(7)
    assert len(result["content_text"]) == 8000 and result["content_text"].startswith(
        "中文"
    )
    assert (
        "content_text_cn" not in result
        and result["forecasts"][0]["forecast_value"] == 1.2
    )


@pytest.mark.parametrize("schema_version", [None, "v1.0", "v1.1"])
def test_report_detail_returns_only_display_fields_from_structure(monkeypatch, schema_version):
    anchor = {"page": 2, "block": "p2-b1", "quote": "1.40"}
    table = {"table": "p2-b1", "page": 2, "role": "primary", "unit": "HK$", "items": [
        {"metric": "eps", "metric_raw": "Diluted EPS", "series": [
            {"period": "FY26E", "period_key": "FY2026E", "kind": "estimate", "value_raw": "1.40", "anchors": [anchor]},
        ]},
    ]}
    rating = {"current": "Buy", "previous": "Hold", "anchors": [{**anchor, "quote": "Buy (prior: Hold)"}]}
    target_price = {"current": Decimal("18.50"), "previous": Decimal("16.25"), "currency": "HKD", "anchors": [anchor]}
    revisions = [{"table": "p3-b1", "page": 3, "items": []}]
    valuation = {"tables": [{"table": "p4-b1", "page": 4, "items": []}],
                 "findings": [{"text": "依据每股收益进行估值", "anchors": [anchor]}]}
    doc = {"report": {"rating": rating, "target_price": target_price, "subjects": []}, "financials": [table],
           "revisions": revisions, "thesis": {"summary": "观点"}, "catalysts": [], "risks": []}
    if schema_version == "v1.1":
        doc["valuation"] = valuation
    pg = MagicMock()
    pg.__enter__.return_value = pg
    pg.fetch_one.return_value = {
        "report_id": 7, "publish_date": date(2026, 12, 9), "created_at": datetime(2026, 12, 9, 8, 45),
        "target": "贵金属", "industry": "有色金属", "region": "北美", "market": "行业", "symbols": "GLD,SLV",
        "analysis_json": '{"analysis_version":4}', "structured_doc": doc if schema_version else None,
        "structure_schema_version": schema_version,
        "structure_extractor": f"structure-{schema_version}" if schema_version else None,
        "structure_created_at": datetime(2026, 12, 10, 3, 15, 12) if schema_version else None,
    }
    pg.fetch_all.return_value = [{"forecast_type": "eps", "forecast_value": Decimal("1.20")}]
    monkeypatch.setattr(repo, "PgClient", lambda **kwargs: pg)

    response = client().get("/api/reports/7")
    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "report_id": 7, "publish_date": "2026-12-09", "created_at": "2026-12-09 08:45",
        "target": "贵金属", "industry": "有色金属", "region": "北美", "market": "行业", "symbols": "GLD,SLV",
        "analysis_json": '{"analysis_version":4}', "content_text": "",
        "forecasts": [{"forecast_type": "eps", "forecast_value": 1.2}],
        "structure": {
            "schema_version": schema_version, "extractor": f"structure-{schema_version}",
            "created_at": "2026-12-10T03:15:12", "rating": rating,
            "target_price": {**target_price, "current": 18.5, "previous": 16.25},
            "financials": [table], "revisions": revisions,
            "valuation": valuation if schema_version == "v1.1" else {"tables": [], "findings": []},
        } if schema_version else None,
    }
    sql, args = pg.fetch_one.call_args.args
    assert "LEFT JOIN fin.report_doc" in sql and args == (7,)


def test_crawler_closes_after_a_failed_background_operation(monkeypatch):
    from importlib import import_module

    module = import_module("api.router")
    crawler = MagicMock()
    crawler.crawl_latest.side_effect = RuntimeError("upstream failed")
    monkeypatch.setattr(module, "get_crawler", lambda _: crawler)

    async def run():
        tasks = BackgroundTasks()
        await module.crawl_latest(SimpleNamespace(group_id="test", per_page=5), tasks)
        with pytest.raises(RuntimeError, match="upstream failed"):
            await tasks()

    asyncio.run(run())
    crawler.close.assert_called_once()


def test_pending_attachment_does_not_expose_topic_commentary_as_original(monkeypatch):
    pg = MagicMock()
    pg.__enter__.return_value = pg
    old = {"report_id": 7, "source": "zsxq_file", "extraction_status": "pending",
           "file_path": "scan.pdf", "content_text": "话题文字", "content_text_cn": "话题译文"}
    pg.fetch_one.side_effect = lambda *_: old.copy()
    pg.fetch_all.return_value = []
    monkeypatch.setattr(repo, "PgClient", lambda **kwargs: pg)
    assert repo.report_detail(7)["content_text"] == ""
    assert repo.report_body(7)["content_text"] == ""
    assert "NOT IN ('zsxq_topic','zsxq_topic_pdf_absent')" in pg.fetch_one.call_args.args[0]
    old.update(file_path=None, extraction_status="extracted", content_text="[[PDF_PAGE:1]]\n已识别原文")
    assert "已识别原文" in repo.report_body(7)["content_text"]
