"""Report structure v1.1: the parsed blocks of a report into findings a program has checked.

The model reads and names; it never carries a number of its own. It says which block holds
the rating, which table is the forecast and which of its rows is EPS, copying every label and
number from a block. The program then looks for each copied label and number where the block
has it before anything is stored. What cannot be found is dropped, never corrected.
"""
import json
import os
import re
import time
from pathlib import Path

from core.config import get_config
from core.json_response import parse_json_response
from core.logger import get_logger
from core.observability import observed, task_progress
from skills.report.anchors import flat_quote, matching_quote
from skills.report.periods import month_heading, parse_period as _period, period_details
from skills.report.prompts import (
    REPORT_CATALYSTS_PROMPT, REPORT_FINANCIAL_TABLE_PROMPT, REPORT_PLAN_PROMPT, REPORT_RATING_PRICE_RETRY_PROMPT,
    REPORT_REVISION_TABLE_PROMPT, REPORT_THESIS_PROMPT, REPORT_VALUATION_TABLE_PROMPT,
)
from skills.report.table_periods import period_value, subannual_axes
from tools.finance import report_analysis, report_doc, report_parse

logger = get_logger(__name__)

SCHEMA_VERSION, EXTRACTOR = "v1.1", "structure-v1.1.2"
MARKETS = ("A股", "H股", "TW股", "日股", "韩股", "美股", "欧洲股", "东南亚股", "宏观", "商品", "行业", "其他")
REPORT_TYPES = ("company", "industry", "macro", "strategy", "commodity", "other")
ROLES = ("primary", "peer", "segment")
METRICS = ("revenue", "operating_profit", "net_profit", "eps", "bps", "roe", "ebitda", "gross_margin", "net_margin", "other")
VALUATION_METRICS = ("pe", "ev_ebitda", "pb", "ps", "other")
TABLE_TYPES = ("forecast", "history", "estimates", "revisions", "valuation", "rating_list", "disclosure", "other")
FINANCIAL_TABLES = ("forecast", "history")
READ_ORDER = ("forecast", "history", "estimates", "revisions", "valuation")
# What a row of numbers is: the firm's forecast, its earlier one, market consensus, or what happened.
ROW_KINDS = ("estimate", "previous", "consensus", "actual")
TABLE_COLUMNS, TABLE_CHARS = 40, 12000
PLAN_TABLE_CHARS = 24_000
_COVER_TEXT = ("text", "title", "list", "aside_text")
_COVER_CAPTIONS = ("table_caption", "image_caption")
_NUMBER = re.compile(r"\d[\d,.]*")
_CURRENCY = re.compile(r"[A-Z]{3}")
_VALUATION_PASSAGE = re.compile(
    r"\bprice target\b|\btarget price\b|\b(?:valu(?:e|ation)|based on)\b.{0,65}\d+(?:\.\d+)?\s*[x×](?!\w)"
    r"|目标价|目标价格", re.I,
)


