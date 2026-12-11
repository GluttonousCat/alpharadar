import json
from unittest.mock import Mock

import pytest
from openai import APIConnectionError

from skills.report import prompts, structure
from skills.report.skill import ReportSkill
from tools.pdf.parse import PARSE_VERSION

TABLE = {
    "id": "p001b004", "kind": "table", "box": (40, 300, 360, 340), "score": 0.9, "source": "text_layer", "missing": False,
    "text": "Fiscal Year Ending | 12/25 | 12/26e | 12/27e\nEPS (US$)** | (0.25) | 0.08 | 0.18\nPrior EPS (US$)** | - | - | -\n"
            "Revenue, net (US$ mn) | 960 | 954 | 1,462",
    "cells": [["Fiscal Year Ending", "12/25", "12/26e", "12/27e"], ["EPS (US$)**", "(0.25)", "0.08", "0.18"],
              ["Prior EPS (US$)**", "-", "-", "-"], ["Revenue, net (US$ mn)", "960", "954", "1,462"]],
    "header_rows": 1,
}
COVER = "Stock Rating: Overweight. Price target HK$88.00. We expect revenue to grow 30% in 2026E on CDMO demand."
RISK = "Risks: slower order conversion; AIDD spending below expectation."
PAGES = [{"page": 1, "width": 595.0, "height": 842.0, "blocks": [
    {"id": "p001b001", "kind": "title", "box": (40, 60, 300, 90), "score": 0.9, "text": "Genscript: 增持ProBio股权",
     "source": "text_layer", "missing": False},
    {"id": "p001b002", "kind": "text", "box": (40, 100, 560, 200), "score": 0.9, "text": COVER,
     "source": "text_layer", "missing": False},
    {"id": "p001b003", "kind": "text", "box": (40, 500, 560, 540), "score": 0.9, "text": RISK,
     "source": "text_layer", "missing": False},
    TABLE,
]}]
PLAN = {
    "report_type": "company", "language": "en",
    "subjects": [{"name": "Genscript", "ticker": "1548.HK", "market": "H股", "role": "primary"},
                 {"name": "ProBio", "ticker": None, "market": "行业", "role": "segment"}],
    "rating": {"current": "Overweight", "previous": None, "block": "p001b002", "quote": "Stock Rating: Overweight."},
    "target_price": {"current": "88.00", "previous": None, "currency": "HKD", "block": "p001b002", "quote": "Price target HK$88.00."},
    "thesis_blocks": ["p001b002", "p999b001"],          # a block that does not exist is ignored
    "catalyst_blocks": ["p001b002"], "risk_blocks": ["p001b003"],
    "tables": [{"block": "p001b004", "type": "forecast", "role": "primary"},
               {"block": "p001b001", "type": "forecast", "role": "primary"}],   # not a table: ignored
}
FINANCIALS = {
    "currency": "USD", "unit": "US$ mn",
    "items": [
        {"metric_raw": "EPS (US$)**", "metric": "eps", "basis": "GAAP",
         "series": [{"period": "12/25", "value": "(0.25)"}, {"period": "12/26e", "value": "0.08"},
                    {"period": "12/27e", "value": "0.19"}]},                      # 0.19 is not in the table
        {"metric_raw": "EPS", "metric": "eps", "basis": None,                    # a label that is not a whole cell
         "series": [{"period": "12/26e", "value": "0.08"}]},
        {"metric_raw": "Revenue, net (US$ mn)", "metric": "revenue", "basis": None,
         "series": [{"period": "12/25", "value": "960"}, {"period": "12/26e", "value": "954"}]},
    ],
}
THESIS = {
    "summary": "增持ProBio股权，CDMO订单驱动增长。",
    "key_points": [
        {"text": "公司预计2026E营收增长30%", "anchors": [{"block": "p001b002", "quote": "We expect revenue to grow 30% in 2026E"}]},
        {"text": "目标价上涨45%", "anchors": [{"block": "p001b002", "quote": "on CDMO demand"}]},   # 45 is in no quote
        {"text": "没有出处的一句话", "anchors": [{"block": "p001b002", "quote": "this sentence is not in the block"}]},
    ],
}
EVENTS = {
    "catalysts": [{"what": "订单转化加快", "when": None,
                   "anchors": [{"block": "p001b002", "quote": "on CDMO demand"}]}],
    "risks": [{"risk": "订单转化慢于预期", "trigger": None,
               "anchors": [{"block": "p001b003", "quote": "slower order conversion"}]}],
}


class Model:
    """Answers by the prompt it is asked."""

    model = "test-model"

    def __init__(self, answers):
        self.answers, self.prompts = answers, []

    def invoke(self, prompt):
        self.prompts.append(prompt)
        for opening, answer in self.answers.items():
            if prompt.startswith(opening):
                answer = answer.pop(0) if isinstance(answer, list) else answer  # a list: one answer per ask
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise AssertionError("unexpected prompt")


