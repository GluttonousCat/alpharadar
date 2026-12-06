# -*- encoding: utf-8 -*-
"""Collect, download and ingest report attachments; queue their model analysis."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from core.config import get_config
from core.local_state import file_lock, read_json, write_json
from core.logger import get_logger
from core.observability import observed, task_progress
from core.offpeak import local_time
from core.offpeak_queue import queue_root
from core.paths import PathManager
from tools.zsxq import pause as zsxq_pause
from tools.zsxq.downloader import FileDownloader

logger = get_logger(__name__)


def _process_one_report(group_id: str) -> str:
    """Ingest the ready attachment and register its paid work."""
    from workflows.reports.sync import ZSXQ2PGSync
    from workflows.reports.deduplicate import merge

    try:
        task_progress("同步下载文件至研报库")
        new_ids = ZSXQ2PGSync(str(group_id), ready_limit=1).run() or []
        task_progress("合并重复报告")
        merge()
    except Exception as exc:
        return f"error: report ingestion ({exc})"
    return "ok" if new_ids else "noop"


def _history_file(group_id: str):
    """Where the walk through the group's history stands, one file per group."""
    return Path(PathManager().get_group_dir(str(group_id))) / "history.json"


def _keep(group_id: str, stream: str, outcome: dict) -> None:
    """Remember where a list stopped so that the next round continues there. A list that
    has got back to the files and topics stored before leaves nothing behind; one that
    was given up leaves the point it did not get past."""
    if "walk" not in outcome:
        return                                  # nothing was read
    path = _history_file(group_id)
    history = read_json(path)
    if outcome["done"]:
        history.pop(stream, None)
        if outcome.get("unfilled"):
            history[f"{stream}_unfilled"] = outcome["unfilled"]
    else:
        history[stream] = outcome["walk"]
    write_json(path, history)


def _under_daily_cap(dl) -> bool:
    """Whether ``zsxq.daily_download_cap`` leaves room for the day (Beijing time). The
    group refuses a day with too many downloads — API code 13607, met at about 460 —
    and a backlog day at a few minutes a file would otherwise come close to it."""
    cap = int(get_config().get("zsxq.daily_download_cap", 0))
    if not cap:
        return True
    midnight = local_time().replace(hour=0, minute=0, second=0, microsecond=0)
    since = midnight.astimezone(timezone.utc).replace(tzinfo=None)       # SQLite keeps UTC
    if dl.db.downloaded_since(since) >= cap:
        logger.info(f"今日下载已达上限 {cap}, 零点后继续")
        return False
    return True


def _topic_page(group_id: str) -> dict:
    """One page further back on the topics while that list has not got back to the topics
    stored before; once it has, nothing is asked."""
    history = read_json(_history_file(group_id))
    if not history.get("topics"):
        return {}
    from tools.zsxq.crawler import ZSXQCrawler

    crawler = ZSXQCrawler(get_config().zsxq_cookie, str(group_id))
    try:
        outcome = crawler.collect_topics(count=20, walk=history["topics"])
    finally:
        crawler.close()
    _keep(group_id, "topics", outcome)
    return outcome


