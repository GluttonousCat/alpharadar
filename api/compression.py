"""Gzip negotiated JSON responses without holding up event streams or downloads."""

import gzip

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def _accepts_gzip(headers: Headers) -> bool:
    for value in headers.getlist("accept-encoding"):
        for item in value.lower().split(","):
            coding, *params = item.split(";")
            if coding.strip() != "gzip":
                continue
            for param in params:
                key, _, quality = param.partition("=")
                if key.strip() == "q":
                    try:
                        return 0 < float(quality) <= 1
                    except ValueError:
                        return False
            return True
    return False


class JSONGZipMiddleware:
    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.minimum_size = minimum_size

    def _eligible(self, start: Message) -> bool:
        if start["status"] < 200 or start["status"] in (204, 304):
            return False
        headers = Headers(raw=start.get("headers", []))
        content_type = headers.get("content-type", "").lower()
        if "content-encoding" in headers or not content_type.startswith("application/json"):
            return False
        length = headers.get("content-length")
        return length is None or int(length) >= self.minimum_size

    @staticmethod
    async def _send_compressed(start: Message, body: bytes, send: Send) -> None:
        # Level 5 kept nearly the same size as 6 on market rows at lower CPU cost.
        compressed = await run_in_threadpool(gzip.compress, body, compresslevel=5, mtime=0)
        headers = Headers(raw=start["headers"]).mutablecopy()
        headers["content-encoding"] = "gzip"
        headers["content-length"] = str(len(compressed))
        vary = ", ".join(headers.getlist("vary"))
        if "accept-encoding" not in (key.strip().lower() for key in vary.split(",")):
            headers["vary"] = f"{vary}, Accept-Encoding" if vary else "Accept-Encoding"
        await send({**start, "headers": headers.raw})
        await send({"type": "http.response.body", "body": compressed})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] == "HEAD"
            or scope["path"].startswith("/assets/")
            or not _accepts_gzip(Headers(scope=scope))
        ):
            await self.app(scope, receive, send)
            return

        start: Message | None = None
        chunks: list[Message] = []

        async def send_json(message: Message) -> None:
            nonlocal start
            if message["type"] == "http.response.start" and self._eligible(message):
                start = message
                return
            if start is None:
                await send(message)
                return

            # Keep original frames for short responses with no declared length
            # and for extensions such as http.response.pathsend.
            chunks.append(message)
            if message["type"] == "http.response.body":
                if message.get("more_body", False):
                    return
                body = b"".join(chunk.get("body", b"") for chunk in chunks)
                if body and len(body) >= self.minimum_size:
                    chunks.clear()
                    await self._send_compressed(start, body, send)
                    start = None
                    return
            await send(start)
            start = None
            for chunk in chunks:
                await send(chunk)

        await self.app(scope, receive, send_json)