def _arrange(monkeypatch, tmp_path, answers, *, doc=None, detector=True, stored=True, pages=PAGES):
    from datetime import datetime

    path = tmp_path / "note.pdf"
    path.write_bytes(b"%PDF-1.4")
    row = {"report_id": 7, "file_path": str(path), "title": "金斯瑞生物科技", "org_name": "摩根士丹利",
           "publish_date": "2026-11-24"}
    model = Model(answers)
    saved, facts = [], []
    monkeypatch.setattr(structure.report_analysis, "load_report", lambda _: row)
    monkeypatch.setattr(structure.report_parse, "load_parse", Mock(return_value={
        "parser": "doclayout-yolo-universal", "version": PARSE_VERSION, "file_size": path.stat().st_size, "created_at": datetime(2026, 11, 30, 9),
        "parse_json": pages} if stored else None))
    monkeypatch.setattr(structure.report_doc, "load_doc", Mock(return_value=doc))
    monkeypatch.setattr(structure.report_doc, "save_doc", lambda *args: saved.append(args) or facts.extend(args[6]) or 1)
    monkeypatch.setattr("skills.report.parse.parse_report", lambda _: detector)
    monkeypatch.setattr("core.llm.get_extract_llm", lambda **kwargs: model)
    return model, saved, facts


def test_cell_text_becomes_a_number():
    assert structure._value("(0.25)") == -0.25
    assert structure._value("1,462") == 1462.0 and structure._value("US$88.00") == 88.0
    assert structure._value("-") is None and structure._value("n.a.") is None and structure._value(None) is None


def test_a_number_counts_only_where_its_metric_meets_its_period():
    sideways = {"cells": [["Year to", "Net Profit", "Diluted EPS"], ["2024A", "183", "0.868"], ["2025E", "-252", "-0.930"]]}
    assert structure._placed(sideways, "Net Profit", "2024A", "183")             # laid out sideways
    assert not structure._placed(sideways, "Net Profit", "2024A", "0.868")       # that is the EPS column
    assert not structure._placed(sideways, "Net Profit", "2026E", "183")         # no such period
    flat = {"cells": [["Fiscal Year Ending", "12/25", "12/26e"], ["EPS (US$)**", "(0.25)", "0.08"]]}
    assert structure._placed(flat, "EPS (US$)**", "12/25", "(0.25)")
    assert not structure._placed(flat, "EPS", "12/25", "(0.25)") and not structure._placed(flat, "EPS (US$)**", "12/26e", "0.25")
    # A label too long for its column wraps onto the row under it, which prints no number.
    wrapped = {"cells": [["Fiscal Year Ending", "12/25", "12/26e"], ["ModelWare net inc (US", "(533)", "172"], ["$ mn)", "", ""]]}
    assert structure._placed(wrapped, "ModelWare net inc (US", "12/26e", "172")
    assert structure._placed(wrapped, "ModelWare net inc (US$ mn)", "12/26e", "172")
    assert structure._in_row(wrapped["cells"], "ModelWare net inc (US$ mn)", "(533)")
    assert not structure._placed(wrapped, "ModelWare net inc (US$ mn)", "12/26e", "(533)")
    # A label printed once in the middle of the columns it spans, over a row that names each column.
    spanning = {"cells": [["YE 31 Dec", "", "", "FY2026", "", "", "", "FY2027", "", "", ""],
                         ["Figures in Rmb mn", "Old", "New", "change", "", "", "Old", "New", "change", "", ""],
                         ["Net revenues", "10,628", "10,578", "0%", "10,818", "-2%", "14,583", "14,648", "0%", "15,043", "-3%"]]}
    assert structure._under(structure._head(spanning), "FY2026") == {0, 1, 2, 3, 4, 5}
    assert structure._under(structure._head(spanning), "FY2027") == {6, 7, 8, 9, 10}
    assert structure._revision_rows(spanning["cells"], structure._head(spanning), "Net revenues", "FY2026", "10,628", "old")
    assert structure._revision_rows(spanning["cells"], structure._head(spanning), "Net revenues", "FY2027", "14,648", "new")
    assert not structure._revision_rows(spanning["cells"], structure._head(spanning), "Net revenues", "FY2026", "10,628", "new")
    assert not structure._revision_rows(spanning["cells"], structure._head(spanning), "Net revenues", "FY2026", "0%", "old")   # a change column
    flat_old_new = {"cells": [["", "FY2026E", "", "FY2027E", ""], ["EPS", "Old", "New", "Old", "New"],
                              ["Adj. EPS", "0.26", "0.39", "0.71", "1.09"]]}
    assert structure._revision_rows(flat_old_new["cells"], structure._head(flat_old_new), "Adj. EPS", "FY2026E", "0.26", "old")
    assert structure._revision_rows(flat_old_new["cells"], structure._head(flat_old_new), "Adj. EPS", "FY2027E", "1.09", "new")
    assert not structure._revision_rows(flat_old_new["cells"], structure._head(flat_old_new), "Adj. EPS", "FY2027E", "1.09", "old")
    quarterly = {"cells": [["Period", "Q127", "2027 / Q2", "1H27E"], ["EPS", "10", "20", "30"]]}
    assert structure._placed(quarterly, "EPS", "2027 / Q2", "20")
    assert not structure._placed(quarterly, "EPS", "Q127", "20")


