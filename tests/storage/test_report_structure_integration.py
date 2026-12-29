"""Real-table round trips of the parse, document and fact stores (a temporary report row, removed after)."""
from datetime import datetime

import psycopg2
import pytest

pytestmark = pytest.mark.integration


def _temporary_report(pg) -> int:
    pg.execute("DELETE FROM fin.report_meta WHERE title = '__structure_test__'")     # a leftover of an interrupted run
    pg.execute("INSERT INTO fin.report_meta (title, file_name, source) VALUES ('__structure_test__', '__structure_test__.pdf', 'test')")
    return pg.fetch_one("SELECT report_id FROM fin.report_meta WHERE title = '__structure_test__'")["report_id"]


def test_parse_document_and_facts_round_trip_on_the_real_tables():
    from core.config import get_config

    get_config()
    from storage.pg import PgClient
    from storage.repositories import report_doc as documents, report_parse as parses

    page = {"page": 1, "width": 595.0, "height": 842.0,
            "blocks": [{"id": "p001b001", "kind": "title", "box": [40, 60, 300, 90], "score": 0.9, "text": "标题",
                        "source": "text_layer", "missing": False}]}
    fact = {"report_id": None, "fact_type": "financial", "subject": "1548.HK", "metric": "eps", "period": "FY2026E",
            "value": 0.08, "unit": None, "currency": "USD", "kind": "estimate", "dims": {"basis": "GAAP"}, "anchor": "p001b001"}
    with PgClient() as pg:
        report_id = _temporary_report(pg)
    fact["report_id"] = report_id
    try:
        parses.save_parse(report_id, parses.PARSER, 99, 10, 2, [page], 0)
        parses.save_parse(report_id, parses.PARSER, 99, 20, 2, [page, {**page, "page": 2}], 1)       # replaces, as a key allows
        stored = parses.load_parse(report_id)
        assert (stored["version"], stored["file_size"], len(stored["parse_json"]), stored["missing"]) == (99, 20, 2, 1)
        assert isinstance(stored["parse_json"], list) and isinstance(stored["created_at"], datetime)

        documents.save_doc(report_id, "test", "test", "test", {"a": 1}, {"calls": 0}, [])
        documents.save_doc(report_id, "test", "test", "test", {"a": 2}, {"calls": 1}, [fact])
        documents.save_doc(report_id, "test", "test", "test", {"a": 3}, {"calls": 1},
                           [{**fact, "period": "FY2027E"}, {**fact, "metric": "revenue"}])               # replaces both
        assert documents.load_doc(report_id)["doc"] == {"a": 3}
        assert not any(row["report_id"] == report_id for row in documents.unstructured())
        assert sorted((f["metric"], f["period"]) for f in documents.load_facts(report_id)) == [("eps", "FY2027E"), ("revenue", "FY2026E")]
        assert documents.load_facts(report_id, "1548.HK", "eps")[0]["dims"] == {"basis": "GAAP"}
        # A fact that cannot be stored takes the new document down with it: both or neither.
        with pytest.raises(psycopg2.errors.DataError):
            documents.save_doc(report_id, "test", "test", "test", {"a": 4}, {}, [{**fact, "value": "not a number"}])
        assert documents.load_doc(report_id)["doc"] == {"a": 3}
        assert len(documents.load_facts(report_id)) == 2
        # subject, period and unit take the text as printed, up to the extractor's 300 characters
        long = "人民币百万元（除每股数据外，另有说明除外）" * 14 + "人民币百万元"
        assert len(long) == 300
        documents.save_doc(report_id, "test", "test", "test", {"a": 3}, {}, [{**fact, "subject": long, "period": long, "unit": long}])
        kept = documents.load_facts(report_id, long)[0]
        assert (kept["subject"], kept["period"], kept["unit"]) == (long, long, long)
        documents.save_doc(report_id, "test", "test", "test", {"a": 3}, {}, [])
        assert documents.load_facts(report_id) == []
    finally:
        with PgClient() as pg:
            for table in ("fin.report_fact", "fin.report_doc", "fin.report_parse"):
                pg.execute(f"DELETE FROM {table} WHERE report_id=%s", (report_id,))
            pg.execute("DELETE FROM fin.report_meta WHERE report_id=%s", (report_id,))


