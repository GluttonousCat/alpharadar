"""workflows/reports/clean_results: what was read off the pages loses the channel's marks;
nothing is written unless --apply is given. The channel is one of the tests' own, its names
given to the module: the real ones are written nowhere in the repository."""
import copy
import json
from types import SimpleNamespace

import pytest

from tests.tools.zsxq.wording import AD, LABEL, NAMES, WECHAT
from tools.pdf.parse import Parsed
from tools.zsxq import overlays
from workflows.reports import clean_results

ACCOUNT = "乙哥读研报"
NOT_MADE_OF = "A page whose body was not made of it"


def _block(text):
    return {"kind": "text", "box": [40, 40, 300, 70], "score": 0.9, "text": text, "source": "vision", "missing": False}


@pytest.fixture(autouse=True)
def channel(monkeypatch):
    monkeypatch.setattr(overlays, "WORDING", overlays.Wording(**NAMES))


@pytest.fixture
def store(monkeypatch):
    """What the stores hold for report 7 (pages with a mark), 8 (nothing of the kind), 9
    (a body from before the layout parse) and 10 (pages with a mark, a body that was not
    made of them); every write goes to ``writes`` with what it was given, and every
    look-up notes the names it was asked for in ``names``."""
    parses = {7: [{"page": 1, "blocks": [_block("Goldman Sachs Research"), _block(LABEL), _block("Equity Research")]}],
              8: [{"page": 1, "blocks": [_block("Nothing of the kind")]}],
              10: [{"page": 1, "blocks": [_block(LABEL), _block(NOT_MADE_OF)]}]}
    bodies = {number: Parsed(pages, 1).text for number, pages in parses.items()}
    bodies[9] = "[[PDF_PAGE:1]]\n" + AD + "\nA body from before the layout parse"
    bodies[10] = "A body from before the layout parse"
    translations = {7: "高盛研究\n" + LABEL + "\n股票研究", 9: "税前利润 " + WECHAT + " 损益"}
    raw = "Income Before " + LABEL + " Taxes"
    analysis = {"material_source": {"quote": "UBS\n" + LABEL + "\nGlobal Research"}, "org_name": "UBS",
                "key_points": ["原文除重复出现的“" + LABEL + "”外无实质内容。", "文本中只有“" + LABEL + "”这一重复水印"]}
    out = SimpleNamespace(writes=[], names=[])

    def asked(rows):
        def lookup(names):
            out.names.append(names)
            return copy.deepcopy(rows)
        return lookup

    monkeypatch.setattr(clean_results, "get_config", lambda: None)
    monkeypatch.setattr(clean_results.report_parse, "parsed_reports",
                        asked([{"report_id": 7}, {"report_id": 8}, {"report_id": 10}]))
    monkeypatch.setattr(clean_results.report_parse, "load_parse",
                        lambda number: {"parse_json": copy.deepcopy(parses[number]), "page_count": 1})
    monkeypatch.setattr(clean_results.report_parse, "replace_pages", lambda n, p: out.writes.append(("pages", n, p)))
    monkeypatch.setattr(clean_results.report_text, "report_body",
                        lambda number: {"title": "t", "content_text": bodies[number]})
    monkeypatch.setattr(clean_results.report_text, "bodies_matching", asked(
        [{"report_id": 7, "content_text": bodies[7]}, {"report_id": 9, "content_text": bodies[9]}]))
    monkeypatch.setattr(clean_results.report_text, "save_body", lambda n, t: out.writes.append(("body", n, t)))
    monkeypatch.setattr(clean_results.report_text, "translations_matching", asked(
        [{"report_id": 7, "content_text_cn": translations[7]}, {"report_id": 9, "content_text_cn": translations[9]}]))
    monkeypatch.setattr(clean_results.report_text, "save_translation_again",
                        lambda n, t: out.writes.append(("translation", n, t)))
    monkeypatch.setattr(clean_results.report_analysis, "analyses_matching", asked([
        {"report_id": 7, "analysis_json": json.dumps(analysis, ensure_ascii=False), "org_name": "UBS", "author": None},
        {"report_id": 8, "analysis_json": None, "org_name": ACCOUNT, "author": "乙哥"},
        {"report_id": 9, "analysis_json": "not json", "org_name": "UBS", "author": None}]))
    monkeypatch.setattr(clean_results.report_analysis, "save_analysis",
                        lambda n, a, o, w: out.writes.append(("analysis", n, a, o, w)))
    monkeypatch.setattr(clean_results.report_doc, "docs_matching", asked([
        {"report_id": 7, "doc": {"report": {"title": ACCOUNT + "-晚报", "broker": LABEL},
                                 "financials": [{"items": [{"metric": "income_before_tax", "metric_raw": raw}]}]}},
        {"report_id": 8, "doc": {"report": {"title": "Clean", "broker": "UBS"}}}]))
    monkeypatch.setattr(clean_results.report_doc, "save_document", lambda n, d: out.writes.append(("document", n, d)))
    monkeypatch.setattr(clean_results.report_doc, "metrics_matching", asked([{"report_id": 7, "metric_raw": raw}]))
    monkeypatch.setattr(clean_results.report_doc, "rename_metric",
                        lambda n, o, w: out.writes.append(("metric", n, o, w)) or 3)
    return out


