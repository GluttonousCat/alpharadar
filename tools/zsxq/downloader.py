#!/usr/bin/env python3
"""
File download module.
Consolidated from the former zsxq_file_downloader.py; limited to downloading
one file at a time.
"""
import os
import time
import random
import shutil
from typing import Dict, Optional

from core.helpers import clean_cookie, reaches, sanitize_filename, is_chinese_translated
from core.logger import get_logger
from core.offpeak import local_time
from storage.sqlite.files import FilesDatabase
from storage.sqlite.topics import TopicsDatabase
from core.paths import PathManager
from tools.zsxq.anti_detect import AntiDetectManager
from tools.zsxq.overlays import clean_pdf
from tools.zsxq.pause import ZSXQSession, state as pause_state

logger = get_logger(__name__)

# The API answers 内部错误 to about one ask in five, whatever the file and however long since
# it was last asked: the same file gets an address on the next ask four times in five. The
# answer is not held against the file. It stays pending and is asked for first in the next
# round, at the usual spacing, at most ASKS_AGAIN_A_DAY more times that day.
INNER_ERROR = "内部错误"
ASKS_AGAIN_A_DAY = 2


def _today() -> str:
    """The day in Beijing time, which a file's asks again are counted by"""
    return local_time().strftime("%Y-%m-%d")


