from datetime import date
from decimal import Decimal

from harness.mcp.tools import reports
from skills.beta_alpha.skills.alpha import AlphaSkill


def _row(report_id, value, **overrides):
    return {
        "report_id": report_id, "org_name": f"机构{report_id}", "title": "示例研报",
        "publish_date": date(2026, 12, report_id),
        "source": "structured", "has_document": True, "subject": "300866 C1",
        "metric": "eps", "period": "FY2027E", "unit": "RMB mn", "currency": "CNY",
        "value": Decimal(value), "fact_type": "financial", "kind": "estimate",
        "period_source": None, "anchor": "p004b009", "confidence": None, "rating": None,
        **overrides,
    }


def test_tools_and_alpha_share_forecasts_with_stable_output_keys(monkeypatch):
    stock = {"ts_code": "300866.SZ", "name": "甲公司"}
    monkeypatch.setattr(reports, "resolve_one", lambda _: stock)
    repo = reports.finance_data.repo
    forecasts = [
        _row(8, "7", period="FY2027Q1E"),
        _row(7, "6", unit="USD mn", currency="USD"),
        _row(6, "4", unit="USD mn", currency="USD"),
        _row(5, "4"),
        _row(5, "99", source="v4", period="2027E", unit="元"),
        _row(4, "2", source="v4", has_document=False, period="2027E", unit="元", confidence=80),
        _row(3, "80", fact_type="target_price", kind="current", currency="USD", unit=None),
        _row(2, "110", fact_type="target_price", kind="current", currency="CNY", unit=None),
        _row(1, "90", source="v4", has_document=False, metric="target_price", period="NA", unit="元人民币"),
        _row(1, "90", source="v4", has_document=False, metric="target_price", period="NA", unit="元/股"),
    ]
    ratings = [
        _row(9, "0", fact_type="rating", rating="Overweight", unit=None),
        _row(5, "0", fact_type="rating", rating="Overweight", unit=None),
        _row(3, "0", fact_type="rating", rating="Neutral", unit=None),
        _row(2, "0", fact_type="rating", rating="Outperform", subject="行业指数"),
    ]
    monkeypatch.setattr(repo, "forecast_context_candidates", lambda *_: (forecasts, []))
    monkeypatch.setattr(repo, "alpha_input_candidates", lambda *_: (forecasts, [], [], []))

    def sell_side(ts_code, name, days):
        assert (ts_code, name, days) == ("300866.SZ", "甲公司", 365)
        return sorted(forecasts + ratings, key=lambda row: row["publish_date"], reverse=True)

    monkeypatch.setattr(repo, "sell_side_candidates", sell_side)

    result = reports.get_forecasts("甲公司")
    assert set(result) == {
        "stock", "divergence_stats", "recent_forecasts", "recent_views", "cv_hint", "source_counts",
    }
    assert result["source_counts"] == {"structured": 6, "v4": 2}
    assert AlphaSkill(llm=object()).analyze("甲公司", "300866.SZ")["forecast"] == result["divergence_stats"]
    stats = {row["unit"]: row for row in result["divergence_stats"] if row["forecast_type"] == "eps"}
    assert {unit: (r["n_forecasts"], r["mean"]) for unit, r in stats.items()} == {
        "元": (2, 3.0), "美元": (2, 5.0),
    }
    assert stats["元"]["direction"] == "上修"
    target, = [row for row in result["divergence_stats"] if row["forecast_type"] == "target_price"]
    assert (target["unit"], target["n_forecasts"], target["mean"]) == ("元", 2, 100.0)
    assert all(r["forecast_period"] != "2027Q1E" for r in result["divergence_stats"])
    quarter = next(row for row in result["recent_forecasts"] if row["forecast_period"] == "2027Q1E")
    assert (quarter["source"], quarter["page"], quarter["confidence"]) == ("structured", 4, None)
    legacy = next(row for row in result["recent_forecasts"] if row["report_id"] == 4)
    assert legacy["source"] == "v4" and "page" not in legacy and legacy["confidence"] == 80
    assert all(row["forecast_value"] != 99 for row in result["recent_forecasts"])
    assert sum(row["report_id"] == 1 for row in result["recent_forecasts"]) == 1

    summary = reports.summarize_sell_side("甲公司")
    assert set(summary) == {
        "stock", "days", "org_count", "orgs", "forecast_summary", "latest_detail",
        "source_counts", "target_price_summary", "ratings",
    }
    assert summary["source_counts"] == {"structured": 7, "v4": 2}
    assert summary["org_count"] == 9
    assert all("Q1" not in r["period_type"] for r in summary["forecast_summary"])
    assert summary["latest_detail"][0] == {
        "org": "机构8", "date": "2026-12-08", "title": "示例研报", "source": "structured",
        "page": 4, "forecast": "2027Q1E eps 7.0 元",
    }
    assert "page" not in next(r for r in summary["latest_detail"] if r["source"] == "v4")
    prices = summary["target_price_summary"]
    assert set(prices) == {"元", "美元"}
    assert (prices["元"]["report_count"], prices["元"]["mean"], prices["元"]["min"], prices["元"]["max"]) == (
        2, 100.0, 90.0, 110.0,
    )
    assert prices["元"]["latest"]["value"] == 110.0
    assert prices["美元"]["mean"] == 80.0
    assert summary["ratings"]["counts"] == {"Overweight": 2, "Neutral": 1}
    assert [(r["org"], r["date"]) for r in summary["ratings"]["latest"]] == [
        ("机构9", "2026-12-09"), ("机构5", "2026-12-05"), ("机构3", "2026-12-03"),
    ]


def test_duplicate_facts_from_one_report_do_not_create_divergence(monkeypatch):
    stock = {"ts_code": "300866.SZ", "name": "甲公司"}
    monkeypatch.setattr(reports, "resolve_one", lambda _: stock)
    repo = reports.finance_data.repo
    forecasts = [
        _row(2, "10", metric="net_margin", anchor="p005b005", table_role="primary"),
        _row(2, "10", metric="net_margin", anchor="p002b007"),
    ]
    monkeypatch.setattr(repo, "forecast_context_candidates", lambda *_: (forecasts, []))
    monkeypatch.setattr(repo, "sell_side_candidates", lambda *_: forecasts)

    result = reports.get_forecasts("甲公司")
    assert result["divergence_stats"] == []
    detail, = result["recent_forecasts"]
    assert detail["page"] == 2
    summary = reports.summarize_sell_side("甲公司")
    assert summary["forecast_summary"][0]["n_forecasts"] == 1
    assert len(summary["latest_detail"]) == 1

    forecasts.append(_row(
        1, "14", org_name="机构2", source="v4", has_document=False,
        metric="net_margin", period="2027E", unit="percent",
    ))
    stats, = reports.get_forecasts("甲公司")["divergence_stats"]
    assert (stats["n_forecasts"], stats["n_orgs"], stats["mean"], stats["unit"]) == (2, 1, 12.0, "%")
    assert reports.summarize_sell_side("甲公司")["forecast_summary"][0]["n_forecasts"] == 2
