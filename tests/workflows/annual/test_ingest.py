"""File-only fixtures for annual report ingestion."""

from hashlib import sha256
import json
import os

import pytest

from storage.repositories import annual as repository
from workflows.annual import ingest


@pytest.fixture
def product(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "load_stock_meta", lambda ts_code: {"announcements": {}})
    monkeypatch.setattr(repository, "list_period_announcements", lambda *period: [])
    path = tmp_path / "output/cninfo/md/688008.SH/2025_ndbg_items.json"
    path.parent.mkdir(parents=True)

    def write(**payload):
        data = {"ts_code": "688008.SH", "report_year": 2025, "category": "ndbg", **payload}
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    return write


def test_canonical_json_sorts_keys_and_keeps_arrays():
    assert ingest.canonical_json({"乙": ["", "原文"], "a": {"b": 2, "a": 1}}) == (
        '{"a":{"a":1,"b":2},"乙":["","原文"]}'.encode()
    )


def test_anchors_stable_under_reordering_and_distinguish_duplicates(product, tmp_path):
    a = {"title": "经营讨论", "text": "正文", "tables": [{"header": ["甲", ""], "rows": [["", "1"]]}]}
    b = {"title": "经营讨论", "text": "另一个小节", "tables": []}

    def prepare(subs):
        path = product(sections={"mdna": {"title": "管理层讨论与分析", "subsections": subs}})
        _, snapshot, rows = ingest.prepare_file(path, tmp_path)
        assert snapshot["items_sha256"] == sha256(path.read_bytes()).hexdigest()
        assert snapshot["items_path"] == "output/cninfo/md/688008.SH/2025_ndbg_items.json"
        return rows

    original = prepare([a, b, a])
    reordered = prepare([a, a, b])
    changed = prepare([a, {**b, "text": "改写正文"}, a])
    assert [s["sub_idx"] for s in original] == [1, 2, 3]
    assert [s["section_id"] for s in reordered] == [original[i]["section_id"] for i in (0, 2, 1)]
    assert changed[1]["section_id"] != original[1]["section_id"]
    assert original[0]["content_sha256"] == original[2]["content_sha256"]
    assert original[0]["section_id"] != original[2]["section_id"]
    for row, occurrence in zip([original[0], original[2]], [1, 2]):
        digest = sha256('["经营讨论","正文",[{"header":["甲",""],"rows":[["","1"]]}]]'.encode()).hexdigest()
        anchor_input = f'["annual-section-v1","688008.SH",2025,"ndbg","legacy","mdna","{digest}",{occurrence}]'
        assert row["section_id"] == sha256(anchor_input.encode()).hexdigest()[:16]


@pytest.mark.parametrize("payload", [
    {"ts_code": "688981.SH"}, {"report_year": 2024}, {"report_year": "2025"}, {"category": "bndbg"},
])
def test_identity_mismatch_fails(product, tmp_path, payload):
    with pytest.raises(ValueError, match="JSON 身份"):
        ingest.prepare_file(product(**payload), tmp_path)


@pytest.mark.parametrize(("ids", "expected_source"), [
    ([], "legacy"), (["123"], "aid:123"), (["99", "123"], "aid:123"),
    (["finalpage/doc.pdf"], "legacy"),
])
def test_announcement_uses_full_matches_with_ids(product, tmp_path, monkeypatch, ids, expected_source):
    entry = {"report_year": 2025, "category": "ndbg", "title": "2025年年度报告",
             "announce_date": "2026-04-01", "adjunct_url": "finalpage/doc.pdf"}
    entries = {aid: entry for aid in ids}
    entries.update({"summary": {**entry, "title": "2025年年度报告摘要"},
                    "earlier": {**entry, "report_year": 2024},
                    "interim": {**entry, "category": "bndbg", "title": "2025年半年度报告"}})
    monkeypatch.setattr(ingest, "load_stock_meta", lambda ts_code: {"announcements": entries})
    logged = []
    monkeypatch.setattr(ingest.logger, "info", lambda message, *args: logged.append(message % args))
    doc, _, _ = ingest.prepare_file(product(), tmp_path)
    assert doc["source_key"] == expected_source
    assert doc["is_latest"] == (expected_source != "legacy")
    if expected_source == "legacy":
        assert doc["announcement_id"] is None and doc["edition"] == "unknown"
    else:
        assert doc["announcement_id"] == "123"
        assert doc["edition"] == "original" and doc["announce_date"] == "2026-04-01"
    if len(ids) > 1:
        assert "最大公告 ID 123" in logged[0]
    else:
        assert not logged


@pytest.mark.parametrize("source", ["meta", "db", "legacy"])
def test_attribution_tries_meta_then_db_and_prefers_a_share(product, tmp_path, monkeypatch, source):
    a_share = {"title": "2025年年度报告", "announce_date": "2026-03-28"}
    hk = {"title": "H股公告-2025年年度报告", "announce_date": "2026-04-09"}
    summary = {"title": "2025年年度报告摘要", "announce_date": "2026-04-09"}
    meta = {"report_year": 2025, "category": "ndbg"}
    entries = {"999": {**meta, **summary}}
    if source == "meta":
        entries.update({"101": {**meta, **a_share}, "102": {**meta, **hk}})
    monkeypatch.setattr(ingest, "load_stock_meta", lambda code: {"announcements": entries})
    queries = []

    def historical(*period):
        queries.append(period)
        if source == "db":
            return [dict(hk, announcement_id=202), dict(a_share, announcement_id=201)]
        # Different full titles at the same date are ambiguous in the historical table.
        return [dict(summary, announcement_id=203), dict(a_share, announcement_id=201),
                dict(a_share, title="公司2025年年度报告全文", announcement_id=204)]

    monkeypatch.setattr(repository, "list_period_announcements", historical)
    doc, _, _ = ingest.prepare_file(product(), tmp_path)
    expected_key = {"meta": "aid:101", "db": "aid:201", "legacy": "legacy"}
    assert doc["source_key"] == expected_key[source]
    assert queries == ([] if source == "meta" else [("688008.SH", 2025, "ndbg")])
    if source != "legacy":
        assert doc["attribution_source"] == source
        assert doc["title"] == a_share["title"] and doc["announce_date"] == a_share["announce_date"]


