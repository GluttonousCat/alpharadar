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
