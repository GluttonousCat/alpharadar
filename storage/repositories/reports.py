"""Report catalog persistence. HTTP and model execution stay outside storage."""

import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Optional

from storage.pg import PgClient


_VISIBLE = (
    r"(file_name ~* '\.(pdf|docx?)$' OR (file_name IS NULL AND file_path IS NULL AND content_chars > 0))"
    " AND extraction_status <> 'pending_ocr'"
)
_PAGE_COUNT = "CASE WHEN p.page_count > 0 THEN p.page_count END AS page_count"
_ANALYSIS_FILTERS = {
    "done": "analysis_status = 'done'",
    "pending": "(analysis_status IS NULL OR analysis_status NOT IN ('done','failed'))",
    "failed": "analysis_status = 'failed'",
}
_DATE_COLUMNS = {"publish": "m.publish_date", "created": "m.created_at::date"}


def _report_date(value: Optional[str], field: str) -> Optional[date]:
    if value is None:
        return None
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError()
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{field} 必须是 YYYY-MM-DD 格式的有效日期") from error


def _same_editions(pg, rows, source):
    """Look beyond the current page without changing the filtered list or its count."""
    titles = {r["title"] for r in rows if (r.get("title") or "").strip() and r.get("publish_date")}
    groups = defaultdict(list)
    if titles:
        visibility = "source = %s" if source else _VISIBLE
        peers = pg.fetch_all(
            f"""SELECT m.report_id, m.title, m.publish_date, m.org_name, m.source, m.report_type,
                       m.file_size, {_PAGE_COUNT}
                FROM fin.report_meta m LEFT JOIN fin.report_parse p USING (report_id)
                WHERE title = ANY(%s) AND publish_date IS NOT NULL AND {visibility}
                ORDER BY m.report_id DESC""",
            (list(titles), source) if source else (list(titles),),
        )
        for peer in peers:
            groups[peer["title"], peer["publish_date"]].append(peer)
    for row in rows:
        group = groups.get((row.get("title"), row.get("publish_date")), [])
        row["same_editions"] = [p for p in group if p["report_id"] != row["report_id"]]