def test_existing_hk_product_waits_for_a_share_redownload_and_reparse(product, tmp_path, monkeypatch):
    meta = {"report_year": 2025, "category": "ndbg"}
    a_share = dict(meta, title="中国银行股份有限公司2025年年度报告")
    hk = dict(meta, title="H股公告-2025年年度报告", download_status="done",
              downloaded_at="2026-04-01T08:00:00")
    entries = {"101": a_share, "102": hk}
    monkeypatch.setattr(ingest, "load_stock_meta", lambda code: {"announcements": entries})
    path = product()
    assert ingest.prepare_file(path, tmp_path)[0]["source_key"] == "legacy"
    a_share.update(download_status="done", downloaded_at="2026-04-02T08:00:00")
    os.utime(path, (1_700_000_000, 1_700_000_000))
    assert ingest.prepare_file(path, tmp_path)[0]["source_key"] == "legacy"
    os.utime(path, (1_800_000_000, 1_800_000_000))
    assert ingest.prepare_file(path, tmp_path)[0]["source_key"] == "aid:101"


def test_check_status_and_snapshot_fields(product, tmp_path):
    assert ingest.prepare_file(product(sections={"mdna": {"subsections": []}}), tmp_path)[1][
        "check_status"] == "empty"

    item = {"title": "指标", "tables": [{"header": [""], "rows": [["甲"], ["乙"], ["合计"]]}]}
    path = product(items={"kpi3y": item})
    _, snapshot, rows = ingest.prepare_file(path, tmp_path)
    assert snapshot["check_status"] == "partial" and "mdna" in snapshot["check_fails"]
    assert rows[0]["sub_idx"] == 0 and rows[0]["section_key"] == "kpi3y"
    assert snapshot["parser_version"] is None

    path = product(
        parser_version="1", repairs={"matters": {"ok": True}},
        items={"kpi3y": item, "nonrecurring": item},
        sections={
            "mdna": {"title": "管理层讨论", "subsections": [{"title": "经营讨论"}]},
            "governance": {"subsections": [{"title": "员工情况"}]},
            "matters": {"subsections": [{"title": "募集资金"}]},
            "shareholders": {"subsections": [{"title": "(节首前文)", "text": "股东总数"}]},
        },
    )
    _, snapshot, rows = ingest.prepare_file(path, tmp_path)
    assert snapshot["check_status"] == "pass" and snapshot["check_fails"] == {}
    assert snapshot["repairs"] == {"matters": {"ok": True}}
    assert snapshot["section_titles"]["mdna"] == "管理层讨论"
    assert snapshot["parser_version"] == "1" and len(rows) == 6


def test_batch_isolates_file_failures_and_dry_run_does_not_save(product, tmp_path, monkeypatch):
    path = product()
    invalid = path.with_name("2025_bndbg_items.json")
    invalid.write_bytes(path.read_bytes())

    calls = []

    def save(doc, snapshot, sections):
        assert doc["source_key"] == "legacy" and snapshot["check_status"] == "empty" and not sections
        calls.append(snapshot)
        return repository.SnapshotResult("inserted")

    monkeypatch.setattr("storage.repositories.annual.save_snapshot", save)
    assert ingest.ingest_files([invalid, path], tmp_path, dry_run=True) == {
        "failed": 1, "prepared": 1, "legacy": 1,
    }
    assert calls == []
    assert ingest.ingest_files([invalid, path], tmp_path) == {
        "failed": 1, "inserted": 1, "legacy": 1, "retired_legacy": 0, "legacy_kept": 0,
    }
    assert len(calls) == 1


def test_batch_reports_sources_and_legacy_retirement(product, tmp_path, monkeypatch):
    one = product()
    two = one.with_name("2026_bndbg_items.json")
    two.write_text(json.dumps({"ts_code": "688008.SH", "report_year": 2026, "category": "bndbg"}),
                   encoding="utf-8")
    entries = {"101": {"report_year": 2025, "category": "ndbg", "title": "2025年年度报告"}}
    queries = []

    def historical(*period):
        queries.append(period)
        return [{"announcement_id": "202", "title": "2026年半年度报告"}]

    def save(doc, snapshot, sections):
        if doc["source_key"] == "aid:101":
            return repository.SnapshotResult("inserted", retired_legacy=1)
        assert doc["source_key"] == "aid:202"
        return repository.SnapshotResult("unchanged", legacy_kept=1)

    monkeypatch.setattr(ingest, "load_stock_meta", lambda code: {"announcements": entries})
    monkeypatch.setattr(repository, "list_period_announcements", historical)
    monkeypatch.setattr(repository, "save_snapshot", save)
    assert ingest.ingest_files([one, two], tmp_path, dry_run=True) == {
        "prepared": 2, "source_meta": 1, "legacy": 1,
    }
    assert not queries
    assert ingest.ingest_files([one, two], tmp_path) == {
        "inserted": 1, "unchanged": 1, "source_meta": 1, "source_db": 1,
        "retired_legacy": 1, "legacy_kept": 1,
    }
    assert queries == [("688008.SH", 2026, "bndbg")]
