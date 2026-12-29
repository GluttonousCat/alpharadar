import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from core.offpeak import OffPeakEnded
from skills.report import parse
from skills.report import prompts
from tools.finance.report_parse import PARSER
from tools.pdf.layout import LayoutUnavailable
from tools.pdf.parse import PARSE_VERSION, Parsed


def _page(number):
    return {"page": number, "blocks": [{"kind": "title", "box": [40, 40, 300, 70], "score": 0.9,
                                        "text": f"Title {number}", "source": "text_layer", "missing": False}]}


def _body():
    return Parsed([_page(1), _page(2)], 2).text


def _arrange(monkeypatch, tmp_path, *, kept=None, body="old body", outcome="parsed", suffix=".pdf", pages=None,
             read_page=None, stats=None):
    """A report whose PDF parse is a stand-in: it reports two pages and ends as ``outcome``
    says. ``kept`` is what an earlier run left in fin.report_parse."""
    path = tmp_path / f"note{suffix}"
    path.write_bytes(b"%PDF-1.4")
    row = {"report_id": 7, "file_path": str(path), "content_text": body}
    commits = []
    spy = Mock()
    spy.parsed = Parsed(pages or [_page(1), _page(2)], 2)

    def parse_pdf(path, detect, *, readers, done, on_page, cover=None):
        spy(path=path, detect=detect, readers=readers, done=done, cover=cover)
        for page in spy.parsed.pages if outcome != "nothing" else []:
            if page["page"] not in done:
                if read_page:
                    read_page(readers, page["page"])
                on_page(page)
        if outcome == "cutoff":
            raise OffPeakEnded()
        if outcome == "crash":
            raise RuntimeError("detector failed")
        if outcome == "unavailable":
            raise LayoutUnavailable("no detector")
        return Parsed([], 2) if outcome == "nothing" else spy.parsed

    monkeypatch.setattr(parse.report_analysis, "load_report", lambda _: row)
    stored = {**_stored(path, kept), "stats": stats} if kept else None
    monkeypatch.setattr(parse.report_parse, "load_parse", Mock(return_value=stored))
    spy.stats = []

    def save_parse(report_id, parser, version, file_size, page_count, pages, missing, *, stats):
        commits.append((parser, version, file_size, page_count, [page["page"] for page in pages], missing))
        spy.stats.append(json.loads(json.dumps(stats)))
        return 1

    monkeypatch.setattr(parse.report_parse, "save_parse", save_parse)
    monkeypatch.setattr(parse.report_text, "save_ocr_text", Mock(return_value=outcome != "orphan"))
    monkeypatch.setattr("tools.pdf.page_count", lambda _: 2)
    monkeypatch.setattr("tools.pdf.parse.parse_pdf", parse_pdf)
    return path, spy, commits


def _stored(path, pages):
    return {"parser": PARSER, "version": PARSE_VERSION, "file_size": path.stat().st_size, "page_count": 2,
            "parse_json": pages, "missing": 0}                  # JSONB comes back as the list itself


def test_a_report_parsed_for_this_file_with_its_body_saved_is_left_alone(monkeypatch, tmp_path):
    _path, spy, commits = _arrange(monkeypatch, tmp_path, kept=[_page(1), _page(2)], body=_body())
    assert parse.parse_report(7) is True
    assert commits == [] and not parse.report_text.save_ocr_text.called
    assert not spy.called


def test_a_parse_of_another_file_is_made_again(monkeypatch, tmp_path):
    path, spy, _commits = _arrange(monkeypatch, tmp_path, body=_body())
    parse.report_parse.load_parse.return_value = {**_stored(path, [_page(1), _page(2)]),
                                                  "file_size": path.stat().st_size + 1}
    assert parse.parse_report(7) is True
    assert spy.call_args.kwargs["done"] == set()
    # The page is read with wherever the forwarding channel printed its marks blanked.
    assert spy.call_args.kwargs["cover"] is parse.covered


def test_a_parse_stored_by_another_version_of_the_parser_is_made_again(monkeypatch, tmp_path):
    path, spy, _commits = _arrange(monkeypatch, tmp_path, kept=[_page(1), _page(2)], body=_body())
    parse.report_parse.load_parse.return_value = {**_stored(path, [_page(1), _page(2)]), "version": PARSE_VERSION - 1}
    assert parse.parse_report(7) is True
    assert spy.call_args.kwargs["done"] == set()
    # A page list stored as text, from before the column turned JSONB, is still read.
    stored = {**_stored(path, [_page(1), _page(2)]), "parse_json": json.dumps([_page(1), _page(2)])}
    assert [page["page"] for page in parse.kept_pages(stored, path.stat().st_size)] == [1, 2]