class FileDownloader:
    """File downloader - downloads at most one file per batch."""

    def __init__(self, cookie: str, group_id: str, db_path: str = None,
                 download_dir: str = None, log_callback=None):
        self.cookie = clean_cookie(cookie)
        self.group_id = group_id
        self.log_callback = log_callback
        self.stop_flag = False

        # Databases
        path_manager = PathManager()
        self.db_path = db_path or path_manager.get_files_db_path(group_id)
        self.db = FilesDatabase(self.db_path)

        # Download directory
        if download_dir is None:
            group_dir = path_manager.get_group_dir(group_id)
            self.download_dir = os.path.join(group_dir, "downloads")
        else:
            self.download_dir = os.path.join(download_dir, f"group_{group_id}")

        os.makedirs(self.download_dir, exist_ok=True)

        # API config
        self.base_url = "https://api.zsxq.com"

        # Anti-detection: the session's own headers, so a file download that passes none
        # still looks like the browser every other request names
        self.anti_detect = AntiDetectManager(self.cookie)
        self.session = ZSXQSession()
        self.session.headers.update(self.anti_detect.identity())
        self.last_refusal = None          # the API's answer when it gave no download address
        self.transient = False            # that answer was 内部错误, which says nothing about the file

        # Download pacing config (config.yaml zsxq: section; falls back to
        # built-in defaults)
        from core.config import get_config
        _cfg = get_config()
        self.long_sleep_min = float(_cfg.get("zsxq.download_long_sleep_min", 60))
        self.long_sleep_max = float(_cfg.get("zsxq.download_long_sleep_max", 120))
        # Files listed before this are left alone: the owner moves files that old away
        self.download_since = _cfg.get("zsxq.download_since") or None
        # Every download is kept as it was downloaded before its marks are taken off, in a
        # folder beside the download directory: the owner moves the originals to other storage
        # from time to time. Given a folder, that one is used instead.
        self.keep_originals = bool(_cfg.get("zsxq.keep_originals", True))
        beside = "originals" if os.path.basename(self.download_dir) == "downloads" else f"originals_{group_id}"
        self.originals_dir = _cfg.get("zsxq.originals_dir") or os.path.join(os.path.dirname(self.download_dir), beside)

        # Stats
        self.download_count = 0

        self.log(f"📁 下载目录: {self.download_dir}")

    def log(self, message: str):
        """Progress goes to the tools log (and its stdout mirror), not to print."""
        logger.info(message)
        if self.log_callback:
            self.log_callback(message)

    def set_stop_flag(self):
        """Set the stop flag."""
        self.stop_flag = True
        self.log("🛑 收到停止信号")

    def is_stopped(self) -> bool:
        """Check whether stopped."""
        return self.stop_flag

    def _sleep(self, duration: float):
        """Interruptible sleep."""
        start = time.time()
        while time.time() - start < duration:
            if self.is_stopped():
                return
            time.sleep(0.5)

    def _local_path(self, file_id: int, name: str, size: int) -> str:
        """Files are stored under their sanitized name. A different file that
        shares the name gets a prefixed copy instead of replacing it."""
        safe_name = sanitize_filename(name) or f"file_{file_id}"
        path = os.path.join(self.download_dir, safe_name)
        if os.path.exists(path) and self._as_listed(path) != size:
            path = os.path.join(self.download_dir, f"{file_id}_{safe_name}")
        return path

    def _as_listed(self, path: str) -> int:
        """Size the file on disk was listed at. One cleaned of its marks is smaller
        than it was downloaded, and still counts as the file it is."""
        on_disk = os.path.getsize(path)
        listed = self.db.listed_size(path, on_disk)
        return on_disk if listed is None else listed

    def _keep(self, path: str) -> Optional[str]:
        """The file as it was downloaded, copied into the originals directory before anything
        is taken off it: one original is kept for every cleaned download, and the owner moves
        the originals away from there. None where it is not kept, or could not be -- the file
        is cleaned all the same, for nobody who gets it is to see the marks."""
        if not self.keep_originals:
            return None
        kept = os.path.join(self.originals_dir, os.path.basename(path))
        try:
            os.makedirs(self.originals_dir, exist_ok=True)
            shutil.copy2(path, kept)
            return kept
        except OSError as e:
            logger.warning(f"原件没有留成, 照常去水印: {os.path.basename(path)} {type(e).__name__}")
            try:                                # a copy cut short is no original
                os.remove(kept)
            except OSError:
                pass
            return None

    def _clean(self, path: str) -> None:
        """Take the forwarding channel's marks off a PDF as it lands, the file as it was
        downloaded kept first, see _keep. A file that cannot be read is left as it is: the
        download itself has succeeded."""
        if not path.lower().endswith(".pdf") or not os.path.isfile(path):
            return
        kept = self._keep(path)
        try:
            result = clean_pdf(path, apply=True)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"去水印未做, 保留原文件: {os.path.basename(path)} {type(e).__name__}")
            result = None
        if kept and not (result and result["changed"]):
            try:                                # nothing was taken off: the file in the download directory is the original
                os.remove(kept)
            except OSError:
                pass
        if result is None:
            return
        if result["changed"]:
            self.log(f"🧹 去水印: 广告 {result['advertisement']} 页, 署名 {result['name']} 页, 斜排署名 {result['diagonal']} 页, "
                    f"文字层 {result['wording']} 页" + (f"; {result['unreadable']} 页读不了没动" if result.get("unreadable") else ""))
        elif result.get("unreadable"):
            logger.warning(f"去水印: {result['unreadable']} 页读不了没动，文件像是没下完 {os.path.basename(path)}")

    def _rewritten(self, path: str, listed: int) -> Optional[int]:
        """The size the file has on disk when it is no longer the size it was listed
        at, for the record to know it by; None when they agree."""
        on_disk = os.path.getsize(path) if os.path.isfile(path) else listed
        return None if on_disk == listed else on_disk

    def _fail(self, reason: str) -> str:
        logger.warning(f"下载失败: {reason}")
        return reason

    # ---------- Topic-attachment download (topic_files; most research reports come from here) ----------
    def download_topic_files(self, max_files: int = 1) -> Dict[str, int]:
        """Download topic attachments (topic_files table); enforced pacing and per-batch file cap."""
        path_manager = PathManager()
        topics_db_path = path_manager.get_topics_db_path(self.group_id)
        topics_db = TopicsDatabase(topics_db_path)

        # Download URL: prefer the locally stored download_url; otherwise
        # fetch it from the API later
        # Over-fetch so the quota is not eaten by Chinese-translated copies
        # (same rationale as in download_pending)
        files = topics_db.get_topic_files(limit=max_files * 3, status="pending")

        # Skip Chinese-translated copies (keep the English originals)
        skipped = 0
        for row in files[:]:
            if is_chinese_translated(row.get('name') or ''):
                topics_db.update_topic_file_status(row['file_id'], 'skipped')
                files.remove(row)
                skipped += 1
        if skipped:
            self.log(f"⏭️ 跳过中文版: {skipped} 个")
        topics_db.commit()
        files = files[:max_files]

        stats = {'total': len(files), 'success': 0, 'failed': 0}
        self.log(f"📥 下载话题附件 (本批次 {len(files)} 个)")

        for row in files:
            if self.is_stopped():
                break

            file_id = row['file_id']
            name = row.get('name') or f"file_{file_id}"
            self.log(f"📥 话题附件: {name}")

            file_path = os.path.join(self.download_dir, sanitize_filename(name))
            if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
                topics_db.update_topic_file_status(file_id, 'completed', file_path)
                stats['success'] += 1
                continue

            if self.download_topic_file(file_id, row, file_path):
                topics_db.update_topic_file_status(file_id, 'completed', file_path)
                stats['success'] += 1
            else:
                topics_db.update_topic_file_status(file_id, 'failed')
                stats['failed'] += 1

            topics_db.commit()
            self._long_delay()

        return stats

    def download_topic_file(self, file_id: int, row: Dict, file_path: str) -> bool:
        """Download a single topic attachment, reusing the small-file download logic."""
        url = row.get('download_url')
        if not url:
            self.log(f"   ❌ 无下载地址: file_id={file_id}")
            return False

        try:
            resp = self.session.get(url, timeout=300, stream=True)
            if resp.status_code != 200:
                self.log(f"   ❌ 下载失败: HTTP {resp.status_code}")
                return False

            with open(file_path, 'wb') as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                    if self.is_stopped():
                        break

            self.log(f"   ✅ 下载完成: {os.path.basename(file_path)}")
            self.download_count += 1
            self._clean(file_path)
            return True
        except Exception as e:
            self.log(f"   ❌ 下载异常: {e}")
            if os.path.exists(file_path):
                os.remove(file_path)
            return False

    def fetch_file_list(self, count: int = 20, index: str = None,
                       sort: str = "by_create_time") -> Optional[Dict]:
        """Fetch the file list."""
        if pause_state():                    # nothing is asked while the account is refused
            return None
        url = f"{self.base_url}/v2/groups/{self.group_id}/files"
        params = {"count": str(count), "sort": sort}
        if index:
            params["index"] = index

        self.log(f"🌐 获取文件列表: count={count}, sort={sort}")

        for retry in range(3):
            try:
                headers = self.anti_detect.get_headers()
                resp = self.session.get(url, headers=headers, params=params, timeout=30)

                if resp.status_code == 200:
                    data = resp.json()
                    if data.get('succeeded'):
                        return data
                    self.log(f"⚠️ API返回失败: {data.get('error')}")
                    return None            # the API has answered: asking again at once changes nothing
                self.log(f"⚠️ HTTP {resp.status_code}")
                if pause_state() or resp.status_code < 500:
                    return None            # refused for now, or not the server's to recover from at once
            except Exception as e:
                self.log(f"⚠️ 请求异常: {e}")
                if pause_state():
                    return None
            time.sleep(2 * (retry + 1))

        return None

    def get_download_url(self, file_id: int) -> Optional[str]:
        """Fetch the download URL. An answer from the API is final for this file and is
        not asked for again at once; only a failed connection or server is. 内部错误
        is remembered as saying nothing about the file, see INNER_ERROR."""
        if pause_state():
            return None
        url = f"{self.base_url}/v2/files/{file_id}/download_url"

        failure, self.last_refusal, self.transient = "接口未返回下载地址", None, False
        for retry in range(3):
            try:
                headers = self.anti_detect.get_headers()
                resp = self.session.get(url, headers=headers, timeout=30)

                if resp.status_code == 200:
                    data = resp.json()
                    if data.get('succeeded'):
                        return data.get('resp_data', {}).get('download_url')
                    failure = f"接口返回 {data.get('error')}"
                    self.transient = data.get('error') == INNER_ERROR
                else:
                    failure = f"HTTP {resp.status_code}"
                if resp.status_code < 500:
                    self.last_refusal = failure      # the API would not give an address
                    break
            except Exception as e:
                self.log(f"⚠️ 获取下载链接失败: {e}")
                failure = type(e).__name__
                if pause_state():
                    break
            time.sleep(2 * (retry + 1))

        logger.warning(f"获取下载链接失败 file_id={file_id}: {failure}")
        return None

    def download_file(self, file_info: Dict) -> Optional[str]:
        """Download a single file. Returns None on success, otherwise the failure reason."""
        self.transient = False
        file_data = file_info.get('file', {})
        file_id = file_data.get('file_id') or file_data.get('id')
        file_name = file_data.get('name', 'unknown')
        file_size = file_data.get('size', 0)

        from core.observability import task_progress
        task_progress(f"正在下载：{file_name}（{file_size / 1024:.0f} KB）")
        self.log(f"📥 下载: {file_name} ({file_size/1024:.1f}KB)")

        if self.is_stopped():
            return self._fail(f"file_id={file_id} 下载被中止")

        file_path = self._local_path(file_id, file_name, file_size)

        # Skip if already downloaded
        if os.path.exists(file_path):
            if self._as_listed(file_path) == file_size:
                self.log(f"   ✅ 文件已存在且完整，跳过")
                return None

        # Fetch the download URL
        download_url = self.get_download_url(file_id)
        if not download_url:
            self.log(f"   ❌ 无法获取下载链接")
            return self._fail(f"file_id={file_id} {file_name[:60]} 无法获取下载链接"
                              + (f": {self.last_refusal}" if self.last_refusal else ""))

        try:
            # Streamed download
            resp = self.session.get(download_url, timeout=300, stream=True)
            if resp.status_code != 200:
                self.log(f"   ❌ 下载失败: HTTP {resp.status_code}")
                return self._fail(f"file_id={file_id} {file_name[:60]} HTTP {resp.status_code}")

            with open(file_path, 'wb') as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                    if self.is_stopped():
                        break

            # Verify size
            actual_size = os.path.getsize(file_path)
            if file_size > 0 and actual_size != file_size:
                self.log(f"   ⚠️ 大小不匹配: 预期{file_size}, 实际{actual_size}")

            self.log(f"   ✅ 下载完成: {os.path.basename(file_path)}")
            self.download_count += 1

            # Enforced long sleep (after every download)
            self._long_delay()

            return None

        except Exception as e:
            self.log(f"   ❌ 下载异常: {e}")
            if os.path.exists(file_path):
                os.remove(file_path)
            return self._fail(f"file_id={file_id} {file_name[:60]} {type(e).__name__}: {e}")

    def _long_delay(self):
        """Enforced long sleep."""
        delay = random.uniform(self.long_sleep_min, self.long_sleep_max)
        from core.observability import task_progress
        task_progress(f"下载完成，反检测等待 {delay:.0f} 秒")
        self.log(f"🛌 长休眠: {delay:.0f}秒")
        self._sleep(delay)
        self.log(f"😴 休眠结束")

    def collect_files(self, max_pages: int = 100, walk: Optional[Dict] = None) -> Dict[str, int | str]:
        """Collect the file list into the database, newest first.

        The pages stop on the first whose oldest file is not newer than ``walk["frontier"]``
        — the newest file in the database when the walk begins, so the list is read back
        to the files listed before and no further — or after ``max_pages``. ``walk`` is
        then where the next call continues, and ``done`` says whether it has got there."""
        walk = dict(walk) if walk else {"frontier": self.db.get_time_range().get("newest"),
                                        "index": None, "first": None, "fails": 0}
        self.log(f"📊 开始收集文件列表...")
        stats = {'total': 0, 'new': 0, 'unknown': 0, 'walk': walk, 'done': False}

        for page in range(1, max_pages + 1):
            if self.is_stopped():
                break

            self.log(f"\n📄 收集第{page}页...")

            data = self.fetch_file_list(count=20, index=walk.get("index"))
            if not data:
                stats['error'] = '文件清单请求失败'
                walk["fails"] += 1
                if walk["fails"] >= 3 and walk.get("index") is not None:
                    # The place the list stopped may no longer be readable: read from the
                    # newest page again. Sent back twice without getting through, the walk
                    # is given up rather than asked for over and over; what lies behind it
                    # is put on record.
                    walk["restarts"] = walk.get("restarts", 0) + 1
                    walk["index"], walk["first"], walk["fails"] = None, None, 0
                    if walk["restarts"] >= 2:
                        logger.error(f"文件清单两次从头重读仍翻不过去, 回补中止: {walk.get('frontier')} 之前还有未列出的文件")
                        stats.update(error='文件清单无法翻页, 回补中止', done=True, unfilled=walk.get("frontier"))
                elif walk["fails"] >= 3:
                    walk["fails"] = 0      # already failing from the newest page: a round at a time
                break

            listed = data.get('resp_data', {}).get('files', [])
            if not listed:
                self.log("📭 无更多文件")
                stats['done'] = True
                break

            unknown, oldest = 0, ''
            for file_info in listed:
                file_data = file_info.get('file', {})
                topic_data = file_info.get('topic', {})

                unknown += self.db.add_file(
                    file_id=file_data.get('file_id') or file_data.get('id'),
                    topic_id=topic_data.get('topic_id'),
                    name=file_data.get('name', ''),
                    size=file_data.get('size', 0),
                    file_hash=file_data.get('hash', ''),
                    download_count=file_data.get('download_count', 0),
                    create_time=file_data.get('create_time', '')
                )
                oldest = file_data.get('create_time') or oldest

            self.db.commit()
            stats['total'] += len(listed)
            stats['unknown'] += unknown
            stats['new'] = self.db.count_by_status("pending")

            self.log(f"   ✅ 本页{len(listed)}个，首次见到{unknown}个，累计待下载{stats['new']}")

            index = data.get('resp_data', {}).get('index')
            first = listed[0].get('file', {}).get('file_id') or listed[0].get('file', {}).get('id')
            if reaches(oldest, walk.get("frontier")):
                stats['done'] = True          # back at the files listed before
                break
            if not index or (first and first == walk.get("first")):
                logger.warning(f"文件清单无法继续翻页, 已翻到 {oldest}")
                stats['done'] = True          # nothing further can be read
                break

            walk.update(index=index, first=first, fails=0)
            time.sleep(random.uniform(2, 5))

        self.log(f"\n🎉 收集完成: 共{stats['total']}个，待下载{stats['new']}" + ("" if stats['done'] else "，清单尚未追上已入库的文件"))
        return stats

    def download_pending(self, max_files: int = 1) -> Dict[str, int]:
        """Download pending files."""
        max_files = max(1, min(max_files, 20))  # hard cap of 20 per run, guard against misuse

        self.log(f"📥 开始下载文件 (限制{max_files}个)")

        # Over-fetch 3x then filter: the batch quota may be eaten by
        # Chinese-translated copies (leaving too few after filtering) —
        # otherwise "limit=1 lands on a translated copy -> empty batch ->
        # the caller's loop misreads 'no pending files' and exits the round"
        files = self.db.get_pending_files(limit=max_files * 3, order_by='create_time DESC',
                                          since=self.download_since, day=_today())

        # Skip Chinese-translated copies (keep the English originals):
        # mark skipped as a terminal state so they never re-enter pending
        skipped = []
        for file_row in files[:]:
            if is_chinese_translated(file_row[1]):
                self.db.update_status(file_row[0], 'skipped')
                files.remove(file_row)
                skipped.append(file_row[1])
        if skipped:
            self.db.commit()
            for name in skipped[:3]:
                self.log(f"⏭️ 跳过中文版: {name}")
            if len(skipped) > 3:
                self.log(f"⏭️ …共跳过中文版 {len(skipped)} 个")
        files = files[:max_files]

        return self._download_rows(files)

    def download_retry(self, limit: int = 3) -> Dict[str, int]:
        """Download failed files whose retry is due."""
        return self._download_rows(self.db.get_retry_files(limit=limit, since=self.download_since))

    def requeue_replaced(self) -> int:
        """Fail the completed records whose file was replaced by a same-name
        download, so the retry downloads them again under their own name."""
        replaced = [
            row["file_id"] for row in self.db.get_completed_files(limit=-1)
            if row["size"] and os.path.isfile(row["local_path"])
            and os.path.basename(row["local_path"]) == sanitize_filename(row["name"] or "")
            and self._as_listed(row["local_path"]) != row["size"]
        ]
        for file_id in replaced:
            self.db.update_status(file_id, 'failed', error="文件被同名下载替换，重新下载")
        if replaced:
            logger.info(f"重新下载被同名文件覆盖的记录: {len(replaced)} 个")
        return len(replaced)

    def _download_rows(self, files) -> Dict[str, int]:
        """Download the selected rows and record each outcome."""
        if pause_state():                    # a pause is not a failure of the file
            self.log("⏸ 星球请求已暂停, 本轮不下载")
            return {'total': 0, 'success': 0, 'failed': 0, 'paused': True}
        if not files:
            self.log("📭 无待下载文件")
            return {'total': 0, 'success': 0, 'failed': 0}

        stats = {'total': len(files), 'success': 0, 'failed': 0}

        for file_row in files:
            if self.is_stopped():
                break

            file_id, name, size, download_count, create_time = file_row

            file_info = {
                'file': {
                    'id': file_id,
                    'name': name,
                    'size': size,
                    'download_count': download_count
                }
            }

            reason = self.download_file(file_info)

            if reason is None:
                stats['success'] += 1
                path = self._local_path(file_id, name, size)
                self._clean(path)
                self.db.update_status(file_id, 'completed', path, local_size=self._rewritten(path, size))
            else:
                stats['failed'] += 1
                if self.last_refusal:
                    stats['refused'] = stats.get('refused', 0) + 1
                if self.transient and self.db.set_ask_again(file_id, _today(), reason, ASKS_AGAIN_A_DAY):
                    self.log(f"   🔁 下一轮再问一次 (当天至多 {ASKS_AGAIN_A_DAY} 次)")
                else:
                    self.db.update_status(file_id, 'failed', error=reason)

            self.db.commit()

        self.log(f"\n🏁 下载完成: 成功{stats['success']}, 失败{stats['failed']}")
        return stats

    def close(self):
        """Release resources."""
        self.db.close()
