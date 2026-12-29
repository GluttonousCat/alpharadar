"""Layout parsing of a report PDF ahead of analysis: programs read the file, the vision model only fills what has no text layer."""

import json
import os
from pathlib import Path

from core.logger import get_logger
from core.observability import task_progress
from core.offpeak import OffPeakEnded
from tools.finance import report_analysis, report_parse, report_text
from tools.pdf.parse import PAGE_MARK, PARSE_VERSION, Parsed, numbered, separated
from tools.zsxq.overlays import covered

logger = get_logger(__name__)
# What a reader answers when its image carries no text.
_BLANK = {"", "无", "none", "no text content", "(空白)"}
# How the request of a page names each of its images.
_PART = {"text": "文本拼接图", "table": "表格", "figure": "图表"}
_TOKEN_COUNTS = ("prompt_tokens", "completion_tokens")


def parse_report(report_id) -> bool:
    """Parse the report's PDF into ordered blocks and make their text the report's body.

    False leaves the text layer and the whole-page OCR in charge: no PDF, no detector
    installed, or nothing recovered. A parse counts only once its body was saved; pages
    kept from an earlier run of the same file are not parsed again.
    """
    from tools.pdf import page_count
    from tools.pdf.layout import LayoutUnavailable, detect_image
    from tools.pdf.parse import parse_pdf

    row = report_analysis.load_report(report_id)
    path = (row or {}).get("file_path") or ""
    if not path.lower().endswith(".pdf") or not Path(path).is_file():
        return False
    file_size, page_count = os.path.getsize(path), page_count(path)
    stored = report_parse.load_parse(report_id)
    pages = kept_pages(stored, file_size)
    if ((row.get("content_text") or "").startswith(PAGE_MARK.split("{")[0])
            and len(pages) == page_count and not _missing(pages)):
        return True
    task_progress(f"研报 #{report_id} 版面解析")
    usage = {"calls": 0}
    by_page = dict(((stored or {}).get("stats") or {}).get("by_page", {})) if pages else {}

    def keep(page):
        # Each page is committed as it completes, so a run cut off by the end of the window
        # resumes here; a page parsed again takes the place of the one it had.
        pages[:] = sorted([kept for kept in pages if kept["page"] != page["page"]] + [page],
                          key=lambda page: page["page"])
        measured = by_page.setdefault(str(page["page"]), {})
        for key, count in usage.items():
            measured[key] = measured.get(key, 0) + count
        report_parse.save_parse(report_id, report_parse.PARSER, PARSE_VERSION, file_size, page_count, pages,
                                _missing(pages), stats=_usage_totals(by_page))
        usage.clear()
        usage["calls"] = 0

    # A page with a block no reader could recover is not done: it is read again.
    done = {page["page"] for page in pages if not _missing([page])}
    try:
        # Where the forwarding channel printed its marks is blanked before the page is
        # read, whether or not the file itself was cleaned of them.
        parsed = parse_pdf(path, detect_image, readers=_readers(usage), done=done, on_page=keep, cover=covered)
    except LayoutUnavailable as e:
        logger.info(f"研报 #{report_id} 未做版面解析: {e}")
        return False
    except OffPeakEnded:
        raise
    except Exception:  # noqa: BLE001 the report keeps its text-layer or whole-page OCR route
        logger.exception("研报 #%s 版面解析失败", report_id)
        return False
    missing, read = _missing(pages), sum(block["source"] == "vision" for page in pages for block in page["blocks"])
    if missing > 2 and missing * 5 >= read:
        # The vision model failed through the document: its notices are not a body to analyze.
        logger.warning(f"研报 #{report_id} 版面解析有 {missing}/{read} 个识别块未读出, 本次不采用")
        return False
    text = Parsed(pages, page_count).text
    # Nothing recovered, or the report was merged away while it was being parsed.
    return bool(parsed and text.strip() and report_text.save_ocr_text(report_id, text))


def kept_pages(stored, file_size) -> list:
    """Pages an earlier run left for this very file, read by the current detector and parser logic."""
    if not stored or (stored["parser"], stored["version"], stored["file_size"]) != (
            report_parse.PARSER, PARSE_VERSION, file_size):
        return []
    pages = stored["parse_json"]
    return json.loads(pages) if isinstance(pages, str) else pages or []       # a str: stored before the column turned JSONB


def _missing(pages) -> int:
    return sum(block["missing"] for page in pages for block in page["blocks"])


def _usage_totals(by_page) -> dict:
    totals = {
        "pages": len(by_page), "vision_pages": sum(page["calls"] > 0 for page in by_page.values()),
        "calls": sum(page["calls"] for page in by_page.values()), "by_page": by_page,
    }
    for key in _TOKEN_COUNTS:
        known = [page[key] for page in by_page.values() if key in page]
        if known:
            totals[key] = sum(known)
    return totals


def _readers(usage=None) -> dict:
    """Vision readers by block kind; each takes a base64 PNG and returns its text, '' when there
    is none. The page reader takes the parts of a page in one request and answers each block
    under its number."""
    from core.llm import get_vision_llm
    from skills.report.prompts import (
        VISION_PARSE_BLOCK_PROMPT, VISION_PARSE_FIGURE_PROMPT, VISION_PARSE_PAGE_PROMPT, VISION_PARSE_TABLE_AGAIN,
        VISION_PARSE_TABLE_PROMPT,
    )
    from tools.pdf.ocr import ocr_page_png

    vision = get_vision_llm()

    def count_tokens(model_usage):
        for key in _TOKEN_COUNTS:
            value = getattr(model_usage, key, None)
            if isinstance(value, int):
                usage[key] = usage.get(key, 0) + value

    def ocr(images, prompt, request):
        if usage is None:
            return ocr_page_png(images, prompt, vision, request=request)
        usage["calls"] += 1
        return ocr_page_png(images, prompt, vision, request=request, on_usage=count_tokens)

    def read(prompt, blanks=_BLANK, request="转写这张图片。"):
        def reader(b64_png):
            text = ocr(b64_png, prompt, request).strip()
            return "" if text.casefold() in blanks else text
        return reader

    def table(b64_png):
        text = read(VISION_PARSE_TABLE_PROMPT)(b64_png)
        # The model does not always separate the cells of a wide table; asked once more, it does.
        if not separated(text):
            text = read(VISION_PARSE_TABLE_PROMPT, request=VISION_PARSE_TABLE_AGAIN)(b64_png) or text
        return text

    def page(parts):
        names, position = [], 1
        for kind, _, numbers in parts:
            span = f"区块 {numbers[0]}" if len(numbers) == 1 else f"区块 {numbers[0]}–{numbers[-1]}"
            names.append(f"第 {position} 张是{_PART[kind]}（{span}）")
            position += 1
        request = f"共 {len(parts)} 张图片：" + "；".join(names) + "。按编号顺序输出每一块。"
        found = numbered(ocr([b64_png for _, b64_png, _ in parts], VISION_PARSE_PAGE_PROMPT, request))
        answers = {}
        for kind, _, numbers in parts:
            for number in numbers:
                text = found.get(number, "")
                answers[number] = "" if kind != "text" and text.strip().casefold() in _BLANK else text
        return answers

    return {"page": page, "text": read(VISION_PARSE_BLOCK_PROMPT), "table": table,
            "figure": read(VISION_PARSE_FIGURE_PROMPT, set())}