def test_a_comparison_table_keeps_only_pairs_the_table_prints(monkeypatch, tmp_path):
    compared = {"cells": [["", "FY2026E", "", "FY2027E", ""], ["", "Old", "New", "Old", "New"],
                          ["Adj. EPS", "0.26", "0.39", "0.71", "1.09"], ["Adj. net income", "141", "207", "378", "578"]]}
    page = {"page": 3, "width": 595.0, "height": 842.0, "blocks": [
        {**TABLE, "id": "p003b004", "cells": compared["cells"], "text": "old | new", "header_rows": 2}]}
    pages = PAGES + [page]
    answer = {"currency": "CNY", "unit": "Rmb mn", "compares": "previous", "items": [
        {"metric_raw": "Adj. EPS", "metric": "eps", "basis": "调整后", "series": [
            {"period": "FY2026E", "before": "0.26", "after": "0.39", "change": "+52%"},
            {"period": "FY2027E", "before": "0.71", "after": "1.09", "change": None}]},
        {"metric_raw": "Adj. net income", "metric": "net_profit", "basis": None, "series": [
            {"period": "FY2026E", "before": "141", "after": "578", "change": None},      # 578 is the FY2027E number
            {"period": "FY2026E", "before": "141", "after": "207", "change": None}]},
    ]}
    plan = {**PLAN, "tables": [{"block": "p003b004", "type": "revisions", "role": "primary"}]}
    _model, saved, facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(plan), prompts.REPORT_REVISION_TABLE_PROMPT: json.dumps(answer),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS)},
        pages=pages)
    assert structure.structure_report.__wrapped__(7) is True
    doc, stats = saved[0][4], saved[0][5]
    revision = doc["revisions"][0]
    assert (revision["compares"], [item["metric_raw"] for item in revision["items"]]) == ("previous", ["Adj. EPS", "Adj. net income"])
    eps = revision["items"][0]["series"]
    assert [(p["period_key"], p["before"]["value"], p["after"]["value"], p["change"]) for p in eps] == [
        ("FY2026E", 0.26, 0.39, None), ("FY2027E", 0.71, 1.09, None)]            # +52% is printed nowhere in the table
    assert [(p["before"]["kind"], p["after"]["kind"]) for p in eps] == [("previous", "estimate")] * 2
    assert "financials" in doc and doc["financials"] == [] and (stats["numbers_kept"], stats["numbers_dropped"]) == (3, 1)
    assert sorted((f["kind"], f["value"]) for f in facts if f["fact_type"] == "revision") == sorted(
        [("previous", 0.26), ("estimate", 0.39), ("previous", 0.71), ("estimate", 1.09), ("previous", 141.0), ("estimate", 207.0)])


def test_only_what_the_blocks_hold_is_stored(monkeypatch, tmp_path):
    model, saved, facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(PLAN), prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(FINANCIALS),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS)})
    assert structure.structure_report.__wrapped__(7) is True
    report_id, version, extractor, name, doc, stats, _ = saved[0]       # the document and its facts in one write
    assert (report_id, version, extractor, name) == (7, "v1.1", "structure-v1.1.2", "test-model")
    assert doc["report"]["rating"] == {"current": "Overweight", "previous": None,
                                       "anchors": [{"block": "p001b002", "page": 1, "quote": "Stock Rating: Overweight."}]}
    assert doc["report"]["target_price"]["current"] == 88.0 and doc["report"]["target_price"]["currency"] == "HKD"
    assert [item["role"] for item in doc["report"]["subjects"]] == ["primary", "segment"]
    # Three of the four EPS numbers sit where the table has them; the invented one and the label that is no cell go.
    eps, revenue = doc["financials"][0]["items"][0], doc["financials"][0]["items"][1]
    assert [(p["period_key"], p["value"], p["kind"]) for p in eps["series"]] == [
        ("FY2025", -0.25, "actual"), ("FY2026E", 0.08, "estimate")]       # 12/25 is unmarked and before the 2026 report
    assert [(p["period"], p["value"], p["unit"]) for p in revenue["series"]] == [("12/25", 960.0, None), ("12/26e", 954.0, None)]
    assert len(doc["financials"]) == 1 and (stats["numbers_kept"], stats["numbers_dropped"]) == (4, 2)
    assert [point["text"] for point in doc["thesis"]["key_points"]] == ["公司预计2026E营收增长30%"]
    assert [c["what"] for c in doc["catalysts"]] == ["订单转化加快"] and [r["risk"] for r in doc["risks"]] == ["订单转化慢于预期"]
    assert stats["findings_dropped"] == 2 and stats["calls"] == 4
    assert [f["metric"] for f in facts if f["fact_type"] == "financial"] == ["eps", "eps", "revenue", "revenue"]
    target = next(f for f in facts if f["fact_type"] == "target_price")
    assert (target["subject"], target["value"], target["kind"], target["anchor"]) == ("1548.HK", 88.0, "current", "p001b002")
    first = next(f for f in facts if f["fact_type"] == "financial")
    assert first["dims"]["metric_raw"] == "EPS (US$)**" and first["dims"]["unit"] == "US$ mn" and first["kind"] == "actual"


def test_a_row_keeps_the_mark_the_notes_give_it_and_a_dash_is_not_a_number(monkeypatch, tmp_path):
    financials = {"currency": "USD", "unit": None, "items": [
        {"metric_raw": "Prior EPS (US$)**", "metric": "eps", "kind": "previous", "basis": None,      # a row of dashes
         "series": [{"period": "12/25", "value": "-"}, {"period": "12/26e", "value": "-"}]},
        {"metric_raw": "EPS (US$)**", "metric": "eps", "kind": "consensus", "basis": "Refinitiv 一致预期",
         "series": [{"period": "12/26e", "value": "0.08"}]},
    ]}
    _model, saved, facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(PLAN), prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(financials),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS)})
    structure.structure_report.__wrapped__(7)
    doc, stats = saved[0][4], saved[0][5]
    assert [(item["metric_raw"], item["basis"], item["series"][0]["kind"]) for item in doc["financials"][0]["items"]] == [
        ("EPS (US$)**", "Refinitiv 一致预期", "consensus")]
    assert (stats["numbers_kept"], stats.get("numbers_dropped", 0)) == (1, 0)    # the dashes were passed over, not rejected
    assert (facts[1]["kind"], facts[1]["fact_type"]) == ("consensus", "financial")


