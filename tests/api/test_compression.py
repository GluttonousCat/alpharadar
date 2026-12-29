"""Check the wire bytes and ASGI flush boundaries before client auto-decoding."""

import asyncio
import gzip
import json

import pytest
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from api.compression import JSONGZipMiddleware
from core.security import TokenPayload


JSON = (b"content-type", b"application/json; charset=utf-8")
BODY = b'"' + b"x" * 1022 + b'"'


def exchange(*, accept=b"gzip", method="GET", path="/api/test", status=200,
             headers=(JSON,), parts=(BODY,), immediate=False):
    """A buffered HTTP client alone cannot detect a delayed first SSE frame."""
    scope = {
        "type": "http", "method": method, "path": path,
        "headers": [] if accept is None else [(b"accept-encoding", accept)],
    }
    frames = [{"type": "http.response.start", "status": status, "headers": list(headers)}]
    frames.extend(
        {"type": "http.response.body", "body": part, "more_body": i < len(parts) - 1}
        for i, part in enumerate(parts)
    )
    sent = []

    async def send(message):
        sent.append(message)

    async def inner(scope, receive, send):
        for i, frame in enumerate(frames):
            await send(frame)
            if immediate:
                assert sent == frames[:i + 1]

    asyncio.run(JSONGZipMiddleware(inner)(scope, None, send))
    if immediate:
        assert sent[0]["headers"] == list(headers)
    return sent


def test_exact_threshold_chunked_json_preserves_bytes_and_headers():
    start, body = exchange(
        accept=b"br, GZip; Q=0.5",
        headers=(JSON, (b"vary", b"Origin"), (b"cache-control", b"private")),
        parts=(BODY[:500], BODY[500:], b""),
    )
    assert dict(start["headers"]) == {
        b"content-type": JSON[1], b"cache-control": b"private",
        b"content-encoding": b"gzip", b"content-length": str(len(body["body"])).encode(),
        b"vary": b"Origin, Accept-Encoding",
    }
    assert not body.get("more_body")
    assert gzip.decompress(body["body"]) == BODY


def test_existing_vary_fields_are_preserved_without_duplicates():
    vary = [(b"vary", b"Origin"), (b"vary", b"accept-encoding")]
    start, _ = exchange(headers=[JSON, *vary])
    assert [field for field in start["headers"] if field[0] == b"vary"] == vary


@pytest.mark.parametrize("accept", [None, b"br", b"xgzip", b"gzip;q=0", b"br, GZIP; q=0.000"])
def test_gzip_not_accepted(accept):
    exchange(accept=accept, immediate=True)


@pytest.mark.parametrize("status", [103, 204, 304])
def test_status_excluded_even_with_json_headers(status):
    exchange(status=status, parts=(b"",), immediate=True)


@pytest.mark.parametrize("media", [b"text/event-stream; charset=utf-8", b"application/octet-stream", b"text/html"])
def test_streams_and_html_flush_immediately(media):
    exchange(headers=((b"content-type", media),), parts=(b"data: first\n\n", BODY), immediate=True)


def test_head_assets_and_encoded_responses_bypass_compression():
    exchange(method="HEAD", parts=(b"",), immediate=True)
    exchange(path="/assets/example.json", immediate=True)
    exchange(headers=(JSON, (b"content-encoding", b"br")), immediate=True)


def test_small_and_empty_json_preserve_frames():
    exchange(headers=(JSON, (b"content-length", b"2")), parts=(b"{", b"}"), immediate=True)
    start, first, last = exchange(parts=(b"{", b"}"))
    assert start["headers"] == [JSON]
    assert first["body"] == b"{" and first["more_body"]
    assert last["body"] == b"}" and not last["more_body"]
    start, empty = exchange(parts=(b"",))
    assert start["headers"] == [JSON] and empty["body"] == b""


def test_inner_exception_propagates_during_buffering():
    async def broken(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [JSON]})
        await send({"type": "http.response.body", "body": BODY, "more_body": True})
        raise RuntimeError("interrupted")

    scope = {"type": "http", "method": "GET", "path": "/", "headers": [(b"accept-encoding", b"gzip")]}
    with pytest.raises(RuntimeError, match="interrupted"):
        asyncio.run(JSONGZipMiddleware(broken)(scope, None, None))


def test_real_app_dashboard_and_monitor_stream(monkeypatch):
    from app import app

    # Use the actual routers and auth stack without the production DB or lifespan jobs.
    user = TokenPayload(1, "sample", "admin", 0)
    monkeypatch.setattr("api.middleware.resolve_session", lambda _: user)
    rows = [
        {"ts_code": f"{i:06d}.SZ", "name": f"样本{i}", "score": 72 + i % 29,
         "close": (1000 + i * 37 % 15000) / 100, "as_of": "2026-12-28 15:00:00",
         "opportunity": "趋势回调" if i % 2 else "底部反转", "selected": True,
         "prices": [round((i + j * 13) / 100, 2) for j in range(8)]}
        for i in range(6000)
    ]

    def dashboard(*, min_numeric_score):
        assert min_numeric_score == 72
        return {"metadata": {"total": len(rows)}, "data": rows}

    monkeypatch.setattr("api.market_api.dashboard", dashboard)
    client = TestClient(app, headers={"Authorization": "Bearer offline-test"})
    del client.headers["accept-encoding"]
    url = "/api/v1/market/dashboard?min_numeric_score=72"
    plain = client.get(url)
    assert plain.status_code == 200 and "content-encoding" not in plain.headers
    assert "accept-encoding" not in plain.request.headers
    with client.stream("GET", url, headers={"Accept-Encoding": "gzip"}) as response:
        assert response.status_code == 200
        assert response.headers["content-encoding"] == "gzip"
        assert response.headers["vary"] == "Accept-Encoding"
        raw = b"".join(response.iter_raw())
        assert int(response.headers["content-length"]) == len(raw)
    assert gzip.decompress(raw) == plain.content
    assert len(raw) * 3 < len(plain.content)
    print(f"Dashboard fixture: {len(plain.content)} bytes -> {len(raw)} gzip bytes")

    # End the real monitor generator after its first frame instead of polling forever.
    state = {"state": {"message": "运行中" * 200}}
    monkeypatch.setattr("api.monitor_api._build_state", lambda: state)

    def finite_stream(content, **kwargs):
        async def first_frame():
            yield await anext(content)

        return StreamingResponse(first_frame(), **kwargs)

    monkeypatch.setattr("api.monitor_api.StreamingResponse", finite_stream)
    stream = client.post("/api/monitor/stream", headers={"Accept-Encoding": "gzip"})
    assert stream.status_code == 200 and "content-encoding" not in stream.headers
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.content == f"data: {json.dumps(state, ensure_ascii=False)}\n\n".encode()


def test_real_app_compresses_large_auth_error_only(monkeypatch):
    from app import app

    def denied(_):
        raise HTTPException(401, "拒绝" * 300)

    monkeypatch.setattr("api.middleware.resolve_session", denied)
    client = TestClient(app, headers={"Accept-Encoding": "gzip"})
    path = "/api/v1/market/dashboard"
    small = client.get(path)
    assert small.status_code == 401 and "content-encoding" not in small.headers
    large = client.get(path, headers={"Authorization": "Bearer offline-test"})
    assert large.status_code == 401 and large.headers["content-encoding"] == "gzip"
    assert large.json() == {"detail": "拒绝" * 300}