@observed("report_structure", "闲时研报结构化")
def structure_report(report_id, *, redo=False) -> bool:
    """Read the report's parsed blocks into its structured document and numeric facts.

    False when there is nothing to read: no report, or no parse and no detector to make one.
    By default, reuse any saved document. Explicit redo always reruns extraction
    from the available parsed blocks.
    """
    from core.llm import get_extract_llm
    from skills.report.parse import kept_pages, parse_report

    if not redo and report_doc.load_doc(report_id):
        return True
    row = report_analysis.load_report(report_id)
    path = (row or {}).get("file_path") or ""
    if not row or not path.lower().endswith(".pdf") or not Path(path).is_file():
        return False
    parse_report(report_id)                # keeps the parse current; False still leaves a stored parse usable
    stored = report_parse.load_parse(report_id)
    pages = kept_pages(stored, os.path.getsize(path)) if stored else []
    if not pages:
        logger.info(f"研报 #{report_id} 没有版面解析结果, 未做结构化")
        return False
    task_progress(f"研报 #{report_id} 结构化")
    blocks, order = _index(pages)
    stats = {"calls": 0, "table_calls": 0, "tables_skipped": 0,
             "rating_price_retry_calls": 0, "rating_price_retry_recovered": 0}
    start = time.perf_counter()
    published = str(row.get("publish_date") or "")
    llm = get_extract_llm(timeout=180)
    title = row.get("title") or row.get("file_name") or f"#{report_id}"

    plan_data = _ask(llm, REPORT_PLAN_PROMPT + "\n\n" + _plan_input(title, blocks, stats), stats)
    plan = _plan(plan_data, blocks, stats)
    _retry_rating_and_price(llm, plan_data, plan, blocks, stats)
    limit = max(0, int(get_config().get("report_structure.max_table_calls", 12)))
    financial, revisions, valuation = _read_tables(llm, plan["tables"], blocks, order, published, limit, stats)
    reading = _expand(plan["thesis"] + plan["cover"], blocks, order)
    derivation = _expand(plan["valuation"], blocks, order)
    thesis_data = _ask(llm, REPORT_THESIS_PROMPT + "\n\n" + _blocks_input(reading, blocks, 9000)
                       + "\n\n目标价推导候选块:\n" + _blocks_input(derivation, blocks, 9000), stats) if reading or derivation else {}
    thesis = _thesis(thesis_data, blocks, stats)
    catalysts, risks = _expand(plan["catalysts"], blocks, order), _expand(plan["risks"], blocks, order)
    labels = {block_id: "catalyst" for block_id in catalysts} | {block_id: "risk" for block_id in risks}
    events = _events(_ask(llm, REPORT_CATALYSTS_PROMPT + "\n\n"
                          + _blocks_input(catalysts + risks, blocks, 14000, labels), stats), blocks, stats) \
        if catalysts or risks else {"catalysts": [], "risks": []}
    doc = {
        "report": {"title": title, "type": plan["type"], "language": plan["language"], "subjects": plan["subjects"],
                   "rating": plan["rating"], "target_price": plan["target_price"],
                   "broker": row.get("org_name"), "published": str(row.get("publish_date") or "") or None},
        "thesis": thesis,
        "financials": financial,
        "revisions": revisions,
        "valuation": {"tables": valuation, "findings": _findings(thesis_data.get("valuation_findings"), blocks, stats, "text")},
        "catalysts": events["catalysts"],
        "risks": events["risks"],
    }
    stats["seconds"] = round(time.perf_counter() - start, 1)
    report_doc.save_doc(report_id, SCHEMA_VERSION, EXTRACTOR, llm.model, doc, stats, _facts(report_id, doc))
    task_progress(f"研报 #{report_id} 结构化完成", kept=stats.get("numbers_kept", 0), dropped=stats.get("numbers_dropped", 0))
    return True


def _read_tables(llm, plan, blocks, order, published, limit, stats) -> tuple:
    tables = sorted((entry for entry in plan if entry["type"] in READ_ORDER),
                    key=lambda entry: READ_ORDER.index(entry["type"]))
    financial, revisions, valuation = [], [], []
    reads = stats.setdefault("table_reads", [])
    seen = set()
    for entry in tables:
        block_id, table_type = entry["block"], entry["type"]
        if block_id in seen:
            continue
        seen.add(block_id)
        block = blocks[block_id]
        record = {"block": block_id, "page": block["page"], "type": table_type}
        reads.append(record)
        remaining = limit - stats["table_calls"]
        if remaining <= 0:
            record["status"] = "budget"
            stats["tables_skipped"] += 1
            continue
        periods, period_boundaries = {}, []
        actual_columns = _actual_columns(_head(block)) if table_type == "estimates" else set()
        if table_type in FINANCIAL_TABLES:
            caption, _, previous = _table_context(block, blocks, order)
            rows, periods, period_boundaries = subannual_axes(block["cells"], caption, previous)
            if periods:
                block = {**block, "cells": rows}
        if table_type == "valuation":
            prompt, destination = REPORT_VALUATION_TABLE_PROMPT, valuation
        elif not actual_columns and table_type in ("estimates", "revisions"):
            prompt, destination = REPORT_REVISION_TABLE_PROMPT, revisions
        else:
            prompt, destination = REPORT_FINANCIAL_TABLE_PROMPT, financial
            if actual_columns:
                prompt += "\n只读列标题为 Actual（实际值）的数，不读预期和差值。"
        attempts = 1 if table_type == "valuation" else min(2, remaining)
        data = _ask(llm, prompt + "\n\n" + _table_input(block, blocks, order), stats, table_attempts=attempts)
        if data is None:
            record["status"] = "invalid"
            stats["table_answers_invalid"] = stats.get("table_answers_invalid", 0) + 1
            continue
        kept, dropped = stats.get("numbers_kept", 0), stats.get("numbers_dropped", 0)
        if destination is revisions:
            read = _revision_table(data, block, stats)
        else:
            read = _financial_table(data, block, stats, table_type, published, periods=periods, period_boundaries=period_boundaries,
                                    actual_columns=actual_columns)
        record.update(status="read", kept=stats.get("numbers_kept", 0) - kept,
                      dropped=stats.get("numbers_dropped", 0) - dropped)
        if read["items"]:
            destination.append({**read, "role": entry["role"]})
    return financial, revisions, valuation


