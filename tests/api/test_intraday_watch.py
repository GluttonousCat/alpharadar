from copy import deepcopy

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest

from api.market_api import market_router
from api.middleware import AuthMiddleware


def client(auth=False):
    app = FastAPI()
    app.include_router(market_router)
    if auth:
        app.add_middleware(AuthMiddleware)
    return TestClient(app)


@pytest.mark.parametrize("path", ["/intraday", "/intraday/600000.SH?run_id=2026-11-17_1130"])
def test_intraday_reports_and_charts_require_auth(path):
    assert client(True).get("/api/v1/market" + path).status_code == 401


def test_no_report_does_not_fabricate_an_intraday_recommendation(monkeypatch):
    monkeypatch.setattr("api.market_api.intraday_dashboard", lambda: None)
    response = client().get("/api/v1/market/intraday")
    assert response.status_code == 200 and response.json()["as_of"] is None
    assert response.json()["data"] == []


@pytest.fixture
def report():
    bars = [{"bar_end": f"2026-11-17 {hour}:30:00", "open": 10, "close": 10.2,
             "high": 10.3, "low": 9.95, "volume": 32500} for hour in (10, 11)]
    return {
        "run_id": "2026-11-17_1130", "as_of": bars[-1]["bar_end"],
        "data": [
            {"ts_code": "600001.SH", "score": 79, "reason": "其他标的", "today_bars": []},
            {"ts_code": "600000.SH", "score": 78, "risk_pct": 2.4, "name": "样本",
             "evidence": {"volume_ratio": 1.5, "state": "量价承接"},
             "observed_at": bars[-1]["bar_end"], "today_bars": bars,
             "reason": "等待盘后复核", "trend60": {"origin": bars[0]["bar_end"]},
             "confirmation_30f": {"status": "quiet_hold", "evidence": "缩量守稳"}},
        ],
        "hourly_watches": [{"ts_code": "600002.SH", "at": bars[0]["bar_end"], "reason": "保留"}],
    }


def test_intraday_projects_only_candidate_fields(monkeypatch, report):
    original = deepcopy(report)
    monkeypatch.setattr("api.market_api.intraday_dashboard", lambda: report)
    response = client().get("/api/v1/market/intraday")
    assert response.status_code == 200
    assert report == original
    for row in original["data"]:
        for key in ("evidence", "observed_at", "today_bars", "reason"):
            row.pop(key, None)
    assert response.content == JSONResponse(original).body
    assert len(response.content) < .55 * len(JSONResponse(report).body)


@pytest.mark.parametrize("period", ["60F", "30F", "1D"])
def test_intraday_detail_reuses_requested_report(monkeypatch, report, period):
    reads = []
    monkeypatch.setattr("skills.trend.intraday.intraday_report", lambda run: reads.append(run) or report)
    chart = {"data": [], "issue": "行情不完整", "timeframe": period}
    monkeypatch.setattr("skills.trend.intraday.chart_at_snapshot", lambda *args: dict(chart))
    response = client().get(f"/api/v1/market/intraday/600000.SH?run_id={report['run_id']}&timeframe={period}")
    assert response.status_code == 200
    row = report["data"][1]
    assert response.json() == {**chart, "row": {"today_bars": row["today_bars"], "reason": row["reason"]}}
    assert reads == [report["run_id"]]


def test_intraday_other_watch_and_missing_candidate(monkeypatch, report):
    monkeypatch.setattr("skills.trend.intraday.intraday_report", lambda run: report)
    monkeypatch.setattr("skills.trend.intraday.chart_at_snapshot", lambda *args: {"data": []})
    c = client()
    path = "/api/v1/market/intraday/"
    assert c.get(path + "600002.SH?run_id=2026-11-17_1130").json() == {"data": []}
    assert c.get(path + "600003.SH?run_id=2026-11-17_1130").status_code == 404
    assert c.get(path + "600000.SH?run_id=2026-11-17_1030").status_code == 404


def test_chart_parameters_and_report_identity_are_checked(monkeypatch):
    seen = []
    monkeypatch.setattr("api.market_api.intraday_chart", lambda *a: seen.append(a) or {"data": []})
    c = client()
    assert c.get("/api/v1/market/intraday/bad?run_id=2026-11-17_1130").status_code == 422
    assert c.get("/api/v1/market/intraday/600000.SH?run_id=../bad").status_code == 422
    assert c.get("/api/v1/market/intraday/600000.SH?run_id=2026-11-17_1200").status_code == 422
    assert c.get("/api/v1/market/intraday/600000.SH?run_id=2026-11-17_1130&timeframe=5F").status_code == 422
    assert not seen
    assert c.get("/api/v1/market/intraday/600000.SH?run_id=2026-11-17_1130").status_code == 200
    assert c.get("/api/v1/market/intraday/600000.SH?run_id=2026-11-17_1500&timeframe=1D").status_code == 200
    assert c.get("/api/v1/market/intraday/600000.SH?run_id=2026-11-17_1130&timeframe=30F").status_code == 200
    assert seen == [("600000.SH", "2026-11-17_1130", "60F"), ("600000.SH", "2026-11-17_1500", "1D"),
                    ("600000.SH", "2026-11-17_1130", "30F")]
