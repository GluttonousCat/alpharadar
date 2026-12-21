"""Reference rows behind the stock dictionary: names, aliases and industry levels."""

from storage.pg import PgClient


def search_stocks(term: str, limit: int) -> list[dict]:
    """Match a LIKE-escaped literal. Keep only the best match per stock before limiting."""
    with PgClient(read_only=True) as pg:
        if not pg.table_exists("stock", "stock_basic"):
            return []
        aliases = (
            "SELECT ts_code, alias FROM stock.stock_alias"
            if pg.table_exists("stock", "stock_alias")
            else "SELECT NULL::text AS ts_code, NULL::text AS alias WHERE false"
        )
        # Exact LIKE patterns contain no unescaped wildcards. PostgreSQL's default
        # escape character is backslash for all three bound patterns.
        return pg.fetch_all(
            f"""WITH dictionary AS (
                SELECT b.ts_code, b.symbol, b.name, b.market, b.industry_l2,
                       coalesce(b.status, 'L') NOT IN ('D','P')
                           AND (b.delist_date IS NULL OR b.delist_date > current_date) AS listed,
                       upper(regexp_replace(b.name, '[[:space:]　]+', '', 'g')) AS full_name,
                       upper(regexp_replace(a.alias, '[[:space:]　]+', '', 'g')) AS alias_name
                FROM stock.stock_basic b LEFT JOIN ({aliases}) a USING (ts_code)
            ), ranked AS (
                SELECT ts_code, symbol, name, market, industry_l2, listed,
                       min(CASE
                           WHEN upper(ts_code) LIKE %(term)s THEN 0
                           WHEN symbol LIKE %(term)s THEN 1
                           WHEN full_name LIKE %(term)s THEN 2
                           WHEN alias_name LIKE %(term)s THEN 3
                           WHEN full_name LIKE %(prefix)s THEN 4
                           WHEN alias_name LIKE %(prefix)s THEN 5
                           WHEN full_name LIKE %(contains)s THEN 6
                           WHEN alias_name LIKE %(contains)s THEN 7
                       END) AS rank
                FROM dictionary GROUP BY ts_code, symbol, name, market, industry_l2, listed
            )
            SELECT * FROM ranked WHERE rank IS NOT NULL ORDER BY rank, ts_code LIMIT %(limit)s""",
            {"term": term, "prefix": term + "%", "contains": "%" + term + "%", "limit": limit},
        )


def stock_names() -> list[dict]:
    """ts_code and name of every stock in stock_basic."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all("SELECT ts_code, name FROM stock.stock_basic")


def stock_codes() -> list[str]:
    """Every ts_code in stock_basic; the table itself is the tradable whitelist."""
    return [row["ts_code"] for row in stock_names()]


def listed_stocks() -> list[dict]:
    """ts_code and name of the stocks listed today, by code."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT ts_code, name FROM stock.stock_basic "
            "WHERE delist_date IS NULL OR delist_date > current_date "
            "ORDER BY ts_code"
        )


def stocks_in(codes) -> list[dict]:
    """ts_code and name of the given stocks."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT ts_code, name FROM stock.stock_basic WHERE ts_code = ANY(%s)",
            (list(codes),),
        )


def stock_aliases() -> list[dict]:
    """alias and ts_code of every extra name a stock goes by."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all("SELECT alias, ts_code FROM stock.stock_alias")


def industry_levels() -> list[dict]:
    """Shenwan level-1 and level-2 industries: index_code, industry_name, level."""
    with PgClient(read_only=True) as pg:
        return pg.fetch_all(
            "SELECT index_code, industry_name, level FROM stock.index_classify "
            "WHERE level IN ('L1','L2')"
        )
