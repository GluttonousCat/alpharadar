"""Take the forwarding channel's marks out of what was read off the reports before their
files were cleaned of them: parsed pages, stored bodies, analyses, structured documents
and their facts. Nothing is written unless ``--apply`` is given, and a run that stops
part-way is simply run again: what was done is no longer found."""

import argparse
import json

from core.config import get_config
from tools.finance import report_analysis, report_doc, report_parse, report_text
from tools.pdf.parse import Parsed
from tools.zsxq import overlays
from tools.zsxq.overlays import strip_block, strip_marks


def clean_pages(pages) -> int:
    """Take the marks off the blocks of parsed pages, dropping a block nothing is left of
    and no reader failed on; how many blocks went."""
    dropped = 0
    for page in pages:
        kept = []
        for block in page["blocks"]:
            if strip_block(block):
                kept.append(block)
            else:
                dropped += 1
        page["blocks"] = kept
    return dropped


def clean_tree(node, key=None):
    """A stored analysis or document without the marks, in every text it holds; the channel
    is left out of the fields that name an institution, an author or a broker. A title is
    the report's own name as its file gives it, not text read off a page, and stays."""
    if isinstance(node, dict):
        return {name: clean_tree(value, name) for name, value in node.items()}
    if isinstance(node, list):
        out = []
        for value in node:
            cleaned = clean_tree(value, key)
            if cleaned != "" or value == "":          # an item that said only the mark goes
                out.append(cleaned)
        return out
    if isinstance(node, str):
        if key == "title":
            return node
        if key in ("org_name", "author", "broker") and overlays.WORDING.named.search(node):
            return ""
        return strip_marks(node)
    return node


def pages(apply, written) -> dict:
    """Parsed pages with a mark in a block, and the body of each of those reports that was
    written from its pages: written again from the pages as they are now, so that a quote
    still finds its line in them. A body that does not come from its pages is left to the
    next step. The time a parse was made is not touched: a document read from it before is
    not thereby made older than it."""
    counts = {"reports": 0, "blocks": 0, "bodies": 0}
    for row in report_parse.parsed_reports(overlays.WORDING.sought):
        stored = report_parse.load_parse(row["report_id"])
        blocks = stored["parse_json"]
        blocks = json.loads(blocks) if isinstance(blocks, str) else blocks
        before = json.dumps(blocks, ensure_ascii=False, sort_keys=True)
        text = Parsed(blocks, stored["page_count"]).text
        dropped = clean_pages(blocks)
        if json.dumps(blocks, ensure_ascii=False, sort_keys=True) == before:
            continue
        counts["reports"] += 1
        counts["blocks"] += dropped
        body = report_text.report_body(row["report_id"])
        written_again = bool(body) and body["content_text"] == text
        if apply:                 # the pages go back whether or not the body was made of them
            if written_again:
                report_text.save_body(row["report_id"], Parsed(blocks, stored["page_count"]).text)
            report_parse.replace_pages(row["report_id"], blocks)
        if written_again:
            counts["bodies"] += 1
            written.add(row["report_id"])
    return counts


def bodies(apply, written) -> dict:
    """Stored bodies that carry a mark and do not come from their pages as they are: a
    body from before the layout parse, or one of a report whose pages are gone."""
    counts = {"bodies": 0}
    for row in report_text.bodies_matching(overlays.WORDING.sought):
        if row["report_id"] in written:
            continue
        text = strip_marks(row["content_text"])
        if text == row["content_text"]:
            continue
        counts["bodies"] += 1
        if apply:
            report_text.save_body(row["report_id"], text)
    return counts


def translations(apply) -> dict:
    """Stored Chinese translations of the bodies: out of them too, as out of the bodies."""
    counts = {"translations": 0}
    for row in report_text.translations_matching(overlays.WORDING.sought):
        text = strip_marks(row["content_text_cn"])
        if text == row["content_text_cn"]:
            continue
        counts["translations"] += 1
        if apply:
            report_text.save_translation_again(row["report_id"], text)
    return counts


def analyses(apply) -> dict:
    """Stored analyses: out of every text, and the channel out of where it was named the
    institution or the author."""
    counts = {"analyses": 0}
    for row in report_analysis.analyses_matching(overlays.WORDING.sought):
        try:
            data = json.loads(row["analysis_json"]) if row["analysis_json"] else None
        except ValueError:             # not JSON: there is nothing in it to tell apart
            data = None
        cleaned = clean_tree(data) if data is not None else None
        org, author = ("" if overlays.WORDING.named.search(row[key] or "") else row[key] for key in ("org_name", "author"))
        if cleaned == data and (org, author) == (row["org_name"], row["author"]):
            continue
        counts["analyses"] += 1
        if apply:
            report_analysis.save_analysis(row["report_id"], json.dumps(cleaned, ensure_ascii=False) if cleaned is not None
                                          else row["analysis_json"], org, author)
    return counts


def documents(apply) -> dict:
    """Structured documents: out of every text, and the channel out of where the report is
    said to come from. The time a document was made is not touched."""
    counts = {"documents": 0}
    for row in report_doc.docs_matching(overlays.WORDING.sought):
        doc = json.loads(row["doc"]) if isinstance(row["doc"], str) else row["doc"]
        cleaned = clean_tree(doc)
        if cleaned == doc:
            continue
        counts["documents"] += 1
        if apply:
            report_doc.save_document(row["report_id"], cleaned)
    return counts


def facts(apply) -> dict:
    """The facts of a document hold the name a number was read under; they are told the
    name without the mark."""
    counts = {"metrics": 0, "facts": 0}
    for row in report_doc.metrics_matching(overlays.WORDING.sought):
        name = strip_marks(row["metric_raw"]).strip()
        if name == row["metric_raw"]:
            continue
        counts["metrics"] += 1
        if apply:
            counts["facts"] += report_doc.rename_metric(row["report_id"], row["metric_raw"], name)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description="去掉已入库的解析结果里转发渠道的广告和署名，默认只读预演")
    parser.add_argument("--apply", action="store_true", help="改写数据库；不给时只报告会改什么")
    args = parser.parse_args(argv)
    get_config()
    print("改写数据库" if args.apply else "只读预演")
    written = set()                  # reports whose body was written again from their pages
    for name, step in (("版面块", lambda: pages(args.apply, written)),
                       ("正文", lambda: bodies(args.apply, written)),
                       ("中文译文", lambda: translations(args.apply)),
                       ("分析结果", lambda: analyses(args.apply)),
                       ("结构化文档", lambda: documents(args.apply)),
                       ("数字事实", lambda: facts(args.apply))):
        print(f"{name}: {step()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
