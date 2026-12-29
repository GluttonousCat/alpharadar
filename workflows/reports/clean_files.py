"""Take the forwarding channel's marks off the report PDFs already on disk. Nothing is
written unless ``--apply`` is given: a run only says what would change. With ``--source``
the files are read from where their originals are kept and only the cleaned result is
written where the reports hold them: the originals stay as they are, and nobody downloads
one half done.
"""

import argparse
import json
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from core.config import get_config
from core.logger import get_logger
from core.paths import PathManager
from storage.sqlite.files import FilesDatabase
from tools.finance import report_analysis, report_parse
from tools.zsxq.overlays import KINDS, clean_pdf

logger = get_logger(__name__)


def _key(path) -> str:
    return os.path.normcase(os.path.normpath(path))


def targets(report_ids=None, limit=None) -> list:
    """PDFs of reports that are on disk, newest first: the path, the reports the file
    belongs to, and the download records that hold it. A file goes round once whoever
    else's report it is: the same file sits under more than one report at times, and each
    of their parses has to learn the file's new size, or it is taken for another file and
    read again. The records have to learn it too, or they ask for it again.

    A report whose stored path is not one any more -- the project directory was moved or
    renamed since -- is taken where its file lies, in the download directory, by its name;
    and a PDF in the download directory that no report's stored path names is taken last:
    whoever's it is, it is there to be downloaded, and it carries the marks like the rest.
    Asked for by 0, they are the ones taken."""
    records = {}
    files_db = PathManager().get_files_db_path(str(get_config().zsxq_group_id))
    if os.path.exists(files_db):
        for row in FilesDatabase(files_db).get_completed_files(limit=-1):
            records.setdefault(_key(row["local_path"]), []).append(row["file_id"])
    downloads = Path(PathManager().get_group_dir(str(get_config().zsxq_group_id))) / "downloads"
    by_name = {file.name: str(file) for file in sorted(downloads.rglob("*.pdf"))} if downloads.is_dir() else {}
    wanted = set(report_ids or [])
    files = {}
    for row in report_analysis.pdf_files():
        path = row["file_path"] or ""
        if not path.lower().endswith(".pdf"):
            continue
        if not os.path.isfile(path):
            path = by_name.get(Path(path).name, path)
        files.setdefault(_key(path), {"path": path, "reports": []})["reports"].append(row["report_id"])
    for path in by_name.values():
        if _key(path) not in files:
            files[_key(path)] = {"path": path, "reports": []}
    jobs = []
    for path, reports in ((file["path"], file["reports"]) for file in files.values()):
        if wanted and not (wanted.intersection(reports) or (0 in wanted and not reports)):
            continue
        if Path(path).is_file():
            jobs.append({"report_id": reports[0] if reports else 0, "path": path,
                         "records": records.get(_key(path), []), "reports": reports})
            if limit and len(jobs) >= limit:
                break
    return jobs


def _kept(source, job) -> str:
    """Where ``source`` keeps the original of a file -- ``<report id>_<file name>``, as
    ``--backup`` writes it, under whichever of the reports that hold the file brought it
    in, under 0 where no report's stored path names it, or under its own name as the
    downloader keeps it --; the file itself where it keeps none."""
    name = Path(job["path"]).name
    for kept_name in (*(f"{report}_{name}" for report in job["reports"]), f"0_{name}", name):
        kept = os.path.join(source, kept_name)
        if os.path.isfile(kept):
            return kept
    return job["path"]


def _clean(job, apply=False, backup=None, source=None) -> dict:
    """One file: what its pages carry, and with ``apply`` the marks off. An original is
    copied to ``backup`` first and the copy dropped again when nothing was done. Given
    ``source``, the file is read from there and only the cleaned result written to the
    path the reports hold, in one step."""
    path = job["path"]
    origin = _kept(source, job) if source else path
    try:
        kept = None
        if apply and backup:
            os.makedirs(backup, exist_ok=True)
            kept = os.path.join(backup, f"{job['report_id']}_{Path(path).name}")
            shutil.copy2(origin, kept)
        result = clean_pdf(origin, apply=apply, target=path if origin != path else None)
        if apply and result["changed"]:
            result["size"] = os.path.getsize(path)
        elif kept:
            os.remove(kept)
        result["from_kept"] = origin != path
        return {**job, **result}
    except Exception as e:  # noqa: BLE001 one file that cannot be read does not stop the rest
        return {**job, "error": f"{type(e).__name__}: {e}"}


