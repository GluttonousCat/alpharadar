"""Report analysis persistence boundary; callers never hold PG transactions."""

from storage.repositories.report_analysis import (
    analyses_matching,
    completed_attachment_page,
    extracted_attachments,
    extraction_candidates,
    load_report,
    mark_failed,
    pdf_files,
    save_analysis,
    save_extraction,
    matched_reports,
    reports_ingested_between,
)

__all__ = [
    "analyses_matching",
    "completed_attachment_page",
    "extracted_attachments",
    "extraction_candidates",
    "load_report",
    "mark_failed",
    "pdf_files",
    "save_analysis",
    "save_extraction",
    "matched_reports",
    "reports_ingested_between",
]