def test_pages_kept_from_an_interrupted_run_are_not_parsed_again(monkeypatch, tmp_path):
    path, spy, commits = _arrange(monkeypatch, tmp_path, kept=[_page(1)])
    assert parse.parse_report(7) is True
    assert spy.call_args.kwargs["done"] == {1}
    assert commits[-1][:5] == (PARSER, PARSE_VERSION, path.stat().st_size, 2, [1, 2])
    assert parse.report_text.save_ocr_text.call_args.args == (7, _body())


def test_every_page_is_committed_as_it_completes(monkeypatch, tmp_path):
    _path, spy, commits = _arrange(monkeypatch, tmp_path)
    parse.parse_report(7)
    assert [commit[4] for commit in commits] == [[1], [1, 2]]
    assert spy.stats[-1] == {"pages": 2, "vision_pages": 0, "calls": 0, "by_page": {"1": {"calls": 0}, "2": {"calls": 0}}}


def test_vision_usage_is_saved_with_the_page_and_accumulates_after_resume(monkeypatch, tmp_path):
    answers = iter(["【1】正文", "Unseparated 1 2\nAnother 3 4", "Year | Multiple\n2026 | 2x"])
    model = Mock()

    def invoke(messages, *, on_usage):
        answer = next(answers)
        if "Multiple" not in answer:
            on_usage(SimpleNamespace(prompt_tokens=10, completion_tokens=3))
        return answer

    model.invoke.side_effect = invoke
    monkeypatch.setattr("core.llm.get_vision_llm", lambda: model)

    def read_page(readers, number):
        assert number == 2
        assert readers["page"]([("text", "image", [1])]) == {1: "正文"}
        assert readers["table"]("table") == "Year | Multiple\n2026 | 2x"

    previous = {"by_page": {"1": {"calls": 2, "prompt_tokens": 50, "completion_tokens": 9}, "2": {"calls": 1}}}
    _path, spy, commits = _arrange(monkeypatch, tmp_path, kept=[_page(1), _unread(2)], read_page=read_page, stats=previous)
    assert parse.parse_report(7)
    assert model.invoke.call_count == 3 and commits[-1][4] == [1, 2]
    assert spy.stats[-1] == {"pages": 2, "vision_pages": 2, "calls": 6, "prompt_tokens": 70, "completion_tokens": 15,
                            "by_page": {"1": {"calls": 2, "prompt_tokens": 50, "completion_tokens": 9},
                                        "2": {"calls": 4, "prompt_tokens": 20, "completion_tokens": 6}}}


def test_parse_repository_binds_pages_and_usage_in_the_same_upsert(monkeypatch):
    from storage.repositories import report_parse as repository

    connection = MagicMock()
    pg = connection.__enter__.return_value
    pg.execute.return_value = 1
    ensure_schema = Mock()
    monkeypatch.setattr(repository, "PgClient", Mock(return_value=connection))
    monkeypatch.setattr(repository, "ensure_report_parse_schema", ensure_schema)
    pages = [_page(1)]
    stats = {"pages": 1, "vision_pages": 1, "calls": 1, "by_page": {"1": {"calls": 1}}}
    assert repository.save_parse(7, PARSER, PARSE_VERSION, 10, 1, pages, 0, stats=stats) == 1
    ensure_schema.assert_called_once_with()
    sql, params = pg.execute.call_args.args
    assert "stats=EXCLUDED.stats" in sql
    assert params[5].adapted == pages and params[7].adapted == stats

    pg.fetch_one.return_value = {"parse_json": pages, "stats": stats}
    assert repository.load_parse(7) == pg.fetch_one.return_value
    assert "stats" in pg.fetch_one.call_args.args[0]


@pytest.mark.parametrize("outcome", ("unavailable", "crash", "nothing"))
def test_a_parse_that_recovers_nothing_leaves_the_other_routes_in_charge(monkeypatch, tmp_path, outcome):
    _path, _spy, _commits = _arrange(monkeypatch, tmp_path, outcome=outcome)
    assert parse.parse_report(7) is False
    assert not parse.report_text.save_ocr_text.called


def test_a_report_merged_away_while_it_was_parsed_is_not_written_back(monkeypatch, tmp_path):
    _path, _spy, _commits = _arrange(monkeypatch, tmp_path, outcome="orphan")
    assert parse.parse_report(7) is False
    assert parse.report_text.save_ocr_text.call_args.args == (7, _body())


def test_the_end_of_the_window_stops_the_parse_and_keeps_what_was_done(monkeypatch, tmp_path):
    _path, _spy, commits = _arrange(monkeypatch, tmp_path, outcome="cutoff")
    with pytest.raises(OffPeakEnded):
        parse.parse_report(7)
    assert [commit[4] for commit in commits] == [[1], [1, 2]]
    assert not parse.report_text.save_ocr_text.called


