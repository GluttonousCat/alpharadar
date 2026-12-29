"""workflows/reports/clean_files: a run reads only and says what would change; with --apply
the files are rewritten, their originals kept when asked, and the download records told."""
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest

from storage.sqlite.files import FilesDatabase
from tools.zsxq import overlays
from workflows.reports import clean_files

fitz = pytest.importorskip("fitz")


def _marked_pdf(path, *, marks=True) -> int:
    """A one-page scan with the advertisement burnt into it; returns the size written."""
    source = fitz.open()
    page = source.new_page(width=612, height=792)
    page.insert_text((60, 300), "Body of the report", fontsize=12)
    if marks:
        page.draw_rect(fitz.Rect(252, 20, 355, 32), color=None, fill=(1, 0.9, 0))
        page.insert_text((254, 16), "PROMO", fontsize=10)
    image = page.get_pixmap(dpi=150)
    target = fitz.open()
    target.new_page(width=612, height=792).insert_image(target[0].rect, pixmap=image)
    target.save(str(path))
    source.close(), target.close()
    return os.path.getsize(path)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(clean_files, "get_config", lambda: SimpleNamespace(zsxq_group_id="1"))
    monkeypatch.setattr(clean_files.PathManager, "get_files_db_path", lambda self, group: str(tmp_path / "files.db"))
    monkeypatch.setattr(clean_files.PathManager, "get_group_dir", lambda self, group: str(tmp_path / "group"))
    marked, plain = tmp_path / "marked.pdf", tmp_path / "plain.pdf"
    sizes = [_marked_pdf(marked), _marked_pdf(plain, marks=False)]
    db = FilesDatabase(str(tmp_path / "files.db"))
    for number, (path, size) in enumerate(((marked, sizes[0]), (plain, sizes[1])), 1):
        db.add_file(number, None, path.name, size)
        db.commit()
        db.update_status(number, "completed", str(path))
    db.commit()
    db.conn.close()
    rows = [{"report_id": 11, "file_path": str(marked)}, {"report_id": 12, "file_path": str(plain)},
            {"report_id": 13, "file_path": str(tmp_path / "moved-away.pdf")}, {"report_id": 10, "file_path": str(marked)}]
    monkeypatch.setattr(clean_files.report_analysis, "pdf_files", lambda: rows)
    noted = []
    monkeypatch.setattr(clean_files.report_parse, "note_file_sizes", lambda sizes: noted.extend(sizes) or len(sizes))
    out = SimpleNamespace(marked=marked, plain=plain, sizes=sizes, backup=tmp_path / "backup", noted=noted, off=set())
    # What the parses are read back to hold: the file as it is, less for a report a parse
    # of which was under way wrote the size it began with (``off``).
    monkeypatch.setattr(clean_files.report_parse, "file_sizes",
                        lambda ids: {n: os.path.getsize(marked) - (n in out.off) for n in ids})
    return out


def _record(path):
    db = FilesDatabase(str(path).replace("marked.pdf", "files.db").replace("plain.pdf", "files.db"))
    try:
        return [db.get_file_by_id(number) for number in (1, 2)]
    finally:
        db.conn.close()


def test_a_run_without_apply_reads_only_and_says_what_would_change(store, capsys):
    before = store.marked.read_bytes()
    assert clean_files.main(["--workers", "1"]) == 0
    out = capsys.readouterr().out
    assert "待检查文件 2 个，只读预演" in out and "广告 1 页" in out and "会改写的文件 1 个，无需改动 1 个" in out
    assert store.marked.read_bytes() == before and store.noted == []
    report = json.loads((store.backup.parent / "group" / "cleaned_files.json").read_text(encoding="utf-8"))
    # The marked file sits under reports 11 and 10: it is one file, and goes round once.
    assert [(r["report_id"], r["changed"], r["records"]) for r in report] == [(11, 1, [1]), (12, 0, [2])]
    assert report[0]["reports"] == [11, 10]
    assert [job["reports"] for job in clean_files.targets([10])] == [[11, 10]]      # asked for either, the file comes


def test_apply_rewrites_what_carries_marks_keeps_the_original_and_tells_the_records(store, capsys):
    assert clean_files.main(["--apply", "--backup", str(store.backup), "--workers", "1"]) == 0
    assert "已改写 1 个文件，下载记录已知文件新大小 1 条，版面解析已知文件新大小 2 个" in capsys.readouterr().out
    marked, plain = _record(store.marked)
    assert os.path.getsize(store.marked) < store.sizes[0] and (marked["size"], marked["local_size"]) == (
        store.sizes[0], os.path.getsize(store.marked))
    # The parse made for the file is told its new size, for each report that holds the file:
    # the pages did not change, and are not read again.
    assert store.noted == [(os.path.getsize(store.marked), 11), (os.path.getsize(store.marked), 10)]
    assert os.path.getsize(store.plain) == store.sizes[1] and (plain["size"], plain["local_size"]) == (store.sizes[1], None)
    assert [p.name for p in store.backup.iterdir()] == ["11_marked.pdf"]
    assert clean_files.main(["--apply", "--workers", "1"]) == 0          # a second run finds nothing to do
    assert "会改写的文件 0 个，无需改动 2 个" in capsys.readouterr().out