def test_a_title_picked_for_its_subject_is_read_with_the_blocks_under_it():
    blocks, order = structure._index(PAGES + [{"page": 2, "width": 595.0, "height": 842.0, "blocks": [
        {"id": "p002b001", "kind": "title", "box": (40, 60, 300, 90), "score": 0.9, "text": "Risks to Downside",
         "source": "text_layer", "missing": False},
        {"id": "p002b002", "kind": "text", "box": (40, 100, 560, 140), "score": 0.9, "text": "Slower order conversion.",
         "source": "text_layer", "missing": False},
        {"id": "p002b003", "kind": "title", "box": (40, 160, 300, 190), "score": 0.9, "text": "Valuation",
         "source": "text_layer", "missing": False},
        {"id": "p002b004", "kind": "text", "box": (40, 200, 560, 240), "score": 0.9, "text": "We value the stock on 20x.",
         "source": "text_layer", "missing": False},
    ]}])
    assert structure._expand(["p002b001", "p001b003"], blocks, order) == ["p002b001", "p002b002", "p001b003"]


RETRY_PROMPT_START = prompts.REPORT_RATING_PRICE_RETRY_PROMPT.split("{fields}", 1)[0]


def test_rejected_rating_and_price_are_recovered_in_one_request(monkeypatch, tmp_path):
    cover_caption = {**PAGES[0]["blocks"][0], "id": "p001b005", "kind": "table_caption", "text": "BUY"}
    cells = [["Stock price", "HK$68.00"], ["Price target", "HK$88.00"], ["Remains"]]
    summary = {**TABLE, "id": "p001b006", "text": "\n".join(" | ".join(row) for row in cells), "cells": cells}
    long_cover = {**PAGES[0]["blocks"][1], "id": "p001b007", "text": "Long cover discussion. " * 50}
    cited = {**PAGES[0]["blocks"][2], "id": "p002b001"}
    unrelated = {**TABLE, "id": "p002b002"}
    pages = [{**PAGES[0], "blocks": [*PAGES[0]["blocks"], cover_caption, summary, long_cover]},
             {**PAGES[0], "page": 2, "blocks": [cited, unrelated]}]
    plan = {**PLAN, "rating": {**PLAN["rating"], "block": cited["id"]},
            "target_price": {**PLAN["target_price"], "block": "p999b001"}}
    answer = {
        "rating": {"current": "BUY", "block": cover_caption["id"], "quote": "BUY"},
        "target_price": {**PLAN["target_price"], "block": summary["id"], "quote": "Price target | HK$88.00 / Remains"},
    }
    model, saved, facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(plan), RETRY_PROMPT_START: [json.dumps(answer)],
        prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(FINANCIALS),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS),
    }, pages=pages)
    assert structure.structure_report.__wrapped__(7)
    doc, stats = saved[0][4], saved[0][5]
    assert doc["report"]["rating"]["anchors"] == [{"block": "p001b005", "page": 1, "quote": "BUY"}]
    assert doc["report"]["target_price"]["anchors"] == [
        {"block": "p001b006", "page": 1, "quote": "Price target | HK$88.00\nRemains"}]
    assert [(f["value"], f["anchor"]) for f in facts if f["fact_type"] == "target_price"] == [(88.0, "p001b006")]
    [retry] = [prompt for prompt in model.prompts if prompt.startswith(RETRY_PROMPT_START)]
    assert "需要补读的字段：rating、target_price" in retry
    assert all(f"[{block['id']}]" in retry for block in (cover_caption, summary, cited))
    assert all(f"[{block_id}]" not in retry for block_id in (long_cover["id"], unrelated["id"], "p999b001"))
    assert summary["text"] in retry
    assert (stats["rating_dropped"], stats["price_dropped"]) == (1, 1)
    assert (stats["calls"], stats["table_calls"]) == (5, 1)
    assert (stats["rating_price_retry_calls"], stats["rating_price_retry_recovered"]) == (1, 2)


@pytest.mark.parametrize("answer", [
    json.dumps({"rating": {**PLAN["rating"], "block": "p002b001"},
                "target_price": {**PLAN["target_price"], "quote": "Price target HK$99.00."}}),
    "invalid JSON",
    APIConnectionError(request=Mock()),
], ids=["unshown-block-and-wrong-quote", "invalid-json", "connection-error"])
def test_a_failed_retry_keeps_unverified_rating_and_price_out(monkeypatch, tmp_path, answer):
    plan = {**PLAN, "rating": {**PLAN["rating"], "quote": "Rating: Buy"},
            "target_price": {**PLAN["target_price"], "block": "p001b003"}}
    outside = {**PAGES[0]["blocks"][1], "id": "p002b001"}
    model, saved, facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(plan), RETRY_PROMPT_START: [answer],
        prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(FINANCIALS),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS),
    }, pages=[*PAGES, {**PAGES[0], "page": 2, "blocks": [outside]}])
    assert structure.structure_report.__wrapped__(7)
    doc, stats = saved[0][4], saved[0][5]
    assert doc["report"]["rating"] is None and doc["report"]["target_price"] is None
    assert all(f["fact_type"] != "target_price" for f in facts)
    assert sum(prompt.startswith(RETRY_PROMPT_START) for prompt in model.prompts) == 1
    assert (stats["rating_dropped"], stats["price_dropped"]) == (1, 1)
    assert (stats["rating_price_retry_calls"], stats["rating_price_retry_recovered"]) == (1, 0)