def list_reports(
    ts_code: Optional[str] = None,
    keyword: Optional[str] = None,
    source: Optional[str] = None,
    analysis: Optional[str] = None,
    market: Optional[str] = None,
    industry: Optional[str] = None,
    region: Optional[str] = None,
    commodity: Optional[str] = None,
    theme: Optional[str] = None,
    target: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    org: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    date_basis: str = "publish",
):
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    date_column = _DATE_COLUMNS.get(date_basis)
    if date_column is None:
        raise ValueError("date_basis 必须是 publish（发布日期）或 created（入库日）")
    start = _report_date(date_from, "date_from")
    end = _report_date(date_to, "date_to")
    scope = ["1=1"]
    scope_args: list = []
    if source:
        scope.append("source = %s")
        scope_args.append(source)
    else:
        # Keep original-file and OCR visibility rules consistent with the
        # pre-refactor catalog, including the explicit-source override.
        scope.append(_VISIBLE)
    code = (ts_code or "").strip().upper()
    if code:
        scope.append(
            "(upper(trim(ts_code)) = %s OR %s = ANY(regexp_split_to_array("
            "upper(trim(symbols)), '[[:space:]]*,[[:space:]]*')))"
        )
        scope_args.extend([code, code])

    where = []
    args: list = []
    org_names = [name.strip() for name in re.split(r"[、,，;；]", org or "") if name.strip()]
    if org_names:
        where.append("(" + " OR ".join(["org_name ILIKE %s ESCAPE '!'"] * len(org_names)) + ")")
        args.extend(f"%{name.replace('!', '!!').replace('%', '!%').replace('_', '!_')}%" for name in org_names)
    if start is not None:
        where.append(f"{date_column} >= %s")
        args.append(start)
    if end is not None:
        where.append(f"{date_column} <= %s")
        args.append(end)
    if industry:
        where.append(
            "(industry = %s OR ',' || COALESCE(tags_industries,'') || ',' LIKE %s)"
        )
        args.extend([industry, f"%,{industry},%"])
    if region:
        where.append("(region = %s OR ',' || COALESCE(tags_regions,'') || ',' LIKE %s)")
        args.extend([region, f"%,{region},%"])
    for col, val in (
        ("tags_commodities", commodity),
        ("tags_themes", theme),
        ("tags_targets", target),
    ):
        if val:
            where.append(f"(',' || COALESCE({col},'') || ',' LIKE %s)")
            args.append(f"%,{val},%")
    keyword = (keyword or "").strip()
    by_id = re.fullmatch(r"#?([0-9]+)", keyword)
    if by_id:
        digits = by_id[1].lstrip("0") or "0"
        if len(digits) > 10 or int(digits) > 2147483647:
            where.append("FALSE")
        else:
            where.append("report_id = %s")
            args.append(int(digits))
    elif keyword:
        where.append(
            "(title ILIKE %s OR COALESCE(author,'') ILIKE %s OR COALESCE(org_name,'') ILIKE %s)"
        )
        args.extend([f"%{keyword}%"] * 3)
    result = {
        "total": 0, "page": page, "page_size": page_size, "items": [],
        "market_unclassified_count": 0, "market_unclassified": [],
        "match_mode": "report_id" if by_id else "keyword" if keyword else None,
        "status_counts": dict.fromkeys(("all", *_ANALYSIS_FILTERS), 0),
    }
    if start is not None and end is not None and start > end:
        return result

    status_filter = _ANALYSIS_FILTERS.get(analysis)

    def predicates(market_sql=None, market_args=()):
        middle = [market_sql] if market_sql else []
        return " AND ".join([*scope, *middle, *where]), (*scope_args, *market_args, *args)

    if market in ("TW股", "台股"):
        count_sql, params = predicates("market IN (%s, %s)", ("TW股", "台股"))
    elif market:
        count_sql, params = predicates("market = %s", (market,))
    else:
        count_sql, params = predicates()
    where_sql = f"{count_sql} AND {status_filter}" if status_filter else count_sql
    status_columns = ", ".join(
        f'COUNT(*) FILTER (WHERE {predicate}) AS "{status}"'
        for status, predicate in _ANALYSIS_FILTERS.items()
    )
    order_by = "ORDER BY COALESCE(publish_date, m.created_at::date) DESC, report_id DESC"
    unclassified_count, unclassified = 0, []
    with PgClient(read_only=True) as pg:
        total = pg.fetch_one(
            f"SELECT COUNT(*) AS n FROM fin.report_meta m WHERE {where_sql}", params
        )["n"]
        status_counts = pg.fetch_one(
            f'SELECT COUNT(*) AS "all", {status_columns} FROM fin.report_meta m WHERE {count_sql}',
            params,
        )
        rows = pg.fetch_all(
            f"""SELECT m.report_id, topic_id, ts_code, title, author, org_name, m.file_size,
                       {_PAGE_COUNT}, target, industry, region, market, publish_date, report_type,
                       source, file_name, content_chars, extraction_status, analysis_status,
                       symbols, tags_industries, tags_regions, tags_commodities, tags_themes,
                       tags_targets, m.created_at
                FROM fin.report_meta m LEFT JOIN fin.report_parse p USING (report_id)
                WHERE {where_sql}
                {order_by}
                LIMIT %s OFFSET %s""",
            params + (page_size, (page - 1) * page_size),
        )
        _same_editions(pg, rows, source)
        if market:
            missing_sql, missing_params = predicates("(market IS NULL OR market = '')")
            if status_filter:
                missing_sql = f"{missing_sql} AND {status_filter}"
            unclassified_count = pg.fetch_one(
                f"SELECT COUNT(*) AS n FROM fin.report_meta m WHERE {missing_sql}", missing_params
            )["n"]
            unclassified = pg.fetch_all(
                f"""SELECT report_id, title, publish_date, file_name, analysis_status
                    FROM fin.report_meta m WHERE {missing_sql}
                    {order_by} LIMIT 20""",
                missing_params,
            )
    for r in rows + unclassified:
        if r.get("publish_date"):
            r["publish_date"] = r["publish_date"].strftime("%Y-%m-%d")
        if r.get("created_at"):
            r["created_at"] = r["created_at"].strftime("%Y-%m-%d %H:%M")
    return {**result, "total": total, "items": rows, "status_counts": status_counts,
            "market_unclassified_count": unclassified_count, "market_unclassified": unclassified}


