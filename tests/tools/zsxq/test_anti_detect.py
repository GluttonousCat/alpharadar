# -*- encoding: utf-8 -*-
"""tools/zsxq/anti_detect: one browser identity, the same on every request"""
from tools.zsxq.anti_detect import AntiDetectManager


def test_every_call_names_the_same_browser_and_platform():
    """Agents rotating next to fixed client hints — a Mac or a Firefox one call, Chrome on
    Windows the next — are a signature in themselves."""
    headers = [AntiDetectManager("cookie").get_headers() for _ in range(30)]
    assert {header["User-Agent"] for header in headers} == {AntiDetectManager.USER_AGENT}
    assert {header["Sec-Ch-Ua"] for header in headers} == {
        '"Google Chrome";v="137", "Chromium";v="137", "Not/A)Brand";v="24"'}
    assert "Chrome/137.0.0.0" in headers[0]["User-Agent"] and "Windows" in headers[0]["User-Agent"]
    assert headers[0]["Sec-Ch-Ua-Platform"] == '"Windows"'
    assert len({header["X-Request-Id"] for header in headers}) == 30     # renewed per request, as a browser does


def test_the_identity_carries_no_cookie_and_names_the_browser():
    identity = AntiDetectManager("cookie").identity()
    assert "Cookie" not in identity
    assert identity["User-Agent"] == AntiDetectManager.USER_AGENT and identity["Referer"] == "https://wx.zsxq.com/"