def test_unread_rating_and_price_do_not_trigger_a_retry(monkeypatch, tmp_path):
    plan = {**PLAN, "rating": None, "target_price": None}
    model, saved, _facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(plan), prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(FINANCIALS),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS),
    })
    assert structure.structure_report.__wrapped__(7)
    doc, stats = saved[0][4], saved[0][5]
    assert doc["report"]["rating"] is None and doc["report"]["target_price"] is None
    assert len(model.prompts) == stats["calls"] == 4
    assert (stats["rating_unread"], stats["price_unread"]) == (1, 1)
    assert (stats["rating_price_retry_calls"], stats["rating_price_retry_recovered"]) == (0, 0)


@pytest.mark.parametrize("price_read", [True, False], ids=["verified-price", "unread-price"])
def test_retry_only_changes_the_rejected_field(monkeypatch, tmp_path, price_read):
    plan = {**PLAN, "rating": {**PLAN["rating"], "quote": "Rating: Buy"},
            "target_price": PLAN["target_price"] if price_read else None}
    other_price = {**PAGES[0]["blocks"][2], "kind": "table",
                   "text": "Price target | HK$89.00", "cells": [["Price target", "HK$89.00"]]}
    pages = [{**PAGES[0], "blocks": [*PAGES[0]["blocks"][:2], other_price, TABLE]}]
    answer = {"rating": PLAN["rating"], "target_price": {
        **PLAN["target_price"], "current": "89.00", "block": other_price["id"], "quote": other_price["text"],
    }}
    model, saved, _facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(plan), RETRY_PROMPT_START: [json.dumps(answer)],
        prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(FINANCIALS),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS),
    }, pages=pages)
    assert structure.structure_report.__wrapped__(7)
    doc, stats = saved[0][4], saved[0][5]
    assert doc["report"]["rating"]["current"] == "Overweight"
    price = doc["report"]["target_price"]
    assert (price and price["current"]) == (88.0 if price_read else None)
    [retry] = [prompt for prompt in model.prompts if prompt.startswith(RETRY_PROMPT_START)]
    assert "需要补读的字段：rating。\n" in retry
    assert (stats["rating_price_retry_calls"], stats["rating_price_retry_recovered"]) == (1, 1)


def test_table_preview_slashes_must_match_real_row_breaks():
    # 20981, 20717: the model copied the row separators from the preview verbatim.
    blocks = {
        "p001b011": {"id": "p001b011", "page": 1, "kind": "table", "missing": False,
                     "text": "Rating | Buy\nRemains\nTarget price | USD 8.60\nRemains\n"
                             "Closing price | USD 2.89\n30 November 2026"},
        "p001b012": {"id": "p001b012", "page": 1, "kind": "table", "missing": False,
                     "text": "Price (02 Dec 26 16:10) | HK$26.66\nTarget price | HK$53.00↓\n"
                             "from HK$96.00\nExpected share price return | 98.8%\nExpected dividend yield | 6.7%\n"
                             "Expected total return | 105.5%\nMarket Cap | HK$84,018M\nUS$10,718M"},
    }
    stats = {}
    plan = structure._plan({
        "rating": {"block": "p001b011", "current": "Buy", "quote": "Rating | Buy / Remains"},
        "target_price": {"block": "p001b011", "current": "8.60", "quote": "Target price | USD 8.60 / Remains"},
    }, blocks, stats)
    assert plan["rating"]["anchors"][0]["quote"] == "Rating | Buy\nRemains"
    assert plan["target_price"]["anchors"][0]["quote"] == "Target price | USD 8.60\nRemains"
    price = {"block": "p001b012", "current": "53.00", "previous": "96.00", "currency": "HKD",
             "quote": "Target price | HK$53.00↓ / from HK$96.00"}
    kept = structure._target_price(price, blocks, stats)
    assert (kept["current"], kept["previous"], kept["anchors"][0]["quote"]) == (
        53, 96, "Target price | HK$53.00↓\nfrom HK$96.00")
    assert structure._rating({"block": "p001b011", "current": "Buy", "quote": "Rating / Buy / Remains"}, blocks, stats) is None
    assert structure._target_price({**price, "quote": "Target price | HK$53.00↓ / from HK$95.00"}, blocks, stats) is None


@pytest.mark.parametrize("block_id,kind,text", [
    ("p001b015", "title", "BUY"),             # 20979
    ("p001b015", "title", "Overweight"),      # 20754
    ("p001b006", "table_caption", "Buy"),     # 19774
])
def test_a_standalone_rating_can_quote_the_entire_block(block_id, kind, text):
    block = {"id": block_id, "page": 1, "kind": kind, "text": text}
    finding = {"block": block_id, "current": text, "quote": text}
    assert structure._rating(finding, {block_id: block}, {})["anchors"][0]["quote"] == text
    if len(text) < 6:
        assert structure._rating({**finding, "current": text[:2]}, {block_id: block}, {}) is None
        assert structure._rating(finding, {block_id: {**block, "text": text + " / High Risk"}}, {}) is None
        assert structure._anchored(finding, {block_id: block}, None) is None


