# -*- encoding: utf-8 -*-
"""tools/cninfo downloader: downloading from the stored metadata (no network, temporary folders)."""
from __future__ import annotations

import json

import pytest

from tools.cninfo import downloader, store
from tools.cninfo.downloader import CninfoDownloader

META = {
    "announcements": {
        "1225042378": {
            "ts_code": "600958.SH", "title": "东方证券股份有限公司2025年年度报告摘要",
            "category": "ndbg", "report_year": 2025, "announce_ts": 1774627200000,
            "adjunct_url": "finalpage/2026-03-28/1225042378.PDF",
        },
        "1225305071": {
            "ts_code": "600958.SH", "title": "东方证券股份有限公司2025年年度报告",
            "category": "ndbg", "report_year": 2025, "announce_ts": 1774627200000,
            "adjunct_url": "finalpage/2026-03-28/1225305071.PDF",
        },
    },
    "state": {"meta": "done", "dl": "done", "error": None},
}
FULL_TEXT_URL = "finalpage/2026-03-28/1225305071.PDF"


class FakeClient:
    def __init__(self):
        self.urls = []

    def download_pdf(self, url, dest):
        self.urls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.7 fake")
        return True, dest.stat().st_size


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "META_ROOT", tmp_path / "meta")
    monkeypatch.setattr(downloader, "DOWNLOAD_ROOT", tmp_path / "downloads")
    store.META_ROOT.mkdir()
    store.save_stock_meta("600958.SH", json.loads(json.dumps(META)))
    return tmp_path / "downloads" / "600958.SH" / "2025_ndbg.pdf"


def test_download_from_meta_fetches_the_full_text_and_records_it(folders):
    client = FakeClient()
    stats = CninfoDownloader(client=client).download_from_meta("600958.SH", [2025], ("ndbg",))

    assert stats == {"downloaded": 1, "skipped": 0, "failed": 0}
    assert client.urls == [FULL_TEXT_URL]            # the summary is never fetched
    assert folders.read_bytes() == b"%PDF-1.7 fake"
    entry = store.load_stock_meta("600958.SH")["announcements"]["1225305071"]
    assert entry["download_status"] == "done"
    assert entry["file_size"] == folders.stat().st_size
    assert store.load_stock_meta("600958.SH")["announcements"]["1225042378"].get(
        "download_status") is None


def test_download_from_meta_skips_a_file_already_on_disk(folders):
    folders.parent.mkdir(parents=True)
    folders.write_bytes(b"%PDF-1.7 on disk")
    client = FakeClient()
    stats = CninfoDownloader(client=client).download_from_meta("600958.SH", [2025], ("ndbg",))

    assert stats == {"downloaded": 0, "skipped": 1, "failed": 0}
    assert client.urls == []
    assert folders.read_bytes() == b"%PDF-1.7 on disk"
    assert store.load_stock_meta("600958.SH")["announcements"]["1225305071"]["download_status"] == "done"


def test_download_from_meta_ignores_other_periods_and_categories(folders):
    client = FakeClient()
    stats = CninfoDownloader(client=client).download_from_meta(
        "600958.SH", [2025], ("bndbg", "yjdbg", "sjdbg"))
    assert stats == {"downloaded": 0, "skipped": 0, "failed": 0}
    assert client.urls == [] and not folders.exists()