# ---- what the model is shown ----

def _index(pages) -> tuple:
    """Blocks by id, each with its page, and the ids of each page in reading order."""
    blocks = {block["id"]: {**block, "page": page["page"]} for page in pages for block in page["blocks"]}
    return blocks, {page["page"]: [block["id"] for block in page["blocks"]] for page in pages}


def _plan_input(title, blocks, stats) -> str:
    order = sorted(blocks.values(), key=lambda block: (block["page"], block["id"]))
    cover, size = [], 0
    first_page = [block for block in order if block["page"] == 1 and not block["missing"]]
    # Keep short captions ahead of longer prose when reserving space; show them in reading order.
    captions = [block for block in first_page if block["kind"] in _COVER_CAPTIONS and 0 < len(_space(block["text"])) <= 160]
    prose = [block for block in first_page if block["kind"] in _COVER_TEXT]
    for block in captions + prose:
        line = _shown(block, 600)
        size += len(line) + (1 if cover else 0)
        if size > 3500:
            break
        cover.append(line)
    titles = [_shown(block, 80) for block in order if block["kind"] == "title" and not block["missing"]][:120]
    valuation = []
    for block in order:
        if block["page"] == 1 or block["kind"] not in ("text", "list", "aside_text") or block["missing"]:
            continue
        text = _space(block["text"])
        if (match := _VALUATION_PASSAGE.search(text)) and len(valuation) < 16:
            excerpt = text[max(0, match.start() - 70):match.end() + 175]
            valuation.append(f"[{block['id']}] {excerpt}")
    # A short table is shown whole: the rating and the price target of a summary box sit in
    # its third row, which a preview of two rows never reaches.
    table_blocks = [block for block in order if block["kind"] == "table" and len(block.get("cells") or []) >= 2]
    tables, size = [], 0
    for block in table_blocks:
        cells = block["cells"]
        shown = cells if len(cells) <= 8 else cells[:6]
        line = (f"[{block['id']}] 第{block['page']}页 {len(cells)}行 | "
                + " / ".join(" | ".join(cell[:24] for cell in row) for row in shown)[:420])
        size += len(line) + (1 if tables else 0)
        if size > PLAN_TABLE_CHARS:
            break
        tables.append(line)
    stats["plan_tables_skipped"] = len(table_blocks) - len(tables)
    return (f"研报标题: {title}\n\n首页文字:\n" + "\n".join(sorted(cover)) + "\n\n各页的标题块:\n" + "\n".join(titles)
            + "\n\n可能涉及目标价的段落:\n" + "\n".join(valuation)
            + "\n\n表格 (编号 页码 行数 | 各行, 行与行之间用 / 分开):\n" + "\n".join(tables))


def _rating_price_candidates(data, blocks) -> dict:
    """Use the two cited blocks and the cover's short text and tables."""
    cited = set()
    for field in ("rating", "target_price"):
        finding = data.get(field)
        if isinstance(finding, dict) and isinstance(block_id := finding.get("block"), str):
            cited.add(block_id)
    candidates = {}
    for block_id, block in blocks.items():
        if block["missing"]:
            continue
        cover = block["page"] == 1 and (block["kind"] == "table" or 0 < len(_space(block["text"])) <= 600)
        if block_id in cited or cover:
            candidates[block_id] = block
    return candidates


def _table_input(block, blocks, order) -> str:
    """A table as the model sees it: the caption above it and the notes under it, then its rows.
    The notes matter: they say what a footnote mark on a row means, as in '**' for the firm's
    own estimates and '§' for consensus numbers."""
    caption, notes, _ = _table_context(block, blocks, order)
    lines = [f"表题: {caption or '无'}\n表注: {notes or '无'}\n表格行:"[:TABLE_CHARS]]
    size = len(lines[0])
    for row in block["cells"]:
        line = json.dumps(row[:TABLE_COLUMNS], ensure_ascii=False)
        size += 1 + len(line)
        if size > TABLE_CHARS:
            break
        lines.append(line)
    return "\n".join(lines)


def _table_context(block, blocks, order):
    ids = order[block["page"]]
    at = ids.index(block["id"])
    above = [blocks[i] for i in ids[max(0, at - 2):at]]
    captions = [row["text"] for row in above if row["kind"] in ("table_caption", "title")]
    notes = [blocks[i]["text"] for i in ids[at + 1:at + 5] if blocks[i]["kind"] == "table_footnote"]
    # An isolated date panel can inherit a fiscal close from the table immediately above it.
    previous = (above[-1].get("cells") or []) if above and above[-1]["kind"] == "table" else []
    return " / ".join(captions), " / ".join(notes), previous