def download_next(group_id: str, retry: bool = True) -> dict:
    """Download one file for the all-day downloader: a due retry first, then the newest
    pending file. The round also takes the file list and the topics one page further back
    while they have not got back to the files and topics stored before, so a gap of any
    length is filled newest first, a page at a time. With nothing left locally, the
    newest page of the file list says whether a report has arrived."""
    cookie = get_config().zsxq_cookie
    if not cookie:
        return {"error": "no cookie"}
    if zsxq_pause.state():
        return {"paused": True}
    dl = FileDownloader(cookie, str(group_id))
    try:
        allowed = _under_daily_cap(dl)
        stats = dl.download_retry(limit=1) if retry and allowed else {}
        if not stats.get("total") and allowed:
            stats = dl.download_pending(max_files=1)
        idle = not stats.get("total")
        # One page further back while the list is behind; an idle round also reads the
        # newest page, which is how a report that has just arrived is noticed
        history = read_json(_history_file(group_id))
        listed = dl.collect_files(max_pages=1, walk=history.get("files")) if idle or history.get("files") else {}
        if listed:
            _keep(group_id, "files", listed)
        if idle:
            if listed.get("error"):
                stats = {"total": 0, "success": 0, "failed": 1, "error": listed["error"]}
            elif not allowed:
                stats = {"total": 0, "success": 0, "failed": 0, "capped": True}
            else:
                stats = dl.download_pending(max_files=1)
                if not stats.get("total") and not retry:
                    stats = dl.download_retry(limit=1)       # nothing new is waiting: an old failure gets the round
        _topic_page(group_id)
    finally:
        dl.close()
    if stats.get("success"):
        logger.info(f"🔬 已处理下载 ({_process_one_report(group_id)})")
    return stats


@observed("reports_fetch", "研报抓取与逐篇入库")
def run_once(
    group_id: str,
    max_fetch: int = 10,
    max_pages: int = 10,
    download_only_files: bool = False,
    crawl_topics: bool = True,
) -> dict:
    """Run one fetch round; returns statistics."""
    cookie = get_config().zsxq_cookie
    if not cookie:
        logger.error("未配置 ZSXQ_COOKIE")
        return {"error": "no cookie"}
    if zsxq_pause.state():
        return {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "group": group_id, "paused": True}

    result = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "group": group_id}
    history = read_json(_history_file(group_id))

    # 0. Also read the latest topics (research-report core-view text lives in the
    #    topics; read daily to stay in sync)
    if crawl_topics:
        task_progress("抓取最新话题")
        from tools.zsxq.crawler import ZSXQCrawler

        try:
            crawler = ZSXQCrawler(cookie, str(group_id))
            # Topic crawl intervals come from config (zsxq.crawl_interval_min/max),
            # no longer hardcoded
            _cfg = get_config()
            crawler.set_custom_intervals(
                crawl_interval_min=float(_cfg.get("zsxq.crawl_interval_min", 1.5)),
                crawl_interval_max=float(_cfg.get("zsxq.crawl_interval_max", 2.5)),
            )
            result["topics"] = crawler.collect_topics(count=20, walk=history.get("topics"))
            crawler.close()
        except Exception as e:
            result["topics"] = {"error": str(e)}
            task_progress(warning=f"话题抓取失败: {e}")
        _keep(group_id, "topics", result["topics"])

    dl = FileDownloader(cookie, str(group_id))
    dl.requeue_replaced()

    # 1. Collect the file list
    if not download_only_files:
        task_progress("收集待下载文件清单")
        result["collect"] = dl.collect_files(max_pages=max_pages, walk=history.get("files"))
        _keep(group_id, "files", result["collect"])

    before_stats = dl.db.get_stats()
    pending_before = before_stats.get("pending", 0)
    result["pending_before"] = pending_before

    if max_fetch > 0:
        # Failed downloads are retried here rather than queued behind the pending backlog.
        for _ in range(3):
            stats = dl.download_retry(limit=1)
            if not stats.get("total"):
                break
            if stats.get("failed"):
                task_progress(warning="重试下载仍未成功，请查看采集日志")
            if stats.get("success"):
                logger.info(f"🔬 已处理重试下载 ({_process_one_report(group_id)})")

    processed = 0
    if pending_before > 0 and max_fetch > 0:
        # FileDownloader applies the configured download intervals.
        n_done = 0
        while n_done < max_fetch:
            task_progress(
                "下载研报（含反检测等待间隔）",
                completed=n_done,
                total=min(max_fetch, pending_before),
            )
            # Download one by one (download_pending internally picks by pending status)
            stats = dl.download_pending(max_files=1)
            if stats.get("failed", 0):
                task_progress(warning="本轮存在下载失败，请查看采集日志")
            if stats.get("total", 0) == 0:
                break
            n_done += 1
            # Immediately process the just-downloaded file
            task_progress(
                "逐篇入库、排队与去重",
                completed=n_done,
                total=min(max_fetch, pending_before),
            )
            status = _process_one_report(group_id)
            if status.startswith("error"):
                task_progress(warning=status)
            processed += 1
            logger.info(f"🔬 已处理下载 {processed} 篇 ({status})")

    after_stats = dl.db.get_stats()
    result["download"] = after_stats
    result["processed_inline"] = processed

    dl.close()

    # Sync ready attachments left by an earlier interruption.
    try:
        task_progress("收尾：补齐研报入库")
        from workflows.reports.sync import ZSXQ2PGSync

        sync = ZSXQ2PGSync(str(group_id), ready_limit=1)
        sync.run()
        result["pg_sync"] = "ok"
    except Exception as e:
        result["pg_sync"] = f"error: {e}"
        task_progress(warning=f"收尾入库失败: {e}")

    return result


