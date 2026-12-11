"""Persistence and read-only queries for parsed annual and interim reports."""

from typing import NamedTuple

from psycopg2.errors import UndefinedTable
from psycopg2.extras import Json

from storage.pg import PgClient
from storage.schema.annual import ensure_annual_schema

_VERSION_ORDER = """
    d.is_latest DESC, (d.source_key = 'legacy'), d.announce_date DESC NULLS LAST, d.doc_id DESC
"""


class SnapshotResult(NamedTuple):
    status: str
    retired_legacy: int = 0
    legacy_kept: int = 0


def list_period_announcements(ts_code, year, category):
    """Read candidates from the historical CNINFO table when it is present."""
    try:
        with PgClient(read_only=True) as pg:
            return pg.fetch_all(
                """SELECT announcement_id, title, announce_date, adjunct_url
                   FROM fin.cninfo_announcement
                   WHERE ts_code = %s AND report_year = %s AND category = %s""",
                (ts_code, year, category),
            )
    except UndefinedTable:
        return []


def save_snapshot(doc, snapshot, sections) -> SnapshotResult:
    """Publish one file atomically, retaining the previously current snapshot."""
    ensure_annual_schema()
    period = (doc["ts_code"], doc["report_year"], doc["category"])
    source_key = doc["source_key"]
    with PgClient() as pg:
        lock_key = f"annual:{period[0]}:{period[1]}:{period[2]}"
        pg.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock_key,))
        if doc["is_latest"]:
            pg.execute(
                """UPDATE fin.annual_doc SET is_latest = false, updated_at = now()
                   WHERE ts_code = %s AND report_year = %s AND category = %s
                     AND is_latest AND source_key <> %s""",
                (*period, source_key),
            )
        document = pg.fetch_one(
            """INSERT INTO fin.annual_doc
                   (ts_code, report_year, category, source_key, announcement_id,
                    title, announce_date, edition, is_latest)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (ts_code, report_year, category, source_key) DO UPDATE SET
                   announcement_id = EXCLUDED.announcement_id, title = EXCLUDED.title,
                   announce_date = EXCLUDED.announce_date, edition = EXCLUDED.edition,
                   is_latest = EXCLUDED.is_latest, updated_at = now()
               RETURNING doc_id""",
            (*period, source_key, doc["announcement_id"], doc["title"], doc["announce_date"],
             doc["edition"], doc["is_latest"]),
        )
        doc_id = document["doc_id"]
        existing = pg.fetch_one(
            """SELECT parse_id, is_current FROM fin.annual_parse
               WHERE doc_id = %s AND items_sha256 = %s""",
            (doc_id, snapshot["items_sha256"]),
        )
        status = "unchanged" if existing and existing["is_current"] else _publish_snapshot(
            pg, doc_id, snapshot, sections, existing
        )
        if doc["announcement_id"] is None:
            return SnapshotResult(status)
        return _retire_legacy(pg, period, snapshot["items_sha256"], status)


def _publish_snapshot(pg, doc_id, snapshot, sections, existing):
    if existing:
        parse_id = existing["parse_id"]
        status = "reactivated"
    else:
        parse_id = _insert_snapshot(pg, doc_id, snapshot, sections)
        status = "inserted"

    previous = pg.fetch_one(
        """UPDATE fin.annual_parse SET is_current = false
           WHERE doc_id = %s AND is_current RETURNING parse_id""",
        (doc_id,),
    )
    pg.execute("UPDATE fin.annual_parse SET is_current = true WHERE parse_id = %s", (parse_id,))
    pg.execute(
        """DELETE FROM fin.annual_parse
           WHERE doc_id = %s AND parse_id <> %s AND parse_id IS DISTINCT FROM %s""",
        (doc_id, parse_id, previous["parse_id"] if previous else None),
    )
    return status


def _retire_legacy(pg, period, items_sha256, status):
    legacy = pg.fetch_one(
        """SELECT d.doc_id, p.items_sha256
           FROM fin.annual_doc d
           LEFT JOIN fin.annual_parse p ON p.doc_id = d.doc_id AND p.is_current
           WHERE d.ts_code = %s AND d.report_year = %s AND d.category = %s
             AND d.source_key = 'legacy'""",
        period,
    )
    if legacy is None:
        return SnapshotResult(status)
    if legacy["items_sha256"] != items_sha256:
        return SnapshotResult(status, legacy_kept=1)
    pg.execute("DELETE FROM fin.annual_doc WHERE doc_id = %s", (legacy["doc_id"],))
    return SnapshotResult(status, retired_legacy=1)