def _expand(ids, blocks, order) -> list:
    """The picked blocks and, under a picked title, the blocks of its section up to the next title:
    a heading chosen for its subject is only a name until what follows it is read."""
    expanded = []
    for block_id in dict.fromkeys(ids):
        block = blocks.get(block_id)
        if block is None:
            continue
        expanded.append(block_id)
        if block["kind"] == "title":
            following, at = order[block["page"]], order[block["page"]].index(block_id)
            for later in following[at + 1:]:
                if blocks[later]["kind"] == "title":
                    break
                expanded.append(later)
    return expanded


def _blocks_input(ids, blocks, limit, labels=None) -> str:
    """Blocks as the model sees them, each behind its id and, with ``labels``, the kind it was picked as."""
    lines, size = [], 0
    for block_id in dict.fromkeys(ids):
        block = blocks.get(block_id)
        if block is None or block["missing"]:
            continue
        label = (labels or {}).get(block_id)
        line = f"[{label + ' ' if label else ''}{block_id}] {_space(block['text'])}"
        if size + len(line) > limit:
            break
        lines.append(line)
        size += len(line)
    return "\n".join(lines)


def _shown(block, limit) -> str:
    return f"[{block['id']}] {_space(block['text'])[:limit]}"


# ---- the readings, each checked against its block ----

def _plan(data, blocks, stats) -> dict:
    """The map of the report; whatever points outside the parsed blocks is left out."""
    ids = lambda values: [v for v in (values if isinstance(values, list) else []) if isinstance(v, str)]  # noqa: E731
    subjects = []
    for item in data.get("subjects") or []:
        if isinstance(item, dict) and _text(item.get("name")):
            subjects.append({"name": _text(item.get("name")), "ticker": _ticker(item.get("ticker")),
                             "market": item["market"] if item.get("market") in MARKETS else "其他",
                             "role": item["role"] if item.get("role") in ROLES else "peer"})
    tables = [{"block": item["block"], "role": item.get("role") if item.get("role") in ROLES else "primary",
               "type": item["type"] if item.get("type") in TABLE_TYPES else "other"}
              for item in data.get("tables") or []
              if isinstance(item, dict) and isinstance(item.get("block"), str)
              and blocks.get(item["block"], {}).get("kind") == "table" and blocks[item["block"]].get("cells")]
    return {
        "type": data.get("report_type") if data.get("report_type") in REPORT_TYPES else "other",
        "language": data.get("language") if data.get("language") in ("zh", "en") else None,
        "subjects": subjects[:8],
        "rating": _rating(data.get("rating"), blocks, stats),
        "target_price": _target_price(data.get("target_price"), blocks, stats),
        "tables": tables,
        "thesis": [i for i in ids(data.get("thesis_blocks")) if i in blocks][:8],
        "valuation": [i for i in ids(data.get("valuation_blocks")) if i in blocks][:8],
        "cover": [block["id"] for block in sorted(blocks.values(), key=lambda b: b["id"])
                  if block["page"] == 1 and block["kind"] in ("text", "title") and not block["missing"]][:12],
        "catalysts": [i for i in ids(data.get("catalyst_blocks")) if i in blocks][:6],
        "risks": [i for i in ids(data.get("risk_blocks")) if i in blocks][:6],
    }


def _rating(finding, blocks, stats):
    current = _text(finding.get("current")) if isinstance(finding, dict) else None
    if not current:
        stats["rating_unread"] = stats.get("rating_unread", 0) + 1
        return None
    anchor = _anchored(finding, blocks, current, whole_rating=True)
    if anchor is None:
        stats["rating_dropped"] = stats.get("rating_dropped", 0) + 1
        return None
    return {"current": current, "previous": _text(finding.get("previous")), "anchors": [anchor]}


def _target_price(finding, blocks, stats):
    if not isinstance(finding, dict) or _value(finding.get("current")) is None:
        stats["price_unread"] = stats.get("price_unread", 0) + 1
        return None
    anchor = _anchored(finding, blocks, _digits(finding["current"]))
    if anchor is None:
        stats["price_dropped"] = stats.get("price_dropped", 0) + 1
        return None
    currency = finding.get("currency")
    return {"current": _value(finding["current"]), "previous": _value(finding.get("previous")),
            "currency": currency if isinstance(currency, str) and _CURRENCY.fullmatch(currency.upper()) else None,
            "anchors": [anchor]}


