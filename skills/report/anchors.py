"""Evidence checks shared by report structure and its evaluator."""

import re


def flat_quote(value) -> str:
    """Ignore whitespace and separators inserted between table cells."""
    return "".join(str(value or "").split()).replace("|", "").replace(":", "")


def matching_quote(quote, block, *, rating=None, table_values=()) -> str | None:
    """Return the quote supported by a parsed block, restoring table row breaks when needed.

    Numeric evidence is checked against the table cells. Legacy revision anchors may
    name two cells in the same row as a single quote.
    """
    if not block or block.get("missing") or not isinstance(quote, str):
        return None
    quote = " ".join(quote.split())
    if table_values:
        if not all(isinstance(value, str) for value in table_values):
            return None
        values = tuple("".join(str(value or "").split()) for value in table_values)
        if not all(values) or quote != " | ".join(" ".join(value.split()) for value in table_values):
            return None
        rows = block.get("cells") or []
        return quote if any(set(values) <= {"".join(cell.split()) for cell in row} for row in rows) else None

    text = block.get("text") or ""
    flat = flat_quote(quote)
    if len(flat) < 6:
        whole = " ".join(text.split())
        if flat and isinstance(rating, str) and quote.casefold() == whole.casefold() == " ".join(rating.split()).casefold():
            return whole
        return None
    if flat in flat_quote(text):
        return quote
    return _table_quote(quote, text) if block.get("kind") == "table" else None


def _table_quote(quote, text) -> str | None:
    """Restore the line breaks behind the table preview's ' / ' separators."""
    parts = quote.split(" / ")
    if len(parts) < 2 or not all(flat_quote(part) for part in parts):
        return None
    pattern = r"([/\n])".join(re.escape(flat_quote(part)) for part in parts)
    found = re.search(pattern, "\n".join(flat_quote(line) for line in text.splitlines()))
    if found is None:
        return None
    return parts[0] + "".join(("\n" if sep == "\n" else " / ") + part for sep, part in zip(found.groups(), parts[1:]))