def _insert_snapshot(pg, doc_id, snapshot, sections):
    row = pg.fetch_one(
        """INSERT INTO fin.annual_parse
               (doc_id, parser_version, items_path, items_sha256, check_status,
                check_fails, repairs, section_titles, section_count)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
           RETURNING parse_id""",
        (doc_id, snapshot["parser_version"], snapshot["items_path"], snapshot["items_sha256"],
         snapshot["check_status"], Json(snapshot["check_fails"]), Json(snapshot["repairs"]),
         Json(snapshot["section_titles"]), len(sections)),
    )
    parse_id = row["parse_id"]
    if sections:
        pg.executemany(
            """INSERT INTO fin.annual_section
                   (parse_id, section_id, section_key, sub_idx, title, body_text, tables,
                    content_sha256, text_chars)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [(parse_id, s["section_id"], s["section_key"], s["sub_idx"], s["title"],
              s["body_text"], Json(s["tables"]), s["content_sha256"], s["text_chars"])
             for s in sections],
        )
    return parse_id


def load_document(ts_code, year, category, section_id=None):
    """Read the selected version and its catalog or one section as a consistent snapshot."""
    try:
        with PgClient(read_snapshot=True) as pg:
            doc = pg.fetch_one(
                f"""SELECT d.doc_id, d.source_key, d.announcement_id, d.title, d.announce_date,
                           d.edition, d.is_latest, p.parse_id, p.parser_version, p.items_sha256,
                           p.check_status, p.check_fails, p.section_titles, p.section_count,
                           EXISTS (
                               SELECT 1 FROM fin.annual_doc latest
                               WHERE latest.ts_code = d.ts_code AND latest.report_year = d.report_year
                                 AND latest.category = d.category AND latest.is_latest
                           ) AS has_latest_announcement
                    FROM fin.annual_doc d JOIN fin.annual_parse p ON p.doc_id = d.doc_id AND p.is_current
                    WHERE d.ts_code = %s AND d.report_year = %s AND d.category = %s
                    ORDER BY {_VERSION_ORDER}
                    LIMIT 1""",
                (ts_code, year, category),
            )
            if doc is None:
                return None
            parse_id = doc["parse_id"]
            if section_id is None:
                doc["sections"] = pg.fetch_all(
                    """SELECT section_id, section_key, sub_idx, title, text_chars,
                              jsonb_array_length(tables) AS table_count
                       FROM fin.annual_section WHERE parse_id = %s
                       ORDER BY (sub_idx <> 0), section_key, sub_idx""",
                    (parse_id,),
                )
            else:
                doc["section"] = pg.fetch_one(
                    """SELECT section_id, section_key, sub_idx, title, text_chars, body_text, tables
                       FROM fin.annual_section WHERE parse_id = %s AND section_id = %s""",
                    (parse_id, section_id),
                )
            return doc
    except UndefinedTable:
        # The site can expose the read-only tools before the first import deploys the schema.
        return None


def search_sections(keyword, ts_code=None, year=None, category=None, section_key=None, limit=20):
    """Search literal text in the current version served for each report period."""
    pattern = "%" + keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    period_filters, params = [], []
    for condition, value in (
        ("d.ts_code = %s", ts_code),
        ("d.report_year = %s", year),
        ("d.category = %s", category),
    ):
        if value is not None:
            period_filters.append(condition)
            params.append(value)
    period_where = "WHERE " + " AND ".join(period_filters) if period_filters else ""
    section_filter = ""
    if section_key is not None:
        section_filter = "AND s.section_key = %s"
    search_params = [*params, pattern, pattern]
    if section_key is not None:
        search_params.append(section_key)

    try:
        with PgClient(read_only=True) as pg:
            pg.execute("SET LOCAL statement_timeout = '5s'")
            return pg.fetch_all(
                f"""WITH selected AS (
                        SELECT DISTINCT ON (d.ts_code, d.report_year, d.category)
                               d.ts_code, d.report_year, d.category, d.source_key, p.parse_id
                        FROM fin.annual_doc d
                        JOIN fin.annual_parse p ON p.doc_id = d.doc_id AND p.is_current
                        {period_where}
                        ORDER BY d.ts_code, d.report_year, d.category, {_VERSION_ORDER}
                    ), hits AS (
                        SELECT d.*, s.section_id, s.section_key, s.sub_idx, s.title, s.body_text
                        FROM selected d JOIN fin.annual_section s USING (parse_id)
                        WHERE (s.title ILIKE %s ESCAPE chr(92) OR s.body_text ILIKE %s ESCAPE chr(92))
                        {section_filter}
                        ORDER BY d.report_year DESC, d.ts_code, d.category, s.section_key, s.sub_idx
                        LIMIT %s
                    )
                    SELECT ts_code, report_year, category, source_key AS served_source, parse_id,
                           section_id, section_key, sub_idx, title,
                           substr(excerpt, greatest(pos - 80, 1),
                                  least(pos - 1, 80) + char_length(%s) + 80) AS snippet
                    FROM hits
                    CROSS JOIN LATERAL (VALUES (strpos(lower(hits.body_text), lower(%s)))) AS body(body_pos)
                    CROSS JOIN LATERAL (VALUES (
                        CASE WHEN body.body_pos > 0 THEN hits.body_text ELSE hits.title END,
                        CASE WHEN body.body_pos > 0 THEN body.body_pos
                             ELSE greatest(strpos(lower(hits.title), lower(%s)), 1) END
                    )) AS snippet_context(excerpt, pos)
                    ORDER BY report_year DESC, ts_code, category, section_key, sub_idx""",
                (*search_params, limit, keyword, keyword, keyword),
            )
    except UndefinedTable:
        return []