def main():
    parser = argparse.ArgumentParser(description="每日定时抓取知识星球文件")
    parser.add_argument(
        "--group", default=None, help="群组ID (默认 .env ZSXQ_GROUP_ID)"
    )
    parser.add_argument("--max-fetch", type=int, default=1, help="本次下载文件数上限, 默认 1 (每轮只取一个)")
    parser.add_argument("--pages", type=int, default=10, help="收集文件列表页数")
    parser.add_argument(
        "--check", action="store_true", help="仅检查当天新增文件, 不下载"
    )
    parser.add_argument(
        "--pause", action="store_true",
        help="暂停全部星球请求: 定时采集、全天下载和手动操作都不再访问, 直到 cookie 更新、--until 到期或 --resume",
    )
    parser.add_argument("--until", default=None, help="--pause 的到期时间(北京时间), 如 2026-12-07T08:00")
    parser.add_argument("--resume", action="store_true", help="解除暂停")
    args = parser.parse_args()

    if args.pause or args.resume:
        if args.resume:
            zsxq_pause.resume()
            print("已恢复星球请求")
        else:
            record = zsxq_pause.pause("手动暂停", args.until)
            print(f"已暂停星球请求, 自 {record['since']}"
                  + (f" 至 {record['until']}" if record.get("until") else ", 直到 cookie 更新或 --resume"))
        return

    group_id = args.group or get_config().zsxq_group_id
    if not group_id:
        logger.error("未指定群组ID (--group 或 .env ZSXQ_GROUP_ID)")
        sys.exit(1)

    if args.check:
        # Check only: list today's files
        _check_today(group_id)
        return

    # The service's round and downloader hold this lock: two processes never ask the
    # group's servers at the same time.
    with file_lock(queue_root() / "report-round.lock") as acquired:
        if not acquired:
            print("服务正在采集或下载, 本次不运行")
            sys.exit(2)
        result = run_once(group_id, max_fetch=args.max_fetch, max_pages=args.pages)

    print("\n=== 抓取结果 ===")
    for k, v in result.items():
        print(f"  {k}: {v}")

    if "error" in result:
        sys.exit(1)


def _check_today(group_id):
    """Check files added today (without downloading)."""
    pm = PathManager()
    db_path = pm.get_files_db_path(str(group_id))
    if not os.path.exists(db_path):
        print("文件库不存在, 请先运行收集")
        return

    from storage.sqlite.files import FilesDatabase

    db = FilesDatabase(db_path)
    today = datetime.now().strftime("%Y-%m-%d")
    rows = db.get_files_added_on(today)
    print(f"\n今天 ({today}) 新增 {len(rows)} 个文件:")
    for r in rows[:30]:
        print(f"  [{r['file_id']}] {r['name'][:60]} ({r['size'] // 1024}KB) {r['create_time']}")
    db.close()


if __name__ == "__main__":
    main()