def verify_reports(report_ids: list[int]):
    ids = list(dict.fromkeys(report_ids))
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(
            f"""SELECT m.report_id, m.title, m.org_name, m.publish_date, m.source,
                       m.report_type, m.file_path, {_PAGE_COUNT}
                FROM fin.report_meta m LEFT JOIN fin.report_parse p USING (report_id)
                WHERE m.report_id = ANY(%s)""",
            (ids,),
        )
    found = {}
    for row in rows:
        path = row.pop("file_path", None)
        try:
            has_file = bool(path and Path(path).is_file())
        except (OSError, ValueError):
            has_file = False
        found[row["report_id"]] = {**row, "exists": True, "has_file": has_file}
    return {"items": [found.get(rid, {"report_id": rid, "exists": False}) for rid in ids]}


def report_tags():
    """Aggregate dedicated classifications and comma-separated extraction tags."""
    with PgClient(read_only=True) as pg:
        industries = pg.fetch_all(
            (
                "SELECT industry AS tag, COUNT(*) AS n FROM fin.report_meta WHERE "
                "industry IS NOT NULL AND industry <> '' GROUP BY 1 ORDER BY n DESC "
                "LIMIT 60"
            )
        )
        regions = pg.fetch_all(
            (
                "SELECT region AS tag, COUNT(*) AS n FROM fin.report_meta WHERE "
                "region IS NOT NULL AND region <> '' GROUP BY 1 ORDER BY n DESC LIMIT"
                " 60"
            )
        )

        def _unnest(col: str) -> str:
            return f"""SELECT trim(split_part(t.v, ',', n.n)) AS tag, COUNT(*) AS n
                FROM (SELECT COALESCE({col},'') AS v FROM fin.report_meta
                      WHERE analysis_status='done') t,
                     generate_series(1, array_length(string_to_array(t.v, ','), 1)) AS n(n)
                WHERE trim(split_part(t.v, ',', n.n)) <> ''
                GROUP BY 1 ORDER BY n DESC LIMIT 60"""

        commodities = pg.fetch_all(_unnest("tags_commodities"))
        themes = pg.fetch_all(_unnest("tags_themes"))
        targets = pg.fetch_all(_unnest("tags_targets"))
    return {
        "industries": industries,
        "regions": regions,
        "commodities": commodities,
        "themes": themes,
        "targets": targets,
    }


def report_stocks():
    """Coverage by stock, retaining the catalog's top-200 ordering."""
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(
            (
                "SELECT m.ts_code, MAX(b.name) AS name, COUNT(*) AS report_count,"
                "\n                      MAX(COALESCE(m.publish_date, "
                "m.created_at::date)) AS latest_date,\n                      (SELECT "
                "COUNT(*) FROM fin.report_forecast f\n                       WHERE "
                "f.ts_code = m.ts_code) AS forecast_count\n               FROM "
                "fin.report_meta m\n               LEFT JOIN stock.stock_basic b ON "
                "b.ts_code = m.ts_code\n               WHERE m.ts_code IS NOT NULL"
                "\n               GROUP BY m.ts_code ORDER BY report_count DESC LIMIT "
                "200"
            )
        )
    for r in rows:
        if r.get("latest_date"):
            r["latest_date"] = r["latest_date"].strftime("%Y-%m-%d")
    return {"items": rows}


def _has_unverified_attachment_text(row):
    if row.get("source") not in ("zsxq", "zsxq_file"):
        return False
    body = row.get("content_text") or ""
    if body.startswith("[[PDF_PAGE:"):
        return False
    path = row.get("file_path")
    return row.get("extraction_status") in ("pending", "pending_ocr") or not (path and Path(path).is_file())


def _page_excerpt(body, page):
    markers = re.compile(r"^\[\[PDF_PAGE:([1-9]\d*)\]\][ \t]*\r?\n", re.MULTILINE)
    for marker in markers.finditer(body):
        if marker[1] == str(page):
            following = markers.search(body, marker.end())
            text = body[marker.end():following.start() if following else None].strip()
            return text[:8000] or None
    return None


