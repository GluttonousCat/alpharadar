"""Ingest local annual and interim report parse products into PostgreSQL."""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from core.config import get_config
from core.logger import get_logger
from core.paths import project_root
from tools.cninfo.contracts import CONTRACTS, check_data
from tools.cninfo.filters import is_full_periodic_report, normalize_ts_code
from tools.cninfo.parse import MD_ROOT
from tools.cninfo.store import load_stock_meta

logger = get_logger(__name__)
_FILENAME = re.compile(r"([0-9]{4})_(ndbg|bndbg)_items\.json")
_ITEM_KEYS = tuple(key for key, contract in CONTRACTS.items() if contract["kind"] == "item")


def canonical_json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _identity(path: Path, data: dict) -> tuple[str, int, str]:
    match = _FILENAME.fullmatch(path.name)
    ts_code = path.parent.name
    if not match or normalize_ts_code(ts_code) != ts_code:
        raise ValueError(f"文件名或股票目录格式错误：{path}")
    year, category = int(match[1]), match[2]
    if (year == 0 or data.get("ts_code") != ts_code or type(data.get("report_year")) is not int
            or data["report_year"] != year or data.get("category") != category):
        raise ValueError(f"JSON 身份与股票目录或报告期文件名不一致：{path}")
    return ts_code, year, category


def _document(ts_code: str, year: int, category: str) -> dict:
    announcements = load_stock_meta(ts_code)["announcements"]
    matches = [
        (aid, entry) for aid, entry in announcements.items()
        if entry.get("report_year") == year and entry.get("category") == category
        and is_full_periodic_report(entry.get("title") or "")
    ]
    if len(matches) == 1:
        aid, entry = matches[0]
        # The downloader can use an attachment URL as a metadata key when the ID is missing.
        if aid and aid != entry.get("adjunct_url"):
            return {
                "ts_code": ts_code, "report_year": year, "category": category,
                "source_key": f"aid:{aid}", "announcement_id": aid, "title": entry["title"],
                "announce_date": entry.get("announce_date") or None,
                "edition": "original", "is_latest": True,
            }
    return {
        "ts_code": ts_code, "report_year": year, "category": category, "source_key": "legacy",
        "announcement_id": None, "title": None, "announce_date": None,
        "edition": "unknown", "is_latest": False,
    }


def _section_rows(data: dict, doc: dict) -> tuple[dict, list[dict]]:
    section_titles = {}
    rows = []
    duplicates = Counter()
    anchor_prefix = [
        "annual-section-v1", doc["ts_code"], doc["report_year"], doc["category"], doc["source_key"],
    ]

    def append(key: str, sub_idx: int, section: dict) -> None:
        title, text = section.get("title", ""), section.get("text", "")
        tables = section.get("tables", [])
        if not isinstance(title, str) or not isinstance(text, str) or not isinstance(tables, list):
            raise ValueError(f"披露项或小节格式错误：{key}#{sub_idx}")
        for table in tables:
            if (not isinstance(table, dict) or not isinstance(table.get("header", []), list)
                    or not isinstance(table.get("rows", []), list)
                    or any(not isinstance(row, list) for row in table.get("rows", []))):
                raise ValueError(f"表格格式错误：{key}#{sub_idx}")
        digest = sha256(canonical_json([title, text, tables])).hexdigest()
        duplicates[key, digest] += 1
        section_id = sha256(
            canonical_json([*anchor_prefix, key, digest, duplicates[key, digest]])
        ).hexdigest()[:16]
        rows.append({
            "section_id": section_id, "section_key": key, "sub_idx": sub_idx, "title": title,
            "body_text": text, "tables": tables, "content_sha256": digest, "text_chars": len(text),
        })

    items = data.get("items", {})
    for key in _ITEM_KEYS:
        if key in items:
            append(key, 0, items[key])
    for key, section in data.get("sections", {}).items():
        if key in _ITEM_KEYS:
            raise ValueError(f"章节键与披露项冲突：{key}")
        section_titles[key] = section.get("title", "")
        for sub_idx, subsection in enumerate(section.get("subsections", []), 1):
            append(key, sub_idx, subsection)
    return section_titles, rows


def prepare_file(path: Path, root: Path) -> tuple[dict, dict, list[dict]]:
    """Read the file once and derive all data from those bytes."""
    raw = path.read_bytes()
    items_sha256 = sha256(raw).hexdigest()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("解析产物应为 JSON 对象")
    ts_code, year, category = _identity(path, data)
    for key in ("items", "sections", "repairs"):
        if not isinstance(data.get(key, {}), dict):
            raise ValueError(f"{key} 应为 JSON 对象")
    fails = check_data(data)["fails"]
    doc = _document(ts_code, year, category)
    section_titles, sections = _section_rows(data, doc)
    status = ("partial" if fails else "pass") if sections else "empty"
    snapshot = {
        "parser_version": data.get("parser_version"),
        "items_path": path.resolve().relative_to(root.resolve()).as_posix(),
        "items_sha256": items_sha256,
        "check_status": status,
        "check_fails": fails,
        "repairs": data.get("repairs", {}),
        "section_titles": section_titles,
    }
    return doc, snapshot, sections


def ingest_files(paths, root: Path, *, dry_run: bool = False) -> Counter:
    stats = Counter()
    for path in paths:
        try:
            doc, snapshot, sections = prepare_file(path, root)
            if dry_run:
                status = "prepared"
            else:
                from storage.repositories.annual import save_snapshot

                status = save_snapshot(doc, snapshot, sections)
        except Exception as exc:
            stats["failed"] += 1
            logger.warning("年报入库失败 %s (%s): %s", path, type(exc).__name__, exc)
            continue
        stats[status] += 1
        stats["legacy"] += doc["source_key"] == "legacy"
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="入库已解析的年报与半年报")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--stock", help="证券代码，如 688008 或 688008.SH")
    scope.add_argument("--all", action="store_true", help="处理全部股票（默认）")
    parser.add_argument("--dry-run", action="store_true", help="只读文件、校验及生成行")
    args = parser.parse_args()
    ts_code = normalize_ts_code(args.stock) if args.stock else None
    if args.stock and ts_code is None:
        parser.error("--stock 需要有效的证券代码")

    root = project_root()
    files = sorted(
        p for p in MD_ROOT.glob(f"{ts_code or '*'}/*_items.json")
        if p.name.endswith(("_ndbg_items.json", "_bndbg_items.json"))
    )
    if not args.dry_run:
        get_config()
    stats = ingest_files(files, root, dry_run=args.dry_run)
    keys = ["inserted", "unchanged", "reactivated", "failed", "legacy"]
    if args.dry_run:
        keys.insert(0, "prepared")
    print(" ".join(f"{key}={stats[key]}" for key in keys))
    return int(stats["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
