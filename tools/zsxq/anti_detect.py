#!/usr/bin/env python3
"""
Anti-detection module: one steady browser identity for everything the group's servers see.
"""
import random
import time
from typing import Dict

from core.logger import get_logger

logger = get_logger(__name__)


class AntiDetectManager:
    """The identity is fixed. A browser does not change its User-Agent between two
    calls on one account, and the client hints have to name the same browser and
    platform: agents rotating next to fixed hints are a signature in themselves.
    Only what a browser renews on every request is generated here."""

    USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36")
    LANGUAGE = "zh-CN,zh;q=0.9,en;q=0.8,zh-TW;q=0.7"

    def __init__(self, cookie: str):
        self.cookie = cookie

    def identity(self) -> Dict[str, str]:
        """What every request carries, a plain file download included: without it such
        a request announces ``python-requests`` to the file server."""
        return {
            "User-Agent": self.USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": self.LANGUAGE,
            "Referer": "https://wx.zsxq.com/",
        }

    def get_headers(self) -> Dict[str, str]:
        """Headers of one call to the API."""
        return {
            **self.identity(),
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Cache-Control": "no-cache",
            "Cookie": self.cookie,
            "Origin": "https://wx.zsxq.com",
            "Pragma": "no-cache",
            "Sec-Ch-Ua": '"Google Chrome";v="137", "Chromium";v="137", "Not/A)Brand";v="24"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "X-Request-Id": f"req-{random.randint(100000000000, 999999999999)}",
            "X-Timestamp": str(int(time.time())),
            "X-Version": "2.77.0",
        }

    def long_delay(self):
        """Long sleep."""
        delay = random.uniform(60, 120)  # 60-120 seconds
        logger.info(f"🛌 长休眠: {delay:.1f}秒")
        time.sleep(delay)
