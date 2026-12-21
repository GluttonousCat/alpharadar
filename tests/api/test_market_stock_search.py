import asyncio
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import market_api
from api.middleware import AuthMiddleware
from tools.market import queries


PATH = "/api/v1/market/stocks/search"
RUN = "b38deaca-1111-4444-8888-012345678901"
AS_OF = "2026-12-18 15:00:00"


def client(auth=False):
    app = FastAPI()
    app.include_router(market_api.market_router)
    if auth:
        app.add_middleware(AuthMiddleware)
    return TestClient(app)


def stock(code, rank):
    return {"ts_code": code, "symbol": code[:6], "name": "五 粮 液", "market": "主板",
            "industry_l2": "白酒", "listed": True, "rank": rank}


@pytest.mark.parametrize("raw,normalized,rank,label", [
    (" 000858.sz ", "000858.SZ", 0, "code"),
    ("000858", "000858", 1, "symbol"),
    ("五　粮\t液", "五粮液", 2, "name"),
    ("w ly", "WLY", 3, "alias"),
    (r"a%_\b", r"A\%\_\\B", 6, "name_contains"),
])
def test_search_resolves_dictionary_match_and_unfiltered_signal(monkeypatch, raw, normalized, rank, label):
    def search(term, limit):
        assert (term, limit) == (normalized, 11)
        return [stock("000858.SZ", rank)]

    def signals(run_id, codes):
        assert run_id == RUN and codes == ["000858.SZ"]
        return {"run_id": RUN, "as_of": AS_OF, "signals": {
            "000858.SZ": {"name": "五粮液", "state": "未入选", "score": 0, "eligible": False, "other": 9},
        }}

    monkeypatch.setattr(queries, "_search_stocks", search)
    monkeypatch.setattr(queries, "snapshot_signals", signals)
    response = client().get(PATH, params={"q": raw, "run_id": RUN})
    assert response.status_code == 200
    row = stock("000858.SZ", rank)
    row.pop("rank")
    assert response.json() == {"query": raw, "run_id": RUN, "as_of": AS_OF, "truncated": False,
                               "items": [{**row, "match": label, "screen": {
                                   "in_snapshot": True, "name": "五粮液", "state": "未入选",
                                   "score": 0, "eligible": False, "pattern_label": None}}]}


def test_same_names_bind_by_code_and_only_returned_rows_read_latest_snapshot(monkeypatch):
    def search(term, limit):
        assert (term, limit) == ("五", 3)
        return [stock("000858.SZ", 4), stock("600001.SH", 4), stock("600002.SH", 5)]

    def signals(run_id, codes):
        assert run_id is None and codes == ["000858.SZ", "600001.SH"]
        return {"run_id": RUN, "as_of": AS_OF, "signals": {
            "600001.SH": {"eligible": True, "score": 90, "state": "候选", "pattern_label": "趋势回调"},
        }}

    monkeypatch.setattr(queries, "_search_stocks", search)
    monkeypatch.setattr(queries, "snapshot_signals", signals)
    result = client().get(PATH, params={"q": "五", "limit": 2}).json()
    assert result["truncated"] and result["run_id"] == RUN
    first, second = result["items"]
    assert first["match"] == second["match"] == "name_prefix"
    assert first["screen"] == {"in_snapshot": False, "name": None, "state": None, "score": None,
                               "eligible": None, "pattern_label": None}
    assert second["screen"]["eligible"] is True and second["screen"]["pattern_label"] == "趋势回调"


def test_empty_search_and_missing_snapshot(monkeypatch):
    monkeypatch.setattr(queries, "_search_stocks", lambda *_: [])
    monkeypatch.setattr(queries, "snapshot_signals", lambda *_: {"run_id": None, "as_of": None, "signals": {}})
    assert client().get(PATH, params={"q": "无", "limit": 20}).json() == {
        "query": "无", "items": [], "truncated": False, "run_id": None, "as_of": None,
    }


def test_search_rejects_invalid_parameters_and_requires_auth(monkeypatch):
    monkeypatch.setattr(market_api, "search_stocks", lambda *_: pytest.fail("unexpected search"))
    http = client()
    for params in ({}, {"q": ""}, {"q": "\t　 "}, {"q": "a" * 33}, {"q": "a", "limit": 0},
                   {"q": "a", "limit": 21}, {"q": "a", "run_id": "invalid"}):
        assert http.get(PATH, params=params).status_code == 422
    assert client(auth=True).get(PATH, params={"q": "五粮液"}).status_code == 401


def test_search_runs_off_event_loop(monkeypatch):
    caller = threading.get_ident()
    monkeypatch.setattr(market_api, "search_stocks", lambda *_: threading.get_ident())
    assert asyncio.run(market_api.market_stock_search("五粮液")) != caller
