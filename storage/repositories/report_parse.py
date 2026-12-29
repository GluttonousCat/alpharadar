"""Layout parse of a report file: short transactions, no model calls."""

import psycopg2.extras

from storage.pg import PgClient
from storage.schema.reports import ensure_report_parse_schema

PARSER = "doclayout-yolo-universal"


def load_parse(report_id):
    """The stored parse of a report file or None; parse_json is the list of its parsed pages."""
    ensure_report_parse_schema()
    with PgClient(read_only=True) as pg:
        return pg.fetch_one(
            "SELECT parser, version, file_size, page_count, parse_json, missing, stats, created_at "
            "FROM fin.report_parse WHERE report_id=%s",
            (report_id,),
        )


def save_parse(report_id, parser, version, file_size, page_count, pages, missing, *, stats=None):
    """Insert or replace the parsed pages and their vision usage in the same transaction."""
    ensure_report_parse_schema()
    with PgClient() as pg:
        return pg.execute(
            "INSERT INTO fin.report_parse (report_id, parser, version, file_size, page_count, parse_json, missing, stats) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (report_id) DO UPDATE SET "
            "parser=EXCLUDED.parser, version=EXCLUDED.version, file_size=EXCLUDED.file_size, "
            "page_count=EXCLUDED.page_count, parse_json=EXCLUDED.parse_json, missing=EXCLUDED.missing, stats=EXCLUDED.stats, "
            "created_at=now()",
            (report_id, parser, version, file_size, page_count, psycopg2.extras.Json(pages), missing,
             psycopg2.extras.Json(stats) if stats is not None else None),
        )


def parsed_reports(marks=None):
    """Reports with a stored parse, in order: all of them, or only those with a block whose
    text matches ``marks``."""
    ensure_report_parse_schema()
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT report_id FROM fin.report_parse p WHERE %s::text IS NULL OR EXISTS ("
            "SELECT 1 FROM jsonb_array_elements(p.parse_json) pg, "
            "jsonb_array_elements(pg->'blocks') b WHERE b->>'text' ~ %s) ORDER BY report_id",
            (marks, marks))


def replace_pages(report_id, pages):
    """Change the parsed pages of a report and nothing else: not the time it was parsed,
    so that the document read from them before is not taken for older than they are."""
    ensure_report_parse_schema()
    with PgClient() as pg:
        return pg.execute("UPDATE fin.report_parse SET parse_json=%s WHERE report_id=%s",
                          (psycopg2.extras.Json(pages), report_id))


def note_file_sizes(sizes):
    """Say that stored parses were made for files of these sizes, as (size, report) pairs:
    a file rewritten without its pages changing, as when a channel's marks were taken off
    it. Without this the parse is taken for stale and every page is read again."""
    if not sizes:
        return 0
    ensure_report_parse_schema()
    with PgClient() as pg:
        return pg.executemany("UPDATE fin.report_parse SET file_size=%s WHERE report_id=%s", list(sizes))


def file_sizes(report_ids):
    """The size of the file each of these reports' parse was made for, as ``{report: size}``.
    A report without a stored parse is left out."""
    if not report_ids:
        return {}
    ensure_report_parse_schema()
    with PgClient(read_only=True) as pg:
        return {row["report_id"]: row["file_size"] for row in pg.fetch_all(
            "SELECT report_id, file_size FROM fin.report_parse WHERE report_id = ANY(%s)", (list(report_ids),))}