def report_detail(report_id: int, citation_page: Optional[int] = None):
    with PgClient(read_only=True) as pg:
        row = pg.fetch_one(
            """SELECT m.report_id, m.topic_id, m.file_id, m.ts_code, m.title, m.author,
                      m.org_name, m.publish_date, m.report_type, m.source, m.file_name, m.file_path,
                      m.target, m.industry, m.region, m.market, m.symbols,
                      m.content_chars, m.content_text, m.content_text_cn, m.extraction_status,
                      m.analysis_status, m.analysis_json, m.created_at,
                      d.doc AS structured_doc, d.schema_version AS structure_schema_version,
                      d.extractor AS structure_extractor, d.created_at AS structure_created_at
               FROM fin.report_meta m
               LEFT JOIN fin.report_doc d ON d.report_id = m.report_id
               WHERE m.report_id = %s""",
            (report_id,),
        )
        if not row:
            raise LookupError("研报不存在")
        forecasts = pg.fetch_all(
            (
                "SELECT ts_code, symbol, forecast_type, forecast_period, forecast_value, "
                "forecast_unit, confidence, raw_text FROM fin.report_forecast WHERE "
                "report_id=%s ORDER BY forecast_period, forecast_type"
            ),
            (report_id,),
        )
    for k in ("publish_date", "created_at"):
        if row.get(k):
            row[k] = (
                row[k].strftime("%Y-%m-%d %H:%M")
                if k == "created_at"
                else row[k].strftime("%Y-%m-%d")
            )
    translation = row.pop("content_text_cn", None)
    hidden = _has_unverified_attachment_text(row)
    if citation_page is not None:
        row["page_excerpt"] = None if hidden else _page_excerpt(row.get("content_text") or "", citation_page)
    row["content_text"] = "" if hidden else (
        translation or row.get("content_text") or ""
    )[:8000]
    row["forecasts"] = forecasts
    doc = row.pop("structured_doc", None)
    schema_version = row.pop("structure_schema_version", None)
    extractor = row.pop("structure_extractor", None)
    created_at = row.pop("structure_created_at", None)
    row["structure"] = None
    if doc is not None:
        report = doc.get("report") or {}
        valuation = doc.get("valuation") or {}
        row["structure"] = {
            "schema_version": schema_version,
            "extractor": extractor,
            "created_at": created_at,
            "rating": report.get("rating"),
            "target_price": report.get("target_price"),
            "financials": doc.get("financials") or [],
            "revisions": doc.get("revisions") or [],
            "valuation": {"tables": valuation.get("tables") or [], "findings": valuation.get("findings") or []},
        }
    return row


def report_file(report_id):
    with PgClient(read_only=True) as pg:
        return pg.fetch_one(
            "SELECT file_name, file_path FROM fin.report_meta WHERE report_id=%s",
            (report_id,),
        )


def legacy_reports(source=None, status=None, limit=100):
    """Preserve the management endpoint's global total and extraction filter."""
    sql = """SELECT report_id, topic_id, file_id, ts_code, title, source,
                     extraction_status, content_chars, publish_date, created_at
              FROM fin.report_meta WHERE 1=1"""
    params = []
    if source:
        sql += " AND source = %s"
        params.append(source)
    if status:
        sql += " AND extraction_status = %s"
        params.append(status)
    sql += " ORDER BY report_id DESC LIMIT %s"
    params.append(min(limit, 500))
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(sql, params)
        total = pg.fetch_one("SELECT count(*) AS c FROM fin.report_meta")["c"]
    return {"total": total, "reports": rows}


def legacy_detail(report_id, include_text=False):
    with PgClient(read_only=True) as pg:
        row = pg.fetch_one(
            "SELECT * FROM fin.report_meta WHERE report_id = %s", (report_id,)
        )
    if not row:
        raise LookupError("研报不存在")
    if not include_text:
        row.pop("content_text", None)
    return row


def add_report(ts_code, title, content):
    with PgClient() as pg:
        row = pg.fetch_one(
            (
                "INSERT INTO fin.report_meta\n                (ts_code, title, "
                "content_text, content_chars, source, extraction_status)"
                "\n                VALUES (%s, %s, %s, %s, 'upload', 'extracted') "
                "RETURNING report_id"
            ),
            (ts_code, title or content[:80], content, len(content)),
        )
    return {"status": "ok", "report_id": row["report_id"]}


