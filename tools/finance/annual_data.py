"""Expose read-only periodic-report data without handing callers a DB connection."""

from psycopg2.errors import QueryCanceled

from storage.repositories import annual

load_document = annual.load_document


class SearchTimeout(RuntimeError):
    """The annual section search exceeded the repository's statement timeout."""


def search_sections(keyword, ts_code=None, year=None, category=None, section_key=None, limit=20):
    try:
        return annual.search_sections(keyword, ts_code, year, category, section_key, limit)
    except QueryCanceled as exc:
        raise SearchTimeout from exc