def _retry_rating_and_price(llm, data, plan, blocks, stats):
    """Ask once for rejected findings, using the same checks as the plan."""
    readers = {}
    if stats.get("rating_dropped"):
        readers["rating"] = _rating
    if stats.get("price_dropped"):
        readers["target_price"] = _target_price
    if not readers:
        return

    from openai import APIError

    candidates = _rating_price_candidates(data, blocks)
    excerpts = "\n\n".join(f"[{block_id}]\n{block['text'][:1200]}" for block_id, block in candidates.items())
    prompt = REPORT_RATING_PRICE_RETRY_PROMPT.format(fields="、".join(readers), blocks=excerpts)
    stats["calls"] += 1
    stats["rating_price_retry_calls"] += 1
    try:
        answer = parse_json_response(llm.invoke(prompt))
    except APIError as error:
        logger.warning("研报评级与目标价补问失败（%s）", type(error).__name__)
        return
    if not isinstance(answer, dict):
        return

    for field, read in readers.items():
        finding = read(answer.get(field), candidates, {})
        if finding is not None:
            plan[field] = finding
            stats["rating_price_retry_recovered"] += 1


def _anchored(finding, blocks, must_hold, *, whole_rating=False) -> dict | None:
    """The anchor of a finding once its quote is found in its block and the quote holds what the
    finding claims. The model sees a table as rows of cells and does not know how they are
    joined, so the search passes over whitespace and cell separators."""
    block_id, quote = finding.get("block"), finding.get("quote")
    if not isinstance(block_id, str) or not isinstance(quote, str):
        return None
    block = blocks.get(block_id)
    quote = matching_quote(quote, block, rating=must_hold if whole_rating else None)
    if quote is None or (must_hold and flat_quote(must_hold).casefold() not in flat_quote(quote).casefold()):
        return None
    return {"block": block["id"], "page": block["page"], "quote": quote}


def _financial_table(data, block, stats, table_type, published="", *, periods=None, period_boundaries=(),
                     actual_columns=()) -> dict:
    """Forecast rows whose every number sits where the table has that metric meet that period.

    A row can be marked as consensus numbers or as the firm's earlier forecast, which the
    notes under the table usually explain; such a row keeps that mark for every period. A
    period marked neither actual nor estimate is read from the calendar: a year before the
    report came out is over and done, from that year on it is still a forecast.
    """
    fallback = "estimate" if table_type == "forecast" else "actual"
    valuation = table_type == "valuation"
    metrics = VALUATION_METRICS if valuation else METRICS

    def unmarked(key, printed):
        if (month := month_heading(printed)) and re.match(r"\d{4}-\d{2}", published):
            report_month = int(published[:4]), int(published[5:7])
            return "actual" if month[:2] < report_month else "estimate"
        year = re.search(r"(?:19|20)\d{2}", key or "")
        if not year or not published[:4].isdigit():
            return fallback
        return "actual" if int(year.group()) < int(published[:4]) else "estimate"

    sections = _period_sections(block["cells"], periods or {}, period_boundaries)
    items = {}
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        row = item.get("kind") if item.get("kind") in ROW_KINDS else None
        series = _series(item, block, stats, row, unmarked, sections, exact_column=valuation,
                         actual_columns=actual_columns)
        if not series:
            continue
        # One entry per table row: the model may list the years already reported apart from
        # the forecast ones, and a row is known by its label and the mark it carries.
        key = (item.get("metric_raw"), series[0]["kind"] if series[0]["kind"] in ("consensus", "previous") else "")
        if key in items:
            items[key]["series"].extend(series)
            continue
        items[key] = {"metric": item.get("metric") if item.get("metric") in metrics else "other",
                      "metric_raw": _text(item.get("metric_raw")), "basis": _text(item.get("basis")), "series": series}
    return {"table": block["id"], "page": block["page"], "currency": _code(data.get("currency")), "unit": _text(data.get("unit")),
            "items": list(items.values())}


def _period_sections(cells, periods, period_boundaries):
    annual = cells[:period_boundaries[0]] if period_boundaries else cells
    if not periods:
        return annual, {}
    sections = {}
    for start, end in zip(period_boundaries, [*period_boundaries[1:], len(cells)]):
        for label in cells[start]:
            if label in periods:
                raw, key = periods[label]
                sections.setdefault(_squash(label), (raw, key, []))[2].append(cells[start:end])
    return annual, sections


