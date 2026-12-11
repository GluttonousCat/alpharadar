"""Ingest local annual and interim report parse products into PostgreSQL."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from core.config import get_config
from core.logger import get_logger
from core.paths import project_root
from tools.cninfo.contracts import CONTRACTS, check_data
from tools.cninfo.filters import classify_category, is_hk_report, normalize_ts_code, preferred_full_reports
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


def _select_announcement(entries, period, source):
    candidates = []
    for entry in entries:
        title = entry.get("title") or ""
        if classify_category(title) != period[2]:
            continue
        timestamp = entry.get("announce_ts")
        if timestamp is None and entry.get("announce_date"):
            timestamp = datetime.fromisoformat(str(entry["announce_date"])).timestamp() * 1000
        candidates.append(dict(entry, announcementTitle=title, announcementTime=timestamp))

    preferred = preferred_full_reports(candidates)
    # The downloader uses an attachment URL as the meta key when the ID is unavailable.
    matches = {
        str(aid): entry for entry in preferred
        if (aid := entry.get("announcement_id")) and str(aid) != entry.get("adjunct_url")
    }
    if not matches:
        return None
    if len({entry["title"] for entry in preferred}) != 1:
        logger.warning("年报 %s %s %s 的 %s 同时有不同标题的全文公告，归属待核", *period, source)
        return None
    aid = max(matches, key=lambda value: (int(value) if value.isdecimal() else -1, value))
    if len(matches) > 1:
        logger.info("年报 %s %s %s 的 %s 全文同名且披露时间相同，取最大公告 ID %s（候选 %s）",
                    *period, source, aid, ", ".join(sorted(matches)))
    return aid, matches[aid]


def _conflicts_with_hk_download(items_mtime, title, aid, local_entries):
    if is_hk_report(title):
        return False
    hk_downloads = [entry for entry in local_entries.values()
                    if entry.get("download_status") == "done" and is_hk_report(entry.get("title"))]
    if not hk_downloads:
        return False
    # Old HK records survive an A-share refresh. Require an actual A-share download
    # and an items file produced after it (a skipped download has no downloaded_at).
    downloaded_at = local_entries.get(aid, {}).get("downloaded_at")
    if not downloaded_at or any((entry.get("downloaded_at") or "") >= downloaded_at for entry in hk_downloads):
        return True
    return items_mtime < datetime.fromisoformat(downloaded_at).timestamp()


def _document(ts_code: str, year: int, category: str, *, items_mtime: float, allow_db: bool) -> dict:
    period = (ts_code, year, category)
    local_entries = {
        aid: entry for aid, entry in load_stock_meta(ts_code)["announcements"].items()
        if entry.get("report_year") == year and entry.get("category") == category
    }
    source = "meta"
    selected = _select_announcement(
        (dict(entry, announcement_id=aid) for aid, entry in local_entries.items()), period, source
    )
    if selected is None and allow_db:
        from storage.repositories.annual import list_period_announcements

        source = "db"
        selected = _select_announcement(list_period_announcements(*period), period, source)

    identity = {"ts_code": ts_code, "report_year": year, "category": category}
    if selected is not None:
        aid, entry = selected
        if not _conflicts_with_hk_download(items_mtime, entry["title"], aid, local_entries):
            return dict(identity, source_key=f"aid:{aid}", announcement_id=aid, title=entry["title"],
                        announce_date=entry.get("announce_date") or None, edition="original",
                        is_latest=True, attribution_source=source)
        logger.warning("年报 %s %s %s 有 HK 版下载记录，暂不能把现有产物归属到 A 股公告 %s", *period, aid)
    return dict(identity, source_key="legacy", announcement_id=None, title=None, announce_date=None,
                edition="unknown", is_latest=False, attribution_source=None)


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


def prepare_file(path: Path, root: Path, *, allow_db: bool = True) -> tuple[dict, dict, list[dict]]:
    """Read the file once and derive all data from those bytes."""
    with path.open("rb") as stream:
        items_mtime = os.fstat(stream.fileno()).st_mtime
        raw = stream.read()
    items_sha256 = sha256(raw).hexdigest()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("解析产物应为 JSON 对象")
    ts_code, year, category = _identity(path, data)
    for key in ("items", "sections", "repairs"):
        if not isinstance(data.get(key, {}), dict):
            raise ValueError(f"{key} 应为 JSON 对象")
    fails = check_data(data)["fails"]
    doc = _document(ts_code, year, category, items_mtime=items_mtime, allow_db=allow_db)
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
            doc, snapshot, sections = prepare_file(path, root, allow_db=not dry_run)
            if dry_run:
                status = "prepared"
            else:
                from storage.repositories.annual import save_snapshot

                result = save_snapshot(doc, snapshot, sections)
                status = result.status
                stats["retired_legacy"] += result.retired_legacy
                stats["legacy_kept"] += result.legacy_kept
        except Exception as exc:
            stats["failed"] += 1
            logger.warning("年报入库失败 %s (%s): %s", path, type(exc).__name__, exc)
            continue
        stats[status] += 1
        source = doc["attribution_source"]
        stats[f"source_{source}" if source else "legacy"] += 1
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="入库已解析的年报与半年报")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--stock", help="证券代码，如 688008 或 688008.SH")
    scope.add_argument("--all", action="store_true", help="处理全部股票（默认）")
    parser.add_argument("--dry-run", action="store_true", help="只读文件与本地 meta、校验及生成行")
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
    keys = ["inserted", "unchanged", "reactivated", "failed", "legacy",
            "retired_legacy", "legacy_kept", "source_meta", "source_db"]
    if args.dry_run:
        keys.insert(0, "prepared")
    print(" ".join(f"{key}={stats[key]}" for key in keys))
    return int(stats["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
