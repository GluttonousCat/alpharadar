"""Period keys and source annotations from printed report table headings."""

import re
from datetime import date

_FULL_YEAR = r"(?:19|20)\d{2}"
_SHORT_YEAR = rf"(?:{_FULL_YEAR}|\d{{2}})"
_MONTH_NUMBER = r"(?:0?[1-9]|1[0-2])"
_PERIOD_MARK = r"(?:EST(?:IMATE)?|ACT(?:UAL)?|预测|预计|实际|[AEFR])?"
_PERIOD_PREFIX = r"(?:[FC]Y?\s*['’]?\s*)?"
_SUBANNUAL = (
    re.compile(rf"{_PERIOD_PREFIX}(?P<index>[1-4])\s*(?P<span>[QH])\s*(?P<infix>[AE]?)\s*"
               rf"{_PERIOD_PREFIX}(?P<year>{_SHORT_YEAR})\s*(?P<suffix>{_PERIOD_MARK})"),
    re.compile(rf"{_PERIOD_PREFIX}(?P<span>[QH])\s*(?P<index>[1-4])\s*[-/]?\s*"
               rf"{_PERIOD_PREFIX}(?P<year>{_SHORT_YEAR})\s*(?P<suffix>{_PERIOD_MARK})"),
    re.compile(rf"{_PERIOD_PREFIX}(?P<year>{_SHORT_YEAR})\s*[-/]?\s*(?P<span>[QH])\s*(?P<index>[1-4])"
               rf"\s*(?P<suffix>{_PERIOD_MARK})"),
)
_QUARTER_MONTHS = ("MAR", "JUN", "SEP", "DEC")
_MONTH_NAMES = r"JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC"
_QUARTER_END = re.compile(rf"({'|'.join(_QUARTER_MONTHS)})\s*-\s*({_SHORT_YEAR})\s*({_PERIOD_MARK})")
_MONTH_HEADING = re.compile(rf"({_MONTH_NUMBER})\s*/\s*({_SHORT_YEAR})\s*({_PERIOD_MARK})")
_FISCAL_END = re.compile(
    rf"(?P<year>{_FULL_YEAR})\s*/\s*{_MONTH_NUMBER}(?:\s+(?:FY|(?P<quarter>[1-4])Q))?"
    rf"\s*(?P<suffix>{_PERIOD_MARK})"
)
_DATE = re.compile(rf"({_MONTH_NUMBER})\s*/\s*(\d{{1,2}})\s*/\s*({_FULL_YEAR})")
_ANNUAL = re.compile(
    rf"(?:(?:[FC]Y?\s*(?:(?:{_MONTH_NAMES})\s+)?['’]?|{_MONTH_NUMBER}\s*/\s*)"
    rf"(?P<short>{_SHORT_YEAR})|(?:(?:{_MONTH_NAMES})\s+)?(?P<year>{_FULL_YEAR}))"
    rf"\s*(?P<suffix>{_PERIOD_MARK})"
)
_ANNUAL_QUALIFIER = re.compile(
    r"\s+(?:(?:ADJ(?:USTED)?\.?\s+)?(?:EBITDA|EBIT|EPS|REVENUES?|SALES|NET INCOME|NET PROFIT|OPERATING PROFIT)"
    r"|FULL[- ]YEAR FORECAST|YTD)$"
)
_SOURCES = {"JPME": "broker_estimate", "JPMO": "broker_previous", "COE": "company_guidance",
            "CONS": "consensus", "CONSENSUS": "consensus"}
_SOURCE_MARK = "|".join(_SOURCES)
_SOURCE = re.compile(rf"(?:\s*\((?P<parens>{_SOURCE_MARK})\.?\)|\s+(?P<bare>{_SOURCE_MARK})\.?)$")


def _normalize_heading(label):
    upper = " ".join(str(label or "").upper().split())
    upper = re.sub(r"^1 ([012])(?=\s*/)", r"1\1", upper)  # OCR sometimes splits a two-digit month.
    return upper


def month_heading(label) -> tuple[int, int, str | None] | None:
    """Return the year, month and marker of a bare month/year table cell."""
    upper = _normalize_heading(label)
    found = _MONTH_HEADING.fullmatch(upper)
    if found is None:
        return None
    month, year, mark = found.groups()
    return int("20" + year if len(year) == 2 else year), int(month), _period_kind(mark)


def parse_period(label) -> tuple[str | None, str | None]:
    """Return the period key and its explicit estimate or actual marker."""
    key, kind, _ = period_details(label)
    return key, kind


def period_details(label) -> tuple[str | None, str | None, str | None]:
    """Return the period key, estimate/actual marker, and source printed in the heading."""
    upper = _normalize_heading(label)
    source = None
    if (found := _SOURCE.search(upper)):
        source = _SOURCES[found["parens"] or found["bare"]]
        upper = upper[:found.start()]
    upper = re.sub(r"\s*\((?:NEW|OLD)\)$", "", upper)
    upper = re.sub(r"\s*\(([AE])\)$", r" \1", upper)

    subannual = upper.removesuffix(" GUIDANCE")
    for pattern in _SUBANNUAL:
        if (found := pattern.fullmatch(subannual)):
            span, index = found["span"], found["index"]
            infix, suffix = _period_kind(found.groupdict().get("infix")), _period_kind(found["suffix"])
            if (span == "H" and index not in "12") or (infix and suffix and infix != suffix):
                return None, None, None
            return _result("FY", found["year"], span + index, infix or suffix, source)
    if (found := _QUARTER_END.fullmatch(upper)):
        month, year, suffix = found.groups()
        return _result("FY", year, f"Q{_QUARTER_MONTHS.index(month) + 1}", _period_kind(suffix), source)
    if (found := _FISCAL_END.fullmatch(upper)):
        span = f"Q{found['quarter']}" if found["quarter"] else ""
        return _result("FY", found["year"], span, _period_kind(found["suffix"]), source)
    if (found := _DATE.fullmatch(upper)):
        month, day, year = found.groups()
        try:
            date(int(year), int(month), int(day))
        except ValueError:
            return None, None, None
        return _result("FY", year, "", None, source)
    if (found := _ANNUAL.fullmatch(_ANNUAL_QUALIFIER.sub("", upper))):
        return _result("CY" if upper.startswith("CY") else "FY", found["year"] or found["short"], "",
                       _period_kind(found["suffix"]), source)
    return None, None, None


def _period_kind(mark):
    if mark in ("E", "EST", "ESTIMATE", "预测", "预计"):
        return "estimate"
    if mark in ("A", "ACT", "ACTUAL", "实际"):
        return "actual"
    return None


def _result(prefix, year, span, kind, source):
    year = "20" + year if len(year) == 2 else year
    suffix = {"estimate": "E", "actual": "A"}.get(kind, "")
    return f"{prefix}{year}{span}{suffix}", kind, source