def _series(item, block, stats, row, unmarked, sections, *, exact_column=False, actual_columns=()) -> list:
    """The numbers of one row; a dash is a cell with nothing to read, so it is passed over."""
    series = []
    for point in item.get("series") or []:
        if not isinstance(point, dict):
            continue
        label = point.get("period")
        annual, subannual = sections
        recovered = subannual.get(_squash(label))
        printed, normalized, regions = recovered if recovered else (label, label, [annual])
        key, kind, source = period_details(normalized)
        if not key or (actual_columns and kind == "estimate") or not any(
            _placed({"cells": cells, "reconstructed_header": bool(recovered)}, item.get("metric_raw"), label,
                    point.get("value"), exact_column=exact_column or bool(recovered), actual_columns=actual_columns)
            for cells in regions
        ):
            stats["numbers_dropped"] = stats.get("numbers_dropped", 0) + 1
            continue
        raw = _space(point["value"])
        value = _value(period_value(raw, reconstructed=bool(recovered)))
        if value is None:
            continue
        if actual_columns:
            if source in ("consensus", "broker_previous", "broker_estimate", "company_guidance"):
                stats["numbers_dropped"] = stats.get("numbers_dropped", 0) + 1
                continue
            kind = "actual"
        elif source in ("consensus", "broker_previous"):
            kind = "consensus" if source == "consensus" else "previous"
        elif row in ("consensus", "previous"):
            kind = row
        series.append({"period": _text(printed), "period_key": key,
                       "kind": kind or unmarked(key, printed if recovered else None),
                       **({"period_source": source} if source else {}),
                       "value": value, "value_raw": raw, "unit": _unit(raw),
                       "anchors": [{"block": block["id"], "page": block["page"], "quote": raw}]})
    stats["numbers_kept"] = stats.get("numbers_kept", 0) + len(series)
    return series


def _revision_table(data, block, stats) -> dict:
    """Old and new values of a forecast, each found in the row of its metric, under its period,
    in a column the header marks as the earlier or as the current number."""
    before_kind = "previous" if data.get("compares") == "previous" else "consensus"
    cells, head, items = block["cells"], _head(block), {}
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        series = []
        for point in item.get("series") or []:
            if not isinstance(point, dict):
                continue
            before, after = _space(point.get("before")), _space(point.get("after"))
            label, period = item.get("metric_raw"), point.get("period")
            before_rows = _revision_rows(cells, head, label, period, before, "old")
            after_rows = _revision_rows(cells, head, label, period, after, "new")
            if not before_rows & after_rows:
                stats["numbers_dropped"] = stats.get("numbers_dropped", 0) + 1
                continue
            key, _, source = period_details(period)
            change = _space(point.get("change"))
            if change and not _in_row(cells, label, change):
                change = ""
            series.append({"period": _text(period), "period_key": key,
                           **({"period_source": source} if source else {}),
                           "before": {"value": _value(before), "value_raw": before, "kind": before_kind},
                           "after": {"value": _value(after), "value_raw": after, "kind": "estimate"},
                           "change": change or None,
                           "anchors": [{"block": block["id"], "page": block["page"], "quote": value}
                                       for value in dict.fromkeys((before, after))]})
        stats["numbers_kept"] = stats.get("numbers_kept", 0) + len(series)
        if series:
            items.setdefault(item.get("metric_raw"), {
                "metric": item.get("metric") if item.get("metric") in METRICS else "other",
                "metric_raw": _text(item.get("metric_raw")), "basis": _text(item.get("basis")), "series": []})["series"].extend(series)
    return {"table": block["id"], "page": block["page"], "compares": before_kind,
            "currency": _code(data.get("currency")), "unit": _text(data.get("unit")), "items": list(items.values())}


def _revision_rows(cells, head, metric, period, value, side) -> set:
    metric, value = _squash(metric), _squash(value)
    if not metric or not period or not value:
        return set()
    columns = [column for column in _under(head, period, comparison=True) if _side(head, column) == side]
    return {index for index, (row, own) in enumerate(zip(cells, _labelled(cells))) if metric in own
            and any(column < len(row) and _squash(row[column]) == value for column in columns)}


def _labelled(cells) -> list:
    """For each row, the labels it answers to: its own cells and, where a long label wraps, each
    cell joined with the label pieces printed on the numberless rows under it."""
    labels = []
    for index, row in enumerate(cells):
        pieces = [_squash(cell) for cell in cells[index + 1]] if index + 1 < len(cells) \
            and not any(_quantity(cell) for cell in cells[index + 1]) else []
        own = [_squash(cell) for cell in row]
        labels.append(set(own) | {label + piece for label in own if label and not _quantity(label)
                                  for piece in pieces if piece})
    return labels


def _in_row(cells, metric, value) -> bool:
    return any(_squash(value) in [_squash(cell) for cell in row]
               for row, own in zip(cells, _labelled(cells)) if _squash(metric) in own)