def test_cover_keeps_short_table_and_image_captions_when_prose_fills_the_budget():
    # 19774 and 20717: the parsed captions themselves contain the cover rating.
    blocks = {f"p001b{i:03d}": {"id": f"p001b{i:03d}", "page": 1, "kind": "text", "missing": False,
                                "text": "Long cover paragraph. " * 60} for i in (1, 2, 3, 4, 5, 7, 8, 9)}
    for block_id, page, kind, text in [
        ("p001b006", 1, "table_caption", "Buy"), ("p001b010", 1, "table_caption", "Buy / High Risk"),
        ("p001b011", 1, "image_caption", "Rating | Buy"), ("p002b001", 2, "table_caption", "Later caption"),
    ]:
        blocks[block_id] = {"id": block_id, "page": page, "kind": kind, "missing": False, "text": text}
    prompt = structure._plan_input("Title", blocks, {})
    assert "[p001b006] Buy\n[p001b010] Buy / High Risk\n[p001b011] Rating | Buy" in prompt
    assert "Later caption" not in prompt


def test_table_preview_budget_counts_every_omitted_table_and_keeps_earlier_pages():
    blocks = {f"t{i:03d}": {"id": f"t{i:03d}", "page": i, "kind": "table", "missing": False,
                            "cells": [["a" * 24] * 20, ["b" * 24] * 20]} for i in range(126, 0, -1)}
    stats = {}
    previews = structure._plan_input("Title", blocks, stats).split("行与行之间用 / 分开):\n")[1]
    ids = [line.split("]")[0][1:] for line in previews.splitlines()]
    assert ids == [f"t{i:03d}" for i in range(1, len(ids) + 1)]
    assert 0 < len(ids) < len(blocks) and len(previews) <= 24_000
    assert stats["plan_tables_skipped"] == len(blocks) - len(ids)
    stats = {}
    small = {name: {**block, "cells": [["FY2027E"], ["3"]]} for name, block in blocks.items()}
    assert "[t126]" in structure._plan_input("Title", small, stats)
    assert stats["plan_tables_skipped"] == 0


def test_sources_in_period_headings_are_saved_with_the_numbers():
    labels = ["FY28E (JPMe)", "FY28E (cons.)", "2028/3 FY CoE", "2028/3 FY JPMo"]
    values = ["1.1", "1.2", "1.3", "1.4"]
    table = {**TABLE, "page": 1, "cells": [["Metric", *labels], ["EPS", *values]]}
    reading = {"items": [{"metric_raw": "EPS", "metric": "eps", "series": [
        {"period": period, "value": value} for period, value in zip(labels, values)]}]}
    doc = {"report": {"title": "Title", "subjects": [], "target_price": None}, "revisions": [],
           "financials": [structure._financial_table(reading, table, {}, "forecast", "2026")]}
    facts = structure._facts(7, doc)
    assert [(fact["period"], fact["kind"], fact["dims"]["period_source"]) for fact in facts] == [
        ("FY2028E", "estimate", "broker_estimate"), ("FY2028E", "consensus", "consensus"),
        ("FY2028", "estimate", "company_guidance"), ("FY2028", "previous", "broker_previous"),
    ]


def test_an_answer_that_is_not_json_is_asked_for_once_more(monkeypatch, tmp_path):
    model, saved, _facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: ["好的，这是我的分析：", json.dumps(PLAN)],
        prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(FINANCIALS),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS), prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS)})
    assert structure.structure_report.__wrapped__(7) is True
    assert saved[0][5]["calls"] == 5 and "只输出一个 JSON 对象" in model.prompts[1]
    model, _saved, _facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: "still not json", prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(FINANCIALS),
        prompts.REPORT_THESIS_PROMPT: json.dumps(THESIS),
        prompts.REPORT_CATALYSTS_PROMPT: json.dumps(EVENTS)})
    with pytest.raises(RuntimeError, match="JSON"):
        structure.structure_report.__wrapped__(7)


def test_without_a_parse_and_a_detector_nothing_is_read(monkeypatch, tmp_path):
    model, saved, facts = _arrange(monkeypatch, tmp_path, {}, detector=False, stored=False)
    assert structure.structure_report.__wrapped__(7) is False
    assert not model.prompts and not saved and not facts


@pytest.mark.parametrize("extractor", ["structure-v1.0", structure.EXTRACTOR, "other-version"])
def test_any_saved_document_is_preserved_when_queued_automatically(monkeypatch, tmp_path, extractor):
    model, saved, _facts = _arrange(monkeypatch, tmp_path, {}, doc={"extractor": extractor})
    assert structure.structure_report.__wrapped__(7, redo=False) is True
    assert not model.prompts and not saved and not structure.report_parse.load_parse.called


@pytest.mark.parametrize("extractor,hour", [
    ("structure-v1.0", 10), ("structure-v1.1.1", 10), (structure.EXTRACTOR, 8), (structure.EXTRACTOR, 10),
])
def test_explicit_redo_replaces_any_saved_document(monkeypatch, tmp_path, extractor, hour):
    from datetime import datetime

    model, saved, _facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: "{}", prompts.REPORT_THESIS_PROMPT: "{}",
    }, doc={"extractor": extractor, "created_at": datetime(2026, 11, 30, hour)})
    assert structure.structure_report.__wrapped__(7, redo=True) is True
    assert len(model.prompts) == 2
    [replacement] = saved
    assert replacement[1:3] == (structure.SCHEMA_VERSION, structure.EXTRACTOR)