def test_pages_with_a_mark_are_cleaned_whether_or_not_the_body_was_made_of_them(store):
    written = set()
    assert clean_results.pages(False, written) == {"reports": 2, "blocks": 2, "bodies": 1}
    assert written == {7} and store.writes == []                       # only read
    clean_results.pages(True, written)
    assert [(w[0], w[1]) for w in store.writes] == [("body", 7), ("pages", 7), ("pages", 10)]
    assert store.writes[0][2] == "[[PDF_PAGE:1]]\nGoldman Sachs Research\nEquity Research"
    assert store.writes[1][2] == [{"page": 1, "blocks": [_block("Goldman Sachs Research"), _block("Equity Research")]}]
    assert store.writes[2][2] == [{"page": 1, "blocks": [_block(NOT_MADE_OF)]}]   # 10: its body stays as it is


def test_a_body_that_does_not_come_from_clean_pages_is_cleaned_line_by_line(store):
    assert clean_results.bodies(False, set()) == {"bodies": 2} and store.writes == []
    assert clean_results.bodies(True, {7}) == {"bodies": 1}             # 7 was written again from its pages
    assert store.writes == [("body", 9, "[[PDF_PAGE:1]]\nA body from before the layout parse")]


def test_translations_lose_the_marks_as_the_bodies_do(store):
    """The Chinese translation of a body carries what the body carried: a line that is only
    the mark goes, a mark inside a line leaves the rest of the line."""
    assert clean_results.translations(False) == {"translations": 2} and store.writes == []
    clean_results.translations(True)
    assert store.writes == [("translation", 7, "高盛研究\n股票研究"), ("translation", 9, "税前利润 损益")]


def test_analyses_lose_the_marks_and_the_channel_its_place_as_institution_or_author(store):
    assert clean_results.analyses(False) == {"analyses": 2} and store.writes == []
    clean_results.analyses(True)
    assert [(w[0], w[1]) for w in store.writes] == [("analysis", 7), ("analysis", 8)]
    assert json.loads(store.writes[0][2]) == {"material_source": {"quote": "UBS\nGlobal Research"}, "org_name": "UBS",
                                              "key_points": ["原文除重复出现的“”外无实质内容。"]}   # a point about the mark alone goes
    assert store.writes[0][3:] == ("UBS", None)                        # a broker is left as it was
    assert store.writes[1][2:] == (None, "", "")                       # the account is made neither institution nor author


def test_documents_lose_the_marks_and_their_facts_the_name_a_number_was_read_under(store):
    assert clean_results.documents(False) == {"documents": 1} and store.writes == []
    clean_results.documents(True)
    (write,) = store.writes
    number, doc = write[1:]
    assert write[0] == "document" and number == 7
    assert doc["report"] == {"title": ACCOUNT + "-晚报", "broker": ""}    # the title is the report's own name; it stays
    assert doc["financials"][0]["items"][0]["metric_raw"] == "Income Before Taxes"
    assert clean_results.facts(True) == {"metrics": 1, "facts": 3}
    assert store.writes[-1] == ("metric", 7, "Income Before " + LABEL + " Taxes", "Income Before Taxes")


def test_every_store_is_asked_for_the_channel_s_names_and_a_run_without_apply_writes_nothing(store, capsys):
    assert clean_results.main([]) == 0
    out = capsys.readouterr().out
    assert "只读预演" in out and "版面块: {'reports': 2, 'blocks': 2, 'bodies': 1}" in out
    assert "正文: {'bodies': 1}" in out and "中文译文: {'translations': 2}" in out
    assert "分析结果: {'analyses': 2}" in out and "数字事实: {'metrics': 1, 'facts': 0}" in out
    assert store.writes == [] and len(store.names) == 6 and set(store.names) == {overlays.WORDING.sought}


def test_without_the_names_nothing_is_a_mark_and_nothing_is_written(store, monkeypatch, capsys):
    """Where the environment gives no names -- or gives them wrongly -- no text of a report
    is taken for a mark: a line is dropped only when it can be told to be one."""
    monkeypatch.setattr(overlays, "WORDING", overlays.Wording())
    assert clean_results.main([]) == 0
    assert "版面块: {'reports': 0, 'blocks': 0, 'bodies': 0}" in capsys.readouterr().out and store.writes == []
    assert all(names == "(?!)" for names in store.names)                # a pattern nothing matches