def _placed(block, metric, period, value, *, exact_column=False, actual_columns=()) -> bool:
    """Whether the table prints ``value`` where the row (or column) labelled ``metric`` meets the one labelled ``period``."""
    cells = block["cells"]
    head = cells[:1] if block.get("reconstructed_header") else _head(block, quantities=1 if exact_column else 2)
    metric, period, value = _squash(metric), _squash(period), _squash(value)
    if not metric or not period or not value or not cells or (exact_column and _value(metric) is not None):
        return False
    labels = _labelled(cells)
    across = not (exact_column or actual_columns) and any(metric in labels[index] for index in range(len(head)))
    body = range(len(head), len(cells)) if across or exact_column or actual_columns else range(len(cells))
    if across:
        columns = [c for row in head for c, cell in enumerate(row) if _squash(cell) == metric]
        return any(cells[index] and _squash(cells[index][0]) == period
                   and any(c < len(cells[index]) and _squash(cells[index][c]) == value for c in columns) for index in body)
    columns = {c for row in head for c, cell in enumerate(row) if _squash(cell) == period} if exact_column else _under(head, period)
    if actual_columns:
        columns &= actual_columns
    return any(c < len(cells[index]) and _squash(cells[index][c]) == value
               for index in body if metric in labels[index] for c in columns)


def _head(block, quantities=2) -> list:
    """The label rows above the table's first row of quantities, at most five."""
    head = []
    for row in block["cells"][:5]:
        if sum(_quantity(cell) for cell in row) >= quantities:
            break
        head.append(row)
    return head or block["cells"][:1]


def _under(head, period, *, comparison=False) -> set:
    """The columns under a period label. A flat header prints the label right above its column;
    a label spanning several columns is printed once, in the middle of them, so every column
    takes the nearest label of that header row."""
    raw = _squash(period)
    columns = set()
    if not raw or not head:
        return columns
    key = _period(period)[0] if comparison else raw
    if comparison and (not key or not any(_squash(cell) == raw for row in head for cell in row)):
        return columns
    width = max(len(line) for line in head)
    for row in head:
        labels = {}
        for column, cell in enumerate(row):
            parsed = _period(cell)[0]
            if parsed:
                labels[column] = parsed if comparison else _squash(cell)
        if not labels:
            continue
        for column in range(width):
            nearest = min(labels, key=lambda c: (abs(c - column), c))
            if labels[nearest] == key:
                columns.add(column)
    return columns


def _actual_columns(head) -> set:
    """An explicitly labelled actual in an actuals-versus-estimates comparison."""
    if any(_marker(cell) for line in head for cell in line):
        return set()
    return {column for line in head for column, cell in enumerate(line) if _squash(cell).casefold() == "actual"}


# How a comparison table names its two columns of numbers.
_OLD = ("old", "prev", "previous", "prior", "before", "调整前", "旧")
_NEW = ("new", "cur", "current", "updated", "revised", "after", "调整后", "新")


def _side(head, column) -> str | None:
    """Read a side from its period cell or a separate header row."""
    for row in head:
        if any(_period(cell)[0] and _marker(cell) for cell in row):
            return _marker(row[column]) if column < len(row) else None
    for row in head:
        if not any(_marker(cell) for cell in row):
            continue
        for cell in reversed(row[:column + 1]):
            if _squash(cell).casefold() in ("%change", "%diff.", "%diff", "change", "difference", "变动"):
                break
            if _marker(cell):
                return _marker(cell)
    return None


def _marker(cell) -> str | None:
    text = _squash(cell).casefold()
    key, _, source = period_details(cell)
    if source in ("broker_previous", "consensus"):
        return "old"
    if source == "broker_estimate":
        return "new"
    if (qualifier := re.search(r"\(([^()]+)\)$", text)) and key:
        text = qualifier[1]
    return "old" if text in _OLD else "new" if text in _NEW else None


def _thesis(data, blocks, stats) -> dict:
    return {"summary": _text(data.get("summary"), 600) or None,
            "key_points": _findings(data.get("key_points"), blocks, stats, "text")}


def _events(data, blocks, stats) -> dict:
    return {"catalysts": _findings(data.get("catalysts"), blocks, stats, "what", ("when",)),
            "risks": _findings(data.get("risks"), blocks, stats, "risk", ("trigger",))}