def test_table_budget_counts_retries_and_prioritizes_forecasts(monkeypatch, tmp_path):
    kinds = ["valuation", "revisions", "history"] + ["forecast"] * 6
    blocks = [{**TABLE, "id": f"p002b{index:03d}", "cells": [[kind, "2026E"], ["EPS", str(index)]]}
              for index, kind in enumerate(kinds, 1)]
    tables = [{"block": block["id"], "type": kind} for block, kind in zip(blocks, kinds)]
    answers = {prompts.REPORT_PLAN_PROMPT: json.dumps({**PLAN, "tables": tables + [tables[-1]]}),
               prompts.REPORT_FINANCIAL_TABLE_PROMPT: ["invalid"] + ["{}"] * 5,
               prompts.REPORT_THESIS_PROMPT: "{}", prompts.REPORT_CATALYSTS_PROMPT: "{}"}
    config = Mock()
    config.get.return_value = 6
    monkeypatch.setattr(structure, "get_config", lambda: config)
    model, saved, _facts = _arrange(monkeypatch, tmp_path, answers, pages=PAGES + [{"page": 2, "blocks": blocks}])
    assert structure.structure_report.__wrapped__(7)
    config.get.assert_called_once_with("report_structure.max_table_calls", 12)
    table_prompts = model.prompts[1:7]
    assert len(table_prompts) == 6 and all(prompt.startswith(prompts.REPORT_FINANCIAL_TABLE_PROMPT) for prompt in table_prompts)
    assert all(f'["EPS", "{index}"]' in prompt for index, prompt in zip((4, 4, 5, 6, 7, 8), table_prompts))
    stats = saved[0][5]
    assert (stats["table_calls"], stats["tables_skipped"], stats["calls"]) == (6, 4, 9)


def test_valuation_multiples_and_target_price_derivation_need_evidence(monkeypatch, tmp_path):
    quote = "Our price target is based on 25x FY27E EPS."
    cells = [["Valuation", "FY2026E", "", "FY2027E"],
             ["P/E", "24x", "29x", "25×"], ["EV/EBITDA", "10x", "", "9x"]]
    valuation_block = {**TABLE, "id": "p002b002", "cells": cells, "text": "\n".join(" | ".join(row) for row in cells)}
    block = {"id": "p002b001", "kind": "text", "text": quote, "missing": False}
    pages = PAGES + [{"page": 2, "blocks": [block, valuation_block]}]
    plan = {**PLAN, "valuation_blocks": [block["id"]], "tables": [{"block": valuation_block["id"], "type": "valuation"}]}
    table_answer = {"items": [
        {"metric_raw": "P/E", "metric": "pe", "series": [
            {"period": "FY2027E", "value": "25×"}, {"period": "FY2026E", "value": "25×"},
            {"period": "FY2026E", "value": "29x"}, {"period": "FY2027E", "value": "9x"}]},
        {"metric_raw": "EV/EBITDA", "metric": "ev_ebitda", "series": [
            {"period": "FY2027E", "value": "9x"}, {"period": "FY2026E", "value": "99x"}]},
    ]}
    thesis = {"valuation_findings": [
        {"text": "目标价基于25倍FY27E EPS", "anchors": [{"block": block["id"], "quote": quote}]},
        {"text": "目标价基于30倍FY27E EPS", "anchors": [{"block": block["id"], "quote": quote}]},
        {"text": "目标价基于25倍FY27E EPS", "anchors": [{"block": block["id"], "quote": "based on 25x FY27E EBITDA"}]},
    ]}
    model, saved, facts = _arrange(monkeypatch, tmp_path, {
        prompts.REPORT_PLAN_PROMPT: json.dumps(plan), prompts.REPORT_VALUATION_TABLE_PROMPT: json.dumps(table_answer),
        prompts.REPORT_THESIS_PROMPT: json.dumps(thesis), prompts.REPORT_CATALYSTS_PROMPT: "{}"}, pages=pages)
    assert structure.structure_report.__wrapped__(7)
    doc, stats = saved[0][4:6]
    assert len(doc["valuation"]["tables"]) == len(doc["valuation"]["findings"]) == 1
    assert doc["valuation"]["findings"][0]["anchors"] == [{"block": block["id"], "page": 2, "quote": quote}]
    assert [(f["metric"], f["period"], f["value"], f["unit"], f["anchor"]) for f in facts if f["fact_type"] == "valuation"] == [
        ("pe", "FY2027E", 25, "x", valuation_block["id"]), ("ev_ebitda", "FY2027E", 9, "x", valuation_block["id"])]
    assert (stats["table_calls"], stats["numbers_kept"], stats["numbers_dropped"], stats["findings_dropped"]) == (1, 2, 4, 2)
    assert quote in next(prompt for prompt in model.prompts if prompt.startswith(prompts.REPORT_THESIS_PROMPT))


