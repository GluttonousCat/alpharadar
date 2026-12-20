"""Data operations shared by domain skills and protocol adapters."""

from storage.repositories.reports import (
    list_reports,
    verify_reports,
    report_tags,
    report_stocks,
    report_detail,
    report_file,
    legacy_reports,
    legacy_detail,
    add_report,
    search_research,
    report_body,
    forecasts_of,
)

__all__ = [
    "list_reports",
    "verify_reports",
    "report_tags",
    "report_stocks",
    "report_detail",
    "report_file",
    "legacy_reports",
    "legacy_detail",
    "add_report",
    "search_research",
    "report_body",
    "forecasts_of",
]
