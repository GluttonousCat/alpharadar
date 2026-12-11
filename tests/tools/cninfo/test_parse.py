"""Batch parser tests with local files and stubbed Markdown conversion."""

from concurrent.futures import Future
import json
import os
import sys

import pytest

from tools.cninfo import downloader, generic, parse


@pytest.fixture
def report_file(tmp_path, monkeypatch):
    monkeypatch.setattr(parse, "DOWNLOAD_ROOT", tmp_path / "downloads")
    monkeypatch.setattr(parse, "MD_ROOT", tmp_path / "md")
    monkeypatch.setattr(generic, "extract", lambda md, *, audit: ({}, {}))

    def create(code="600188.SH", year=2026, category="bndbg"):
        pdf = parse.DOWNLOAD_ROOT / code / f"{year}_{category}.pdf"
        pdf.parent.mkdir(parents=True, exist_ok=True)
        pdf.touch()
        output = parse.MD_ROOT / code / f"{year}_{category}_items.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        return pdf, output

    return create


def test_category_limits_pdfs_and_default_falls_back(report_file, monkeypatch):
    annual, _ = report_file(category="ndbg")
    interim, output = report_file(category="bndbg")
    converted = []

    def convert(path):
        converted.append(path)
        return "" if path == str(annual) else "正文" * 1000

    monkeypatch.setattr(parse, "to_markdown", convert)
    assert parse.build_items("600188", year=2026, category="ndbg")["ok"] is False
    assert converted == [str(annual)]
    assert not output.exists()
    converted.clear()
    assert parse.build_items("600188", year=2026)["ok"]
    assert converted == [str(annual), str(interim)]
    converted.clear()
    assert parse.build_items("600188", year=2026, category="bndbg")["ok"]
    assert converted == [str(interim)]
    assert json.loads(output.read_text(encoding="utf-8")) == {
        "ts_code": "600188.SH", "report_year": 2026, "category": "bndbg", "items": {}, "sections": {},
    }


@pytest.mark.parametrize("offset, skip_existing, expected_skip", [
    (1, True, True), (0, True, False), (-1, True, False), (1, False, False),
])
def test_skip_existing_compares_corresponding_pdf_mtime(
    report_file, monkeypatch, offset, skip_existing, expected_skip
):
    pdf, output = report_file()
    _, other_output = report_file(category="ndbg")
    converted = []

    def convert(path):
        converted.append(path)
        return "正文" * 1000

    monkeypatch.setattr(parse, "to_markdown", convert)
    output.write_text("{}", encoding="utf-8")
    other_output.write_text("{}", encoding="utf-8")
    base = 1_700_000_000
    os.utime(pdf, (base, base))
    os.utime(output, (base + offset, base + offset))
    result = parse.build_items("600188.SH", year=2026, category="bndbg", skip_existing=skip_existing)
    assert result["ok"] and result.get("skipped", False) is expected_skip
    assert converted == ([] if expected_skip else [str(pdf)])


@pytest.mark.parametrize("workers", [1, 2])
def test_batch_cli_reports_worker_exception_after_processing_other_stocks(
    report_file, monkeypatch, capsys, workers
):
    good, _ = report_file("600188.SH")
    skipped, cached = report_file("601939.SH")
    broken, _ = report_file("601988.SH")
    cached.write_text("{}", encoding="utf-8")
    os.utime(skipped, (1_700_000_000, 1_700_000_000))
    monkeypatch.setattr(downloader, "_load_index_universe", lambda index: [
        {"ts_code": path.parent.name} for path in (broken, skipped, good)
    ])

    def convert(path):
        if path == str(broken):
            raise RuntimeError("conversion failed")
        assert path == str(good)
        return "正文" * 1000

    class Pool:
        def __init__(self, *, max_workers, mp_context):
            assert max_workers == 2 and mp_context.get_start_method() == "spawn"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def submit(self, worker, *args, **kwargs):
            assert worker is parse.build_items
            future = Future()
            try:
                future.set_result(worker(*args, **kwargs))
            except Exception as exc:
                future.set_exception(exc)
            return future

    monkeypatch.setattr(parse, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(parse, "to_markdown", convert)
    monkeypatch.setattr(sys, "argv", ["parse", "--index", "000300.SH", "--year", "2026",
                                     "--category", "bndbg", "--workers", str(workers)])
    assert parse.main() == 1
    output = capsys.readouterr().out
    assert "[INDEX] ok=1 skipped=1 err=1" in output
    assert "[ERR] 601988.SH RuntimeError: conversion failed" in output