def main(argv=None):
    parser = argparse.ArgumentParser(description="去掉已下载研报 PDF 上的转发广告和署名，默认只读预演")
    parser.add_argument("--apply", action="store_true", help="改写文件；不给时只报告会改什么")
    parser.add_argument("--backup", help="改写前把原文件复制到该目录")
    parser.add_argument("--source", help="从该目录读原件（<研报编号>_<文件名>，与 --backup 的写法一致），清完替换下载目录里的文件；目录里的原件不动")
    parser.add_argument("--limit", type=int, help="最多处理的文件数，从最新的研报起")
    parser.add_argument("--report-id", type=int, action="append", help="只处理这些研报（可重复；0 表示没有研报认领的文件）")
    parser.add_argument("--workers", type=int, default=4, help="并行进程数（默认 4）")
    args = parser.parse_args(argv)
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("workers 与 limit 须为正整数")
    get_config()
    jobs = targets(args.report_id, args.limit)
    print(f"待检查文件 {len(jobs)} 个" + ("，改写文件" if args.apply else "，只读预演"))
    work = [(job, args.apply, args.backup, args.source) for job in jobs]
    if args.workers == 1 or len(jobs) < 2:
        results = [_clean(*item) for item in work]
    else:
        with ProcessPoolExecutor(args.workers) as pool:
            results = list(pool.map(_clean_one, work, chunksize=4))

    done = [r for r in results if not r.get("error")]
    totals = {key: sum(r[key] for r in done) for key in ("pages", "changed", *KINDS)}
    totals["unreadable"] = sum(r.get("unreadable", 0) for r in done)      # pages left as they were, their content not to be read
    print(f"文件 {len(results)} 个，页 {totals['pages']}：广告 {totals['advertisement']} 页，署名 {totals['name']} 页"
          f"（其中压在研报文字上 {totals['on_text']} 页），页面正中的斜排署名 {totals['diagonal']} 页，文字层措辞 {totals['wording']} 页，"
          f"转发工具追加 {totals['added']} 处，账号自制文档的卡片 {totals['brand']} 页、图表下的说明栏 {totals['band']} 张"
          + (f"，读不了没动的页 {totals['unreadable']}" if totals["unreadable"] else ""))
    print(f"会改写的文件 {sum(1 for r in done if r['changed'])} 个，无需改动 {sum(1 for r in done if not r['changed'])} 个，"
          f"读不了 {len(results) - len(done)} 个")
    if args.apply:
        changed = [r for r in done if "size" in r]
        files_db = PathManager().get_files_db_path(str(get_config().zsxq_group_id))
        store = FilesDatabase(files_db) if os.path.exists(files_db) else None
        told = 0
        for row in changed:
            if store and row["records"]:
                store.note_local_size(row["path"], row["size"])
                told += len(row["records"])
        # A parse is kept for the file it was made of. Told the file's new size it still
        # counts: the pages did not change, and none of them is read again for nothing.
        # Every report the file belongs to is told, not the one that brought it in.
        sizes = [(row["size"], report) for row in changed for report in row["reports"]]
        report_parse.note_file_sizes(sizes)
        print(f"已改写 {len(changed)} 个文件，下载记录已知文件新大小 {told} 条，版面解析已知文件新大小 {len(sizes)} 个")
        # Read back: a report that was being parsed while its file was rewritten commits the
        # size it began with over what it has just been told. Nothing is lost, it is read
        # once more the next time it comes up, but it is said.
        noted = report_parse.file_sizes([report for _, report in sizes])
        behind = [report for size, report in sizes if report in noted and noted[report] != size]
        if behind:
            print(f"解析登记的大小仍与文件不一致 {len(behind)} 篇（清理期间正在解析，随后写回了开工时的大小；下次会多读一遍）："
                  + "，".join(f"#{report}" for report in behind[:8]))

    report = Path(PathManager().get_group_dir(str(get_config().zsxq_group_id))) / "cleaned_files.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.source:
        print(f"从原件目录读入 {sum(1 for r in done if r['from_kept'])} 个，其余 {sum(1 for r in done if not r['from_kept'])} 个目录里没有，读的是下载目录里的文件")
    for row in [r for r in results if r.get("error")][:8]:
        print(f"读不了: #{row['report_id']} {row['error']}")
    print(f"明细: {report}")
    return 0 if len(done) == len(results) else 1


def _clean_one(item):
    return _clean(*item)


if __name__ == "__main__":
    raise SystemExit(main())
