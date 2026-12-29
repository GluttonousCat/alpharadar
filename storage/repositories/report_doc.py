"""Structured document of a report and its numeric facts; short transactions, no model calls."""

import psycopg2.extras

from storage.pg import PgClient
from storage.schema.reports import ensure_report_parse_schema, ensure_report_structure_schema

_FACT_COLUMNS = ("report_id", "fact_type", "subject", "metric", "period", "value", "unit", "currency", "kind", "dims", "anchor")


def load_doc(report_id):
    """The structured document stored for a report, or None."""
    ensure_report_structure_schema()
    with PgClient(read_only=True) as pg:
        return pg.fetch_one(
            "SELECT report_id, schema_version, extractor, model, doc, stats, created_at "
            "FROM fin.report_doc WHERE report_id=%s",
            (report_id,),
        )


def save_doc(report_id, schema_version, extractor, model, doc, stats, facts):
    """Insert or replace the structured document of a report and make ``facts`` its numeric facts.

    Both are written in one transaction: a report never keeps the document without its facts,
    which a later run would take for a finished one and skip."""
    ensure_report_structure_schema()
    with PgClient() as pg:
        pg.execute(
            "INSERT INTO fin.report_doc (report_id, schema_version, extractor, model, doc, stats) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (report_id) DO UPDATE SET "
            "schema_version=EXCLUDED.schema_version, extractor=EXCLUDED.extractor, model=EXCLUDED.model, "
            "doc=EXCLUDED.doc, stats=EXCLUDED.stats, created_at=now()",
            (report_id, schema_version, extractor, model, psycopg2.extras.Json(doc), psycopg2.extras.Json(stats)),
        )
        pg.execute("DELETE FROM fin.report_fact WHERE report_id=%s", (report_id,))
        if facts:
            pg.executemany(
                f"INSERT INTO fin.report_fact ({', '.join(_FACT_COLUMNS)}) "
                f"VALUES ({', '.join(['%s'] * len(_FACT_COLUMNS))})",
                [tuple(psycopg2.extras.Json(fact.get(c)) if c == "dims" else fact.get(c) for c in _FACT_COLUMNS)
                 for fact in facts],
            )


def unstructured(before_id=None, limit=200, *, report_id=None, redo=False):
    """Page attachments for backfill, including document and parse metadata for batch redo."""
    ensure_report_structure_schema()
    parse_fields, parse_joins = "", ""
    if redo and report_id is None:
        ensure_report_parse_schema()
        parse_fields = (
            ", d.extractor, d.created_at AS doc_at, p.created_at AS parse_at, "
            "p.parser, p.version AS parse_version, p.file_size, p.missing, "
            "CASE WHEN jsonb_typeof(p.parse_json) = 'array' "
            "THEN p.page_count = jsonb_array_length(p.parse_json) END AS parse_complete"
        )
        parse_joins = (
            "LEFT JOIN fin.report_doc d ON d.report_id = r.report_id "
            "LEFT JOIN fin.report_parse p ON p.report_id = r.report_id "
        )
    unstructured_only = "" if redo else "AND NOT EXISTS (SELECT 1 FROM fin.report_doc d WHERE d.report_id = r.report_id) "
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT r.report_id, r.title, r.file_path" + parse_fields + " FROM fin.report_meta r " + parse_joins +
            "WHERE r.file_path IS NOT NULL " + unstructured_only +
            "AND COALESCE(r.source,'') NOT IN ('zsxq_topic','zsxq_topic_pdf_absent') "
            "AND (%s IS NULL OR r.report_id = %s) AND (%s IS NULL OR r.report_id < %s) "
            "ORDER BY r.report_id DESC LIMIT %s",
            (report_id, report_id, before_id, before_id, limit),
        )


def load_facts(report_id=None, subject=None, metric=None):
    """Facts of one report, or of one subject and metric across reports, newest report first."""
    ensure_report_structure_schema()
    where, params = [], []
    if report_id is not None:
        where.append("report_id=%s")
        params.append(report_id)
    if subject is not None:
        where.append("subject=%s")
        params.append(subject)
    if metric is not None:
        where.append("metric=%s")
        params.append(metric)
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT report_id, fact_type, subject, metric, period, value, unit, currency, kind, dims, anchor, created_at "
            "FROM fin.report_fact" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY report_id DESC",
            tuple(params),
        )


def docs_matching(marks):
    """Structured documents whose text matches ``marks``, oldest first."""
    ensure_report_structure_schema()
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT report_id, doc FROM fin.report_doc WHERE doc::text ~ %s ORDER BY report_id", (marks,))


def save_document(report_id, doc):
    """Replace the document of a report; its facts and the time it was read stay as they are."""
    ensure_report_structure_schema()
    with PgClient() as pg:
        return pg.execute("UPDATE fin.report_doc SET doc=%s WHERE report_id=%s",
                          (psycopg2.extras.Json(doc), report_id))


def metrics_matching(marks):
    """The names of metrics, as they were read into numeric facts, that match ``marks``:
    the report and the name, once each."""
    ensure_report_structure_schema()
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT DISTINCT report_id, dims->>'metric_raw' AS metric_raw FROM fin.report_fact "
            "WHERE dims->>'metric_raw' ~ %s ORDER BY report_id", (marks,))


def rename_metric(report_id, old, new):
    """Give every fact of a report that was read under ``old`` the name ``new`` instead;
    how many facts that were."""
    ensure_report_structure_schema()
    with PgClient() as pg:
        return pg.execute(
            "UPDATE fin.report_fact SET dims=jsonb_set(dims, '{metric_raw}', to_jsonb(%s::text)) "
            "WHERE report_id=%s AND dims->>'metric_raw'=%s", (new, report_id, old))