def search_research(keyword="", stock=None, days=180, limit=10, *, keywords=None):
    conds = ["COALESCE(rm.source,'') NOT IN ('zsxq_topic','zsxq_topic_pdf_absent')"]
    args = [keywords or [keyword or ""]]
    if stock:
        hit = stock
        conds.append("(rm.ts_code=%s OR rm.title ILIKE %s OR rm.tags_targets ILIKE %s)")
        name = hit["name"]
        args += [hit["ts_code"], f"%{name}%", f"%{name}%"]
    pattern = "('%%' || q.term || '%%')"
    fields = ("title", "tags_industries", "tags_themes", "tags_commodities", "target", "analysis_json")
    if keyword or keywords:
        conds.append("(" + " OR ".join(f"rm.{field} ILIKE {pattern}" for field in fields) + ")")
    if days and days > 0:
        conds.append("rm.publish_date >= current_date - %s")
        args.append(int(days))
    where = " AND ".join(conds)
    # Overview candidates compete within each topic. Preserve chronological
    # ordering for existing single-key and stock-only callers.
    rank = f"CASE WHEN rm.title ILIKE {pattern} THEN 0 ELSE 1 END" if keywords else "0"
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all(
            f"""SELECT q.term AS matched_keyword, hit.*
                FROM unnest(%s::text[]) WITH ORDINALITY AS q(term, seq)
                CROSS JOIN LATERAL (
                    SELECT report_id, title, org_name, publish_date, market, target,
                           symbols, tags_targets, analysis_json, file_id,
                           md5(NULLIF(file_path, '')) AS copy_key, {rank} AS topic_rank
                    FROM fin.report_meta rm WHERE {where}
                    ORDER BY topic_rank, publish_date DESC NULLS LAST, report_id DESC
                    LIMIT %s
                ) hit ORDER BY q.seq, hit.topic_rank, hit.publish_date DESC NULLS LAST, hit.report_id DESC""",
            (*args, min(int(limit), 30)),
        )
    return rows


def report_body(report_id):
    with PgClient(read_only=True) as pg:
        row = pg.fetch_one(
            (
                "SELECT report_id, title, org_name, publish_date, market, target,"
                "        industry, symbols, content_text, content_chars, analysis_json, source, "
                "        extraction_status, file_name, file_path "
                "FROM fin.report_meta WHERE report_id=%s "
                "AND COALESCE(source,'') NOT IN ('zsxq_topic','zsxq_topic_pdf_absent')"
            ),
            (int(report_id),),
        )
    if row and _has_unverified_attachment_text(row):
        row["content_text"] = ""
    return row


def ingested_since(since) -> list[dict]:
    """Attachment reports ingested at or after a time, oldest first."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT report_id, title, org_name, ts_code, target, industry, "
            "market, publish_date, analysis_status, analysis_json, "
            "file_name, extraction_status "
            "FROM fin.report_meta "
            "WHERE created_at >= %s "
            "AND COALESCE(source,'') NOT IN ('zsxq_topic','zsxq_topic_pdf_absent') "
            "ORDER BY created_at",
            (since,),
        )


def forecasts_of(report_ids) -> list[dict]:
    """Earnings forecasts attached to the given reports."""
    if not report_ids:
        return []
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT report_id, forecast_type, forecast_period, forecast_value, forecast_unit "
            "FROM fin.report_forecast WHERE report_id = ANY(%s)",
            (list(report_ids),),
        )


def extraction_counts() -> dict[str, int]:
    """Reports per extraction status."""
    with PgClient(read_only=True) as pg:
        rows = pg.fetch_all("SELECT extraction_status, count(*) AS c FROM fin.report_meta GROUP BY 1")
    return {row["extraction_status"]: row["c"] for row in rows}


def ingestion_summary() -> list[dict]:
    """Reports per source and extraction status."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT source, extraction_status, count(*) AS cnt "
            "FROM fin.report_meta GROUP BY 1, 2 ORDER BY 1, 2"
        )


def forecast_count() -> int:
    with PgClient(read_only=True) as pg:
        return pg.fetch_one("SELECT count(*) AS cnt FROM fin.report_forecast")["cnt"]