def _findings(items, blocks, stats, text_key, extra=()) -> list:
    """Statements in Chinese whose every number appears in a quote the cited block holds."""
    kept = []
    for item in items or []:
        if not isinstance(item, dict) or not _text(item.get(text_key)):
            continue
        anchors, quotes = [], ""
        for source in item.get("anchors") or []:
            anchor = _anchored(source, blocks, None) if isinstance(source, dict) else None
            if anchor:
                anchors.append(anchor)
                quotes += " " + anchor["quote"]
        if not anchors or not set(_NUMBER.findall(item[text_key])) <= set(_NUMBER.findall(quotes)):
            stats["findings_dropped"] = stats.get("findings_dropped", 0) + 1
            continue
        kept.append({text_key: _text(item[text_key]), **{key: _text(item.get(key)) or None for key in extra}, "anchors": anchors})
    return kept


def _value(text):
    """The number a cell prints, negative in parentheses; None unless the cell is a number,
    so a period such as FY2026E or 2024A is never taken for one."""
    text = _space(text)
    found = re.fullmatch(r"(?:US|HK|Rmb|CNY)?\s*[$€£¥]?\s*([+-]?\d[\d,]*(?:\.\d+)?)\s*[%xX×]?", text.strip("()"))
    if not found:
        return None
    value = float(found.group(1).replace(",", ""))
    return -value if text.startswith("(") and text.endswith(")") else value


def _quantity(cell) -> bool:
    return _value(cell) is not None and _period(cell)[0] is None


def _facts(report_id, doc) -> list:
    """The numbers of the document as rows: the subject of each table is the report's primary subject."""
    primary = next((item for item in doc["report"]["subjects"] if item["role"] == "primary"), {})
    subject = primary.get("ticker") or primary.get("name") or doc["report"]["title"]
    facts = []
    price = doc["report"]["target_price"]
    for which, kind in (("current", "current"), ("previous", "previous")):
        if price and price.get(which) is not None:
            facts.append({"report_id": report_id, "fact_type": "target_price", "subject": subject, "metric": "target_price",
                          "period": "NA", "value": price[which], "currency": price.get("currency"), "kind": kind,
                          "dims": {}, "anchor": price["anchors"][0]["block"]})
    for group, fact_type in ((doc["financials"], "financial"), (doc["revisions"], "revision"),
                             (doc.get("valuation", {}).get("tables", []), "valuation")):
        for table in group:
            for item in table["items"]:
                for point in item["series"]:
                    sides = (("before", point["before"]), ("after", point["after"])) if fact_type == "revision" \
                        else (("value", point),)
                    for _, side in sides:
                        if side.get("value") is None:
                            continue
                        dims = {"basis": item.get("basis"), "metric_raw": item["metric_raw"], "period_raw": point["period"],
                                "value_raw": side["value_raw"], "unit": side.get("unit") or table.get("unit"), "role": table.get("role")}
                        if source := point.get("period_source"):
                            dims["period_source"] = source
                        facts.append({"report_id": report_id, "fact_type": fact_type, "subject": subject, "metric": item["metric"],
                                      "period": point.get("period_key") or point["period"], "value": side["value"],
                                      "unit": dims["unit"], "currency": table.get("currency"), "kind": side["kind"], "dims": dims,
                                      "anchor": point["anchors"][0]["block"]})
    return facts


def _ask(llm, prompt, stats, *, table_attempts=None) -> dict | None:
    """One JSON answer from the model, asked for plainly once more when it came back in another shape."""
    for _ in range(2 if table_attempts is None else table_attempts):
        stats["calls"] += 1
        if table_attempts is not None:
            stats["table_calls"] += 1
        data = parse_json_response(llm.invoke(prompt))
        if isinstance(data, dict):
            return data
        prompt += "\n\n上一次回答不是合法的 JSON 对象。重新输出，只输出一个 JSON 对象。"
    if table_attempts is not None:
        return None
    raise RuntimeError("结构化模型没有返回 JSON 对象")


def _text(value, limit=300):
    return " ".join(str(value).split())[:limit] if isinstance(value, str) and value.strip() else None


def _space(value) -> str:
    return " ".join(str(value or "").split())


def _squash(value) -> str:
    return "".join(str(value or "").split())


def _digits(value) -> str:
    return "".join(re.findall(r"[\d.]", str(value or "")))


def _code(value):
    value = _text(value)
    return value.upper() if value and _CURRENCY.fullmatch(value.upper()) else None


def _ticker(value):
    value = _text(value)
    return value.upper().replace(" ", "") if value and re.fullmatch(r"[A-Za-z0-9.\- ]{2,16}", value) else None


def _unit(raw) -> str | None:
    return "%" if raw.endswith("%") else "x" if raw.lower().endswith(("x", "×")) else None