def test_a_file_that_cannot_be_read_is_reported_and_does_not_stop_the_run(store, monkeypatch, capsys):
    store.plain.write_bytes(b"not a pdf")
    assert clean_files.main(["--workers", "1"]) == 1
    out = capsys.readouterr().out
    assert "读不了 1 个" in out and "#12" in out and "广告 1 页" in out


def test_a_parse_that_wrote_the_size_it_began_with_over_what_it_was_told_is_reported(store, capsys):
    """A report that was being parsed while its file was rewritten commits the size it began
    with after the run has told the new one. It is read once more next time; the run says so."""
    store.off.add(10)
    assert clean_files.main(["--apply", "--workers", "1"]) == 0
    out = capsys.readouterr().out
    assert "解析登记的大小仍与文件不一致 1 篇" in out and "#10" in out and "#11" not in out.split("不一致")[1]


def test_with_source_the_original_is_read_from_where_it_is_kept_and_left_as_it_is(store, capsys):
    """The originals sit in a directory of their own, under whichever report's number brought
    the file in. They are read from there and cleaned in memory, and only the result is
    written where the reports hold the file: at no moment does the file sit there half done."""
    store.backup.mkdir()
    kept = store.backup / "10_marked.pdf"                      # under the other report's number
    shutil.copy2(store.marked, kept)
    before = kept.read_bytes()
    assert clean_files.main(["--source", str(store.backup), "--workers", "1"]) == 0
    assert "从原件目录读入 1 个，其余 1 个目录里没有" in capsys.readouterr().out
    assert kept.read_bytes() == before and store.marked.read_bytes() == before and store.noted == []   # only read
    assert clean_files.main(["--apply", "--source", str(store.backup), "--workers", "1"]) == 0
    assert "已改写 1 个文件，下载记录已知文件新大小 1 条，版面解析已知文件新大小 2 个" in capsys.readouterr().out
    assert kept.read_bytes() == before                         # the original stays as it was
    assert store.noted == [(os.path.getsize(store.marked), 11), (os.path.getsize(store.marked), 10)]
    with fitz.open(str(store.marked)) as doc, fitz.open(str(kept)) as original:
        assert overlays.find_marks(overlays._render(doc[0])) == []
        assert overlays.find_marks(overlays._render(original[0]))                 # and still carries them, where it is kept


def test_an_original_kept_under_its_own_name_as_the_downloader_keeps_it_is_read_too(store, capsys):
    store.backup.mkdir()
    shutil.copy2(store.marked, store.backup / "marked.pdf")
    assert clean_files.main(["--source", str(store.backup), "--workers", "1"]) == 0
    assert "从原件目录读入 1 个，其余 1 个目录里没有" in capsys.readouterr().out


def test_a_stale_stored_path_is_found_by_name_and_a_file_nobody_s_path_names_is_taken_too(store, capsys):
    """The project directory was moved since some reports were registered: their stored
    paths are not files any more, but the files lie in the download directory under their
    names. And there are PDFs there that no stored path names at all. Both carry the marks
    like the rest, and go round with the rest; the latter under no report's number."""
    downloads = Path(clean_files.PathManager().get_group_dir("1")) / "downloads"
    downloads.mkdir(parents=True)
    stray, orphan = downloads / "stray.pdf", downloads / "orphan.pdf"
    _marked_pdf(stray), _marked_pdf(orphan)
    clean_files.report_analysis.pdf_files().append(
        {"report_id": 14, "file_path": str(downloads.parent / "before-the-move" / "downloads" / "stray.pdf")})
    assert [(job["report_id"], Path(job["path"]).name, job["reports"]) for job in clean_files.targets()] == [
        (11, "marked.pdf", [11, 10]), (12, "plain.pdf", [12]), (14, "stray.pdf", [14]), (0, "orphan.pdf", [])]
    assert clean_files.targets([14])[0]["path"] == str(stray)
    assert [Path(job["path"]).name for job in clean_files.targets([0, 12])] == ["plain.pdf", "orphan.pdf"]     # 0: those no report claims
    assert clean_files.main(["--apply", "--backup", str(store.backup), "--workers", "1"]) == 0
    assert "待检查文件 4 个" in capsys.readouterr().out
    assert sorted(entry.name for entry in store.backup.iterdir()) == ["0_orphan.pdf", "11_marked.pdf", "14_stray.pdf"]
    assert (os.path.getsize(stray), 14) in store.noted
