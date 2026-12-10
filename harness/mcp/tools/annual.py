"""Read-only MCP adapters for parsed annual and interim reports."""

from harness.mcp.registry import REGISTRY
from harness.mcp.spec import ToolError, obj_schema, param
from harness.mcp.tools._common import _jsonable, resolve_one
from tools.finance import annual_data

_CATEGORIES = ("ndbg", "bndbg")
_TEXT_LIMIT = 8000
_SEARCH_LIMIT = 50
_COORDINATES = "table_no 从 1 起，row_no=0 为表头，row_no>=1 对应 rows[row_no-1]，col_no 从 1 起。"
_INGEST_HINT = "可先用 fetch_annual_report 下载原件，再生成该报告期的 _items.json 并运行 workflows.annual.ingest 入库。"


def _integer(name: str, value: int, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ToolError(f"{name} 必须是大于等于 {minimum} 的整数")
    return value


def _category(category: str) -> None:
    if category not in _CATEGORIES:
        raise ToolError("category 仅支持 ndbg（年报）和 bndbg（半年报）")


def _display_no(section: dict) -> str:
    return f"{section['section_key']}#{section['sub_idx']}"


def _fallback_reason(doc: dict) -> str | None:
    if doc["is_latest"]:
        return None
    if doc["has_latest_announcement"]:
        reason = "最新公告暂无当前解析快照"
    else:
        reason = "该报告期暂无标记为最新的公告"
    if doc["source_key"] == "legacy":
        return f"{reason}，已回退到公告归属待核的旧文件。"
    return f"{reason}，已采用有当前解析快照的最近公告。"


def _catalog(doc: dict) -> list[dict]:
    groups = {}
    titles = doc["section_titles"]
    for section in doc["sections"]:
        key = section["section_key"]
        group = groups.setdefault(
            key, {"section_key": key, "title": titles.get(key, section["title"]), "subsections": []}
        )
        group["subsections"].append({**section, "display_no": _display_no(section)})
    for key, title in titles.items():
        groups.setdefault(key, {"section_key": key, "title": title, "subsections": []})
    return list(groups.values())


def _table_summary(table: dict, table_no: int) -> dict:
    rows, header = table.get("rows", []), table.get("header", [])
    col_count = max(len(header), max(map(len, rows), default=0))
    return {
        "table_no": table_no, "name": table.get("name", ""), "unit": table.get("unit"),
        "row_count": len(rows), "col_count": col_count,
    }


@REGISTRY.tool(
    name="get_annual_document",
    domain="report",
    description=(
        "读已入库的上市公司年报或半年报。已知股票和报告年度时先取目录，查看公告归属、"
        "机检缺项、小节锚点和表数，再带 section_id 分页读小节正文，带 table_no 读取原表。"
        "fetch_annual_report 用于从巨潮下载原件，extract_document 用于从本地文件抽取文本；"
        "本工具只读库中已有的解析快照。"
    ),
    params_schema=obj_schema({
        "stock": param("股票名称或证券代码"),
        "year": param("报告所属年度", "integer", minimum=1, maximum=9999),
        "category": param("ndbg 年报，bndbg 半年报", enum=list(_CATEGORIES), default="ndbg"),
        "section_id": param("目录或搜索返回的小节锚点"),
        "table_no": param("小节内的表格编号，从 1 开始", "integer", minimum=1),
        "text_offset": param("跳过的正文字符数，从 0 开始", "integer", minimum=0, default=0),
        "text_limit": param("返回的正文字符数", "integer", minimum=1, maximum=_TEXT_LIMIT, default=4000),
        "row_offset": param("跳过的数据行数，从 0 开始且不含表头", "integer", minimum=0, default=0),
        "row_limit": param("最多返回的数据行数", "integer", minimum=1, default=50),
    }, ["stock", "year"]),
    examples=["看澜起科技 2025 年报的目录", "读中国联通半年报里该小节的第二张表"],
    read_only=True,
)
def get_annual_document(
    stock: str, year: int, category: str = "ndbg", section_id: str | None = None,
    table_no: int | None = None, text_offset: int = 0, text_limit: int = 4000,
    row_offset: int = 0, row_limit: int = 50,
) -> dict:
    if _integer("year", year, 1) > 9999:
        raise ToolError("year 必须是 1 至 9999 的报告年度")
    _category(category)
    _integer("text_offset", text_offset, 0)
    _integer("row_offset", row_offset, 0)
    text_limit = min(_integer("text_limit", text_limit, 1), _TEXT_LIMIT)
    _integer("row_limit", row_limit, 1)
    if table_no is not None:
        _integer("table_no", table_no, 1)
        if not section_id:
            raise ToolError("指定 table_no 时请同时提供 section_id")
    stock_hit = resolve_one(stock)
    ts_code = stock_hit["ts_code"]
    doc = annual_data.load_document(ts_code, year, category, section_id)
    if doc is None:
        raise ToolError(f"{ts_code} {year} {category} 暂无已入库解析结果。{_INGEST_HINT}")

    result = {
        "ts_code": ts_code, "report_year": year, "category": category,
        "served_source": doc["source_key"], "fallback_reason": _fallback_reason(doc),
        "announcement": {
            key: _jsonable(doc[key])
            for key in ("doc_id", "announcement_id", "title", "announce_date", "edition", "is_latest")
        },
        "parse_id": doc["parse_id"], "items_sha256": doc["items_sha256"],
        "check_status": doc["check_status"], "check_fails": doc["check_fails"],
        "table_coordinates": _COORDINATES,
    }
    if section_id is None:
        return {**result, "sections": _catalog(doc)}

    section = doc["section"]
    if section is None:
        raise ToolError(f"当前快照没有小节 {section_id}，请重新读取目录或搜索。")
    tables = section["tables"]
    table_index = [_table_summary(t, n) for n, t in enumerate(tables, 1)]
    if table_no is not None:
        if table_no > len(tables):
            raise ToolError(f"小节 {section_id} 没有第 {table_no} 张表，请查看表格清单。")
        table = tables[table_no - 1]
        rows = table.get("rows", [])
        row_end = row_offset + row_limit
        result["table"] = {
            **table_index[table_no - 1], "header_row_no": 0, "header": table.get("header", []),
            "row_offset": row_offset,
            "rows": [{"row_no": n, "cells": row}
                     for n, row in enumerate(rows[row_offset:row_end], row_offset + 1)],
            "next_row_offset": row_end if row_end < len(rows) else None,
        }
    text_end = text_offset + text_limit
    return {
        **result, "section_id": section_id, "display_no": _display_no(section),
        "title": section["title"], "text_chars": section["text_chars"], "tables": table_index,
        "text_offset": text_offset, "body_text": section["body_text"][text_offset:text_end],
        "next_offset": text_end if text_end < section["text_chars"] else None,
    }


@REGISTRY.tool(
    name="search_annual_sections",
    domain="report",
    description=(
        "在已入库的上市公司年报和半年报当前解析快照中查找关键词。"
        "按股票、年度、类别或章节缩小范围，返回小节标题、内容锚点和命中片段。"
        "需要原文或表格时用 get_annual_document；需要下载公告用 fetch_annual_report，"
        "需要从本地文件抽取文本用 extract_document。"
    ),
    params_schema=obj_schema({
        "keyword": param("标题或正文中的字面关键词", minLength=1),
        "stock": param("股票名称或证券代码"),
        "year": param("报告所属年度", "integer", minimum=1, maximum=9999),
        "category": param("ndbg 年报，bndbg 半年报", enum=list(_CATEGORIES)),
        "section_key": param("章节键，如 mdna、kpi3y"),
        "limit": param("最多返回的命中数", "integer", minimum=1, maximum=_SEARCH_LIMIT, default=20),
    }, ["keyword"]),
    examples=["找 2025 年报里提到汇率风险的小节"],
    read_only=True,
)
def search_annual_sections(
    keyword: str, stock: str | None = None, year: int | None = None,
    category: str | None = None, section_key: str | None = None, limit: int = 20,
) -> dict:
    if not isinstance(keyword, str) or not keyword.strip():
        raise ToolError("请输入非空关键词")
    if year is not None and _integer("year", year, 1) > 9999:
        raise ToolError("year 必须是 1 至 9999 的报告年度")
    if category is not None:
        _category(category)
    limit = min(_integer("limit", limit, 1), _SEARCH_LIMIT)
    ts_code = resolve_one(stock)["ts_code"] if stock is not None else None
    try:
        rows = annual_data.search_sections(keyword, ts_code, year, category, section_key, limit)
    except annual_data.SearchTimeout as exc:
        raise ToolError("年报小节搜索超时，请按股票、年度或章节缩小范围。") from exc
    hits = [{**row, "display_no": _display_no(row)} for row in rows]
    result = {"count": len(hits), "sections": hits}
    if not hits:
        result["note"] = f"当前解析快照中没有匹配小节。若该报告还未入库，{_INGEST_HINT}"
    return result