@pytest.mark.parametrize("kind", ("docx", "absent"))
def test_only_an_existing_pdf_is_parsed(monkeypatch, tmp_path, kind):
    path, spy, _commits = _arrange(monkeypatch, tmp_path, suffix=".docx" if kind == "docx" else ".pdf")
    if kind == "absent":
        path.unlink()
    assert parse.parse_report(7) is False
    assert not spy.called and not parse.report_parse.load_parse.called


def test_the_page_reader_sends_the_parts_of_a_page_in_one_request_and_each_fallback_gets_its_prompt(monkeypatch):
    answers = iter(["**【1】Title**\n【2】\n【3】无\n【4】图表类型：柱状图", "无", "No text content", "图表类型：柱状图"])
    seen = []

    def ocr(b64, prompt, vision, request=""):
        seen.append((b64, prompt, vision, request))
        return next(answers)

    monkeypatch.setattr("core.llm.get_vision_llm", lambda: "vision")
    monkeypatch.setattr("tools.pdf.ocr.ocr_page_png", ocr)
    readers = parse._readers()
    parts = [("text", "dGV4dA==", [1, 2]), ("table", "dGFibGU=", [3]), ("figure", "ZmlndXJl", [4])]
    # A blank word is nothing for a table or a figure; a text block is kept as the answer gives it.
    assert readers["page"](parts) == {1: "Title", 2: "", 3: "", 4: "图表类型：柱状图"}
    assert [readers[kind]("aGVsbG8=") for kind in ("text", "table", "figure")] == ["", "", "图表类型：柱状图"]
    assert seen[0] == (["dGV4dA==", "dGFibGU=", "ZmlndXJl"], prompts.VISION_PARSE_PAGE_PROMPT, "vision",
                       "共 3 张图片：第 1 张是文本拼接图（区块 1–2）；第 2 张是表格（区块 3）；第 3 张是图表（区块 4）。"
                       "按编号顺序输出每一块。")
    assert [(prompt, request) for _, prompt, _, request in seen[1:]] == [
        (prompts.VISION_PARSE_BLOCK_PROMPT, "转写这张图片。"), (prompts.VISION_PARSE_TABLE_PROMPT, "转写这张图片。"),
        (prompts.VISION_PARSE_FIGURE_PROMPT, "转写这张图片。")]
    assert all(vision == "vision" for _, _, vision, _ in seen)


def test_a_table_answered_without_cell_separators_is_asked_for_once_more(monkeypatch):
    answers = iter(["Global 105.6 108.6\nNorth America 29.3 30.1",
                    "Global | 105.6 | 108.6\nNorth America | 29.3 | 30.1", "Year | Revenue\n2025 | 100"])
    requests = []

    def ocr(b64, prompt, vision, request=""):
        requests.append(request)
        return next(answers)

    monkeypatch.setattr("core.llm.get_vision_llm", lambda: "vision")
    monkeypatch.setattr("tools.pdf.ocr.ocr_page_png", ocr)
    table = parse._readers()["table"]
    assert table("aGVsbG8=") == "Global | 105.6 | 108.6\nNorth America | 29.3 | 30.1"
    assert table("aGVsbG8=") == "Year | Revenue\n2025 | 100"
    assert requests == ["转写这张图片。", prompts.VISION_PARSE_TABLE_AGAIN, "转写这张图片。"]


def _unread(page):
    return {"page": page, "blocks": [{"kind": "text", "box": [40, 90, 560, 200], "score": 0.8,
                                      "text": "[未识别：正文]", "source": "vision", "missing": True}]}


def test_a_page_with_an_unread_block_is_parsed_again_and_replaces_the_old_one(monkeypatch, tmp_path):
    path, spy, commits = _arrange(monkeypatch, tmp_path, kept=[_page(1), _unread(2)], body=_body())
    assert parse.parse_report(7) is True
    assert spy.call_args.kwargs["done"] == {1}
    assert commits[-1][4:] == ([1, 2], 0)
    assert parse.report_text.save_ocr_text.call_args.args == (7, _body())


def test_a_document_the_vision_model_failed_through_is_not_passed_off_as_parsed(monkeypatch, tmp_path):
    def block(number, missing):
        return {"kind": "text", "box": [40, 90, 560, 200], "score": 0.8,
                "text": "[未识别：正文]" if missing else f"Text {number}", "source": "vision", "missing": missing}

    _path, _spy, commits = _arrange(monkeypatch, tmp_path, pages=[
        {"page": 1, "blocks": [block(1, False), block(1, False)]},
        {"page": 2, "blocks": [block(2, True), block(2, True), block(2, True)]}])
    assert parse.parse_report(7) is False
    assert not parse.report_text.save_ocr_text.called
    # The pages stay committed with their count of unread blocks, and those pages are due again.
    assert commits[-1][3:] == (2, [1, 2], 3)