def test_isolated_fiscal_quarters_are_mapped_to_values_without_moving_the_source_cells():
    annual = {**TABLE, "id": "annual", "cells": [
        ["Forecast", "", "1/26", "1/27E", "1/28E", "1/29E"],
        ["EPS ($) New", "", "3.50", "3.98", "4.43", "5.13"],
    ]}
    dated = {**TABLE, "id": "dated", "cells": [
        ["", "10/26", "1/27E", "4/27E", "7/27E"], ["EPS ($)", "", "1.04", "0.98", "1.00", "1.15"],
    ]}
    blocks, order = structure._index([{"page": 1, "blocks": [annual, dated]}])
    plan = [{"block": "dated", "type": "forecast", "role": "primary"}]
    data = {"items": [{"metric_raw": "EPS ($)", "metric": "eps", "series": [
        {"period": "10/26 [FY2027Q3]", "value": "1.04"},
        {"period": "1/27E [FY2027Q4E]", "value": "0.98"},
        {"period": "4/27E [FY2028Q1E]", "value": "1.00"},
        {"period": "7/27E [FY2028Q2E]", "value": "1.15"},
        {"period": "1/27E [FY2027Q4E]", "value": "1.04"},
        {"period": "1/27E", "value": "0.98"},
    ]}]}
    model = Model({prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(data)})
    stats = {"calls": 0, "table_calls": 0, "tables_skipped": 0}
    financial, _, _ = structure._read_tables(model, plan, blocks, order, "2026-12-02", 12, stats)
    series = financial[0]["items"][0]["series"]
    assert [(p["period"], p["period_key"], p["value"]) for p in series] == [
        ("10/26", "FY2027Q3", 1.04), ("1/27E", "FY2027Q4E", 0.98),
        ("4/27E", "FY2028Q1E", 1.00), ("7/27E", "FY2028Q2E", 1.15),
    ]
    assert series[0]["anchors"] == [{"block": "dated", "page": 1, "quote": "1.04"}]
    assert "10/26 [FY2027Q3]" in model.prompts[0]
    assert series[0]["kind"] == "actual"
    assert dated["cells"][0][1] == "10/26"
    assert stats["table_reads"] == [
        {"block": "dated", "page": 1, "type": "forecast", "status": "read", "kept": 4, "dropped": 2},
    ]


def test_actuals_comparison_keeps_only_the_explicit_actual_column():
    comparison = {**TABLE, "id": "comparisons", "cells": [
        ["", "", "", "3Q27A", "", ""],
        ["$ millions", "Actual", "Broker", "Street", "Actual vs Broker", "Actual vs Street"],
        ["Total Revenue", "$11,630", "$11,452", "$11,464", "1.6%", "1.5%"],
    ]}
    data = {"items": [{"metric_raw": "Total Revenue", "metric": "revenue", "series": [
        {"period": "3Q27A", "value": "$11,630"},
        {"period": "3Q27A", "value": "$11,452"},
        {"period": "3Q27A", "value": "$11,464"},
    ]}]}
    blocks, order = structure._index([{"page": 3, "blocks": [comparison]}])
    stats = {"calls": 0, "table_calls": 0, "tables_skipped": 0}
    model = Model({prompts.REPORT_FINANCIAL_TABLE_PROMPT: json.dumps(data)})
    financial, revisions, _ = structure._read_tables(
        model, [{"block": "comparisons", "type": "estimates", "role": "primary"}],
        blocks, order, "2026", 12, stats)
    series = financial[0]["items"][0]["series"]
    assert [(p["period_key"], p["kind"], p["value"]) for p in series] == [("FY2027Q3A", "actual", 11630)]
    assert not revisions and stats["numbers_dropped"] == 2


def test_revision_requires_both_values_in_the_same_metric_row():
    block = {"id": "revision", "page": 2, "cells": [
        ["", "FY2027E", ""], ["", "New", "Old"], ["EPS", "2.0", "1.0"], ["EPS", "3.0", "1.5"],
    ]}
    items = [{"metric": "eps", "metric_raw": "EPS", "series": [
        {"period": "FY2027E", "before": "1.0", "after": "2.0"},
        {"period": "FY2027E", "before": "1.0", "after": "3.0"},
    ]}]
    stats = {}
    revision = structure._revision_table({"compares": "previous", "items": items}, block, stats)
    assert [(p["before"]["value"], p["after"]["value"], [a["quote"] for a in p["anchors"]])
            for p in revision["items"][0]["series"]] == [(1.0, 2.0, ["1.0", "2.0"])]
    assert stats == {"numbers_dropped": 1, "numbers_kept": 1}



def test_inline_revision_headings_are_paired_by_period_and_side():
    block = {"id": "revision", "page": 3, "cells": [
        ["€m", "4Q26E (new)", "4Q26E (old)", "% change", "2026E (new)", "2026E (old)"],
        ["EPS (reported)", "-0.19", "-0.17", "16.8%", "1.79", "1.59"],
    ]}
    items = [{"metric": "eps", "metric_raw": "EPS (reported)", "series": [
        {"period": "4Q26E (new)", "before": "-0.17", "after": "-0.19"},
        {"period": "4Q26E (new)", "before": "-0.17", "after": "1.79"},
        {"period": "4Q26E (new)", "before": "16.8%", "after": "-0.19"},
    ]}]
    stats = {}
    read = structure._revision_table({"compares": "previous", "items": items}, block, stats)
    assert [(p["period_key"], p["after"]["value"]) for p in read["items"][0]["series"]] == [("FY2026Q4E", -0.19)]
    assert stats == {"numbers_dropped": 2, "numbers_kept": 1}


def test_table_input_includes_complete_rows_past_the_old_row_cap():
    rows = [["Metric", "2026E"]] + [[f"Metric {i}", str(i)] for i in range(1, 61)]
    block = {**TABLE, "id": "table", "page": 2, "cells": rows}
    text = structure._table_input(block, {"table": block}, {2: ["table"]})
    assert [json.loads(row) for row in text.splitlines()[3:]] == rows


def test_analyzed_reports_are_queued_for_structure(monkeypatch):
    submit = Mock()
    monkeypatch.setattr("skills.report.skill.enqueue", submit)
    ReportSkill()._after_extract(7)
    assert [call.args[0] for call in submit.call_args_list] == ["report_chain", "report_translate", "report_structure"]
