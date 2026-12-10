import json
from datetime import datetime

import pytest

from workflows.reports import reanalyze


def test_preview_filters_versions_and_sources_and_returns_stable_cursor(monkeypatch, tmp_path, capsys):
    original = tmp_path / "scan.pdf"
    original.touch()
    rows = [
        {"report_id": rid, "title": str(rid), "file_path": None,
         "analysis_json": stored, "has_body": body}
        for rid, stored, body in [(5, '{"analysis_version":99}', True),
                                (4, json.dumps({"analysis_version": str(reanalyze.ANALYSIS_VERSION)}), True),
                                (3, '{}', False), (2, '{bad', True), (1, None, False)]
    ]
    rows[-1]["file_path"] = str(original)

    def page(limit, before_id, report_id):
        return [row for row in rows if (before_id is None or row["report_id"] < before_id)
                and (report_id is None or row["report_id"] == report_id)][:limit]

    monkeypatch.setattr(reanalyze.report_analysis, "completed_attachment_page", page)
    monkeypatch.setattr(reanalyze, "upgrade", lambda rid: pytest.fail("preview invoked model"))
    assert reanalyze.main(["--limit", "1"]) == 0
    assert "--before-id 2" in capsys.readouterr().out
    assert reanalyze.candidates(5, before_id=2) == ([(1, "1", 0)], None)
    assert reanalyze.candidates(5, report_id=3) == ([], None)


def test_explicit_apply_continues_after_individual_failure(monkeypatch, capsys):
    monkeypatch.setattr(reanalyze, "candidates", lambda *args: ([(8, "甲", 1), (7, "乙", 2)], None))

    def submit(kind, report_id):
        assert kind == "report_upgrade"
        if report_id == 8:
            raise ValueError("model unavailable")

    monkeypatch.setattr(reanalyze, "enqueue", submit)
    assert reanalyze.main(["--apply"]) == 1
    output = capsys.readouterr().out
    assert "--report-id 8 --apply" in output and "#7 已排队" in output


def test_unread_scope_queues_ocr_only_for_pdfs_without_their_own_text(monkeypatch, tmp_path):
    stamped, text = tmp_path / "stamped.pdf", tmp_path / "text.pdf"
    stamped.touch()
    text.touch()
    monkeypatch.setattr(reanalyze.report_analysis, "extracted_attachments", lambda: [
        {"report_id": 1, "title": "甲", "file_path": str(stamped)},
        {"report_id": 2, "title": "乙", "file_path": str(text)},
        {"report_id": 3, "title": "丙", "file_path": str(tmp_path / "missing.pdf")},
    ])
    pages = {str(stamped): ["知识星球：<账号>的研报圈"] * 3,
             str(text): ["正文" * 200 + f"第{i}页" for i in range(3)]}
    monkeypatch.setattr("tools.pdf.text.extract_text_pages", lambda path: pages[path])
    queued = []
    monkeypatch.setattr(reanalyze, "enqueue", lambda kind, report_id: queued.append((kind, report_id)))
    assert reanalyze.main(["--unread", "--apply"]) == 0
    assert queued == [("report_ocr", 1)]


def test_structure_redo_previews_and_queues_only_the_requested_report(monkeypatch, tmp_path, capsys):
    from skills.report.structure import EXTRACTOR
    from tools.finance import report_doc, report_parse
    from tools.pdf.parse import PARSE_VERSION

    path = tmp_path / "report.pdf"
    path.touch()
    base = {"file_path": str(path), "extractor": EXTRACTOR, "parser": report_parse.PARSER,
            "parse_version": PARSE_VERSION, "parse_at": datetime(2026, 12, 10, 8),
            "doc_at": datetime(2026, 12, 10, 9), "missing": 0, "file_size": 0, "parse_complete": True}
    rows = [
        {**base, "report_id": 8, "title": "current"},
        {**base, "report_id": 7, "title": "old version", "extractor": "structure-v1.0"},
        {**base, "report_id": 6, "title": "new parse", "parse_at": datetime(2026, 12, 10, 10)},
        {**base, "report_id": 5, "title": "no document", "extractor": None},
        {**base, "report_id": 4, "title": "file replaced", "file_size": 128},
        {**base, "report_id": 3, "title": "partial parse", "parse_complete": False},
    ]

    def page(before_id, limit, *, report_id, redo):
        return [row for row in rows if (report_id is None or row["report_id"] == report_id)
                and (before_id is None or row["report_id"] < before_id)
                and (redo or row["extractor"] is None)][:limit]

    monkeypatch.setattr(report_doc, "unstructured", page)
    queued = []
    monkeypatch.setattr(reanalyze, "enqueue", lambda kind, **params: queued.append((kind, params)))
    assert reanalyze.main(["--structure", "--redo", "--report-id", "7"]) == 0
    assert not queued
    output = capsys.readouterr().out
    assert "候选 1 篇" in output and "#7" in output and "#6" not in output
    assert reanalyze.main(["--structure", "--redo", "--report-id", "7", "--apply"]) == 0
    assert queued == [("report_structure", {"report_id": 7, "redo": True})]
    assert reanalyze.unstructured(6, redo=True) == ([(7, "old version"), (6, "new parse"), (5, "no document"),
                                                     (4, "file replaced"), (3, "partial parse")], None)
    assert reanalyze.unstructured(5) == ([(5, "no document")], None)
    with pytest.raises(SystemExit) as error:
        reanalyze.main(["--redo"])
    assert error.value.code == 2


def test_upgrade_rechecks_version_before_model_call(monkeypatch):
    from skills.base import SkillContext
    from skills.report.skill import ReportSkill

    monkeypatch.setattr(reanalyze.report_analysis, "extraction_candidates", lambda *args: [
        {"report_id": 7, "analysis_status": "done",
         "analysis_json": json.dumps({"analysis_version": reanalyze.ANALYSIS_VERSION})},
    ])
    skill = ReportSkill()
    monkeypatch.setattr(skill, "_extract_one", lambda *args: pytest.fail("newer result must be preserved"))
    context = SkillContext()
    skill._run_extract(context, {"report_id": 7, "upgrade_only": True})
    assert context.result["skipped"] == [7]
