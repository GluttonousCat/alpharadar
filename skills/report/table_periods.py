"""Recover explicit subannual axes from printed financial table cells."""

import re

from skills.report.periods import month_heading

_YEAR = re.compile(r"(?:FY\s*)?((?:19|20)\d{2})", re.I)
_SPAN = re.compile(r"Q[1-4]|H[12]", re.I)
_NUMBER = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?|\(\d[\d,]*(?:\.\d+)?\)")
_MARKED = re.compile(rf"({_NUMBER.pattern})\s*([AE])", re.I)
_EMPTY = {"", "-", "–", "—"}


def subannual_axes(cells, caption, previous_cells):
    """Return rows shown to the model and the source of each reconstructed period.

    A month/year alone is still annual. A date panel needs a visible sequence and a
    fiscal close printed by the annual panel of the same table or just above it.
    """
    matrix = _year_matrix(cells, caption)
    if matrix is not None:
        rows, periods = matrix
        return rows, periods, [0]

    fiscal_month = _adjacent_close(cells, previous_cells)
    rows, periods = list(cells), {}
    boundaries = []
    for index, row in enumerate(cells[:-1]):
        if closing_month := _annual_close(row):
            fiscal_month = closing_month
        elif schedule := _subannual_schedule(row):
            boundaries.append(index)
            if fiscal_month and (panel := _date_panel(row, schedule, cells[index + 1:], fiscal_month)):
                header, source = panel
                rows[index] = header
                periods.update(source)
    return rows, periods, boundaries


def _adjacent_close(cells, previous_cells):
    if not previous_cells or len(cells) < 2 or not cells[1]:
        return None
    # An adjacent table must also print the same metric. Its annual rows can qualify it as old or new.
    metric = " ".join(cells[1][0].lower().split())
    if metric and any(row and " ".join(row[0].lower().split()).removesuffix(" old").removesuffix(" new") == metric
                      for row in previous_cells[1:]):
        return _annual_close(previous_cells[0])
    return None


def _head_dates(row):
    # The first column can be a nondate stub, such as "Fiscal Year Ending".
    return [(column, text, month_heading(text)) for column, text in enumerate(row)
            if text.strip() and (column != 0 or month_heading(text))]


def _annual_close(row):
    dates = [date for _, _, date in _head_dates(row)]
    if len(dates) < 2 or not all(dates):
        return None
    years, months, _ = zip(*dates)
    if len(set(months)) == 1 and all(right > left for left, right in zip(years, years[1:])):
        return months[0]
    return None


def _subannual_schedule(header):
    dated = _head_dates(header)
    if len(dated) < 3 or not all(date for _, _, date in dated):
        return None
    months = [year * 12 + month for _, _, (year, month, _) in dated]
    step = months[1] - months[0]
    if step not in (3, 6) or any(right - left != step for left, right in zip(months, months[1:])):
        return None
    return dated, step


def _date_panel(header, schedule, following, fiscal_month):
    dated, step = schedule
    body, *rest = following
    if not body or not body[0].strip():
        return None

    # Vision tables can leave an extra empty cell between the metric and its values.
    # Only move headings if every occupied value column has one date, in printed order.
    columns = [column for column, cell in enumerate(body) if column and cell.strip() not in _EMPTY]
    printed = [column for column, _, _ in dated]
    if not columns or any(not _NUMBER.fullmatch(body[column].strip()) for column in columns):
        return None
    if set(columns) <= set(printed) and printed[0] != 0:
        columns = printed
    elif (any(any(cell.strip() not in _EMPTY for cell in row) for row in rest)
          or len(columns) != len(printed)
          or len({value - date for value, date in zip(columns, printed)}) != 1):
        return None
    normalized, periods = [""] * max(len(header), len(body)), {}
    span = "Q" if step == 3 else "H"
    for column, (_, raw, (year, month, kind)) in zip(columns, dated):
        offset = (month - fiscal_month) % 12
        if offset % step:
            return None
        index = 12 // step if offset == 0 else offset // step
        key = f"FY{year + (month > fiscal_month)}{span}{index}{_suffix(kind)}"
        label = f"{raw} [{key}]"
        normalized[column] = label
        periods[label] = (raw, key)
    return normalized, periods


def _year_matrix(cells, caption):
    if len(cells) < 3 or not cells[0]:
        return None
    header = cells[0]
    # Some readers omit the blank stub in the header.
    years = header if all(_YEAR.fullmatch(cell.strip()) for cell in header) else header[1:]
    stub = header[0].strip() if len(years) != len(header) else ""
    metric = stub or caption
    if not metric or not years or not all(_YEAR.fullmatch(cell.strip()) for cell in years):
        return None
    if len({int(_YEAR.fullmatch(year.strip())[1]) for year in years}) != len(years):
        return None
    axis, values, periods, spans = [""], [metric], {}, set()
    for row in cells[1:]:
        if len(row) != len(years) + 1 or not _SPAN.fullmatch(row[0].strip()):
            return None
        span = row[0].strip().upper()
        if span in spans or (spans and span[0] != next(iter(spans))[0]):
            return None
        spans.add(span)
        for year, value in zip(years, row[1:]):
            if value.strip() in _EMPTY:
                continue
            marked = _MARKED.fullmatch(value.strip())
            if not marked and not _NUMBER.fullmatch(value.strip()):
                return None
            digits = _YEAR.fullmatch(year.strip())[1]
            key = f"FY{digits}{span}{marked[2].upper() if marked else ''}"
            raw = f"{year} / {row[0]}"
            label = f"{raw} [{key}]"
            periods[label] = (raw, key)
            axis.append(label)
            values.append(value)
    return ([axis, values], periods) if periods else None


def period_value(raw, *, reconstructed=False):
    """Return the printed number without a cell's actual/estimate marker."""
    if reconstructed and (marked := _MARKED.fullmatch(raw)):
        return marked[1]
    return raw


def _suffix(kind):
    return {"estimate": "E", "actual": "A"}.get(kind, "")