def test_the_clean_up_finds_by_a_pattern_and_changes_text_without_changing_when_it_was_made():
    """Every store the clean-up of a forwarding channel's marks reads and writes, on the real
    tables. A page list, a body, an analysis, a document and the name a fact was read under
    change; the times they were made stay, and a document read before a parse is thereby
    not made older than it, and a parse is not made stale by its file's new size."""
    from core.config import get_config

    get_config()
    from storage.pg import PgClient
    from storage.repositories import report_analysis, report_doc as documents, report_parse as parses, report_text as texts

    mark = "__mark_test__"
    block = {"id": "p001b001", "kind": "title", "box": [40, 60, 300, 90], "score": 0.9, "text": "Title " + mark,
             "source": "text_layer", "missing": False}
    fact = {"report_id": None, "fact_type": "financial", "subject": "1548.HK", "metric": "eps", "period": "FY2026E",
            "value": 0.08, "unit": None, "currency": "USD", "kind": "estimate", "dims": {"metric_raw": "EPS " + mark}, "anchor": "p001b001"}
    with PgClient() as pg:
        report_id = _temporary_report(pg)
        pg.execute("UPDATE fin.report_meta SET content_text=%s, content_chars=%s, analysis_json=%s, org_name=%s, author=%s "
                   "WHERE report_id=%s", ("Body " + mark, 5, '{"quote": "q ' + mark + '"}', mark + " account", "analyst", report_id))
    fact["report_id"] = report_id
    try:
        parses.save_parse(report_id, parses.PARSER, 99, 10, 1, [{"page": 1, "blocks": [block]}], 0)
        documents.save_doc(report_id, "test", "test", "test", {"report": {"broker": "UBS"}}, {"calls": 0}, [fact])
        parsed_at, doc_at = parses.load_parse(report_id)["created_at"], documents.load_doc(report_id)["created_at"]

        assert [row["report_id"] for row in parses.parsed_reports(mark) if row["report_id"] == report_id] == [report_id]
        assert parses.replace_pages(report_id, [{"page": 1, "blocks": []}]) == 1
        stored = parses.load_parse(report_id)
        assert (stored["parse_json"], stored["created_at"], stored["file_size"]) == ([{"page": 1, "blocks": []}], parsed_at, 10)
        assert parses.note_file_sizes([(20, report_id)]) == 1 and parses.load_parse(report_id)["file_size"] == 20
        assert parses.note_file_sizes([]) == 0 and parses.file_sizes([report_id, 0]) == {report_id: 20}
        assert parses.file_sizes([]) == {}

        assert any(row["report_id"] == report_id for row in texts.bodies_matching(mark))
        assert texts.save_body(report_id, "Body") == 1
        assert texts.report_body(report_id)["content_text"] == "Body"
        assert not any(row["report_id"] == report_id for row in texts.bodies_matching(mark))

        assert texts.save_translation_again(report_id, "译文 " + mark) == 1          # the translation of the body, the same way
        assert [row["content_text_cn"] for row in texts.translations_matching(mark) if row["report_id"] == report_id] == ["译文 " + mark]
        assert texts.save_translation_again(report_id, "译文") == 1
        assert not any(row["report_id"] == report_id for row in texts.translations_matching(mark))
        assert texts.report_body(report_id)["content_text"] == "Body"                # the body is not touched by it

        rows = [row for row in report_analysis.analyses_matching(mark) if row["report_id"] == report_id]
        assert [(row["org_name"], row["author"], row["analysis_json"]) for row in rows] == [
            (mark + " account", "analyst", '{"quote": "q ' + mark + '"}')]
        assert report_analysis.save_analysis(report_id, '{"quote": "q"}', "", "analyst") == 1
        assert not any(row["report_id"] == report_id for row in report_analysis.analyses_matching(mark))

        assert not any(row["report_id"] == report_id for row in documents.docs_matching(mark))
        assert documents.save_document(report_id, {"report": {"broker": mark}}) == 1
        assert [row["report_id"] for row in documents.docs_matching(mark) if row["report_id"] == report_id] == [report_id]
        assert documents.load_doc(report_id)["created_at"] == doc_at
        assert documents.metrics_matching(mark) == [{"report_id": report_id, "metric_raw": "EPS " + mark}]
        assert documents.rename_metric(report_id, "EPS " + mark, "EPS") == 1
        assert documents.metrics_matching(mark) == [] and documents.load_facts(report_id)[0]["dims"]["metric_raw"] == "EPS"
    finally:
        with PgClient() as pg:
            for table in ("fin.report_fact", "fin.report_doc", "fin.report_parse"):
                pg.execute(f"DELETE FROM {table} WHERE report_id=%s", (report_id,))
            pg.execute("DELETE FROM fin.report_meta WHERE report_id=%s", (report_id,))
