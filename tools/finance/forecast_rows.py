"""Normalize the structured and v4 inputs used by sell-side forecast readers."""

import re
import unicodedata


_CURRENCIES = {
    "cny": "元", "rmb": "元", "人民币": "元", "元": "元",
    "元人民币": "元", "人民币元": "元",
    "usd": "美元", "us$": "美元", "美元": "美元",
    "hkd": "港元", "hk$": "港元", "港元": "港元", "港币": "港元",
    "eur": "欧元", "€": "欧元", "欧元": "欧元",
    "gbp": "英镑", "£": "英镑", "英镑": "英镑",
    "jpy": "日元", "日元": "日元", "krw": "韩元", "₩": "韩元", "韩元": "韩元",
    "twd": "新台币", "nt$": "新台币", "新台币": "新台币", "台币": "新台币", "新台币元": "新台币",
    "aud": "澳元", "a$": "澳元", "澳元": "澳元",
    "cad": "加元", "c$": "加元", "加元": "加元",
    "sgd": "新加坡元", "s$": "新加坡元", "新加坡元": "新加坡元",
}
_SCALES = {
    "thousands": "千", "thousand": "千", "k": "千", "千": "千",
    "万": "万",
    "millions": "百万", "million": "百万", "mn": "百万", "mm": "百万", "m": "百万", "百万": "百万",
    "亿": "亿",
    "billions": "十亿", "billion": "十亿", "bn": "十亿", "b": "十亿", "十亿": "十亿",
    "万亿": "万亿",
}
_SCALE_FACTORS = {"千": 1e3, "万": 1e4, "百万": 1e6, "亿": 1e8, "十亿": 1e9, "万亿": 1e12}
_BASE_UNITS = {
    scale + currency: (currency, factor)
    for currency in set(_CURRENCIES.values())
    for scale, factor in _SCALE_FACTORS.items()
}
_BASE_UNITS.update({"亿元/年": ("元/年", 1e8), "倍数": ("倍", 1.0)})
_AMBIGUOUS_SYMBOLS = {
    "$": {"美元", "港元", "新台币", "澳元", "加元", "新加坡元"},
    "¥": {"元", "日元"},
}
_CURRENCY_PATTERN = "|".join(
    re.escape(token)
    for token in sorted(_CURRENCIES.keys() | _AMBIGUOUS_SYMBOLS.keys(), key=len, reverse=True)
)
_SCALE_PATTERN = "|".join(sorted(_SCALES, key=len, reverse=True))
_AMOUNT_UNIT = re.compile(
    rf"(?P<leading>{_CURRENCY_PATTERN})?(?P<scale>{_SCALE_PATTERN})?(?P<trailing>{_CURRENCY_PATTERN})?"
)
_PER_SHARE = {"eps", "bps", "dps", "target_price"}
_RATIOS = {"gross_margin", "net_margin", "operating_margin", "ebitda_margin", "roe", "roa", "roic"}
_SHARE_SUFFIX = re.compile(r"/\s*(?:股|shares?)$|\s+per\s+share$")
_STOCK_SUBJECT = re.compile(
    r"([0-9]{6})(?:(?:\.|\s+)?(?:SH|SZ|BJ|CH|C1|C2)(?:\s*EQUITY)?)?", re.I
)
_PERIOD = re.compile(r"(?:FY|CY)?([0-9]{4}(?:Q[1-4]|H[12])?E?)")
_ANNUAL = re.compile(r"(?:FY|CY)?[0-9]{4}E?", re.I)
_ANCHOR = re.compile(r"p([0-9]+)b[0-9]+")


def normalize_forecast_unit(
    unit: str | None, currency: str | None, metric: str, *, structured: bool = True,
) -> str | None:
    """Return a display unit in the original currency and scale, without changing the value."""
    header = unicodedata.normalize("NFKC", unit or "").strip()
    explicit_currency = unicodedata.normalize("NFKC", currency or "").strip()
    if structured and metric in _RATIOS:
        return "%"
    if not structured and header.casefold() in {"%", "percent"}:
        return "%"
    if "GBp" in header or explicit_currency == "GBp":
        return None  # British pence and pounds have distinct scales.
    header = header.casefold()
    per_share = metric in _PER_SHARE
    if per_share or not structured:
        header, suffix_count = _SHARE_SUFFIX.subn("", header)
        per_share = per_share or suffix_count > 0
    header = re.sub(r"\bin\b|[\s(),]", "", header)
    if not header and not per_share:
        return None  # A table currency alone does not identify the scale.
    match = _AMOUNT_UNIT.fullmatch(header)
    if match is None:
        return None

    tokens = (match["leading"], match["trailing"])
    currencies = {_CURRENCIES[token] for token in tokens if token in _CURRENCIES}
    explicit = _CURRENCIES.get(explicit_currency.casefold())
    if explicit:
        currencies.add(explicit)
    if len(currencies) != 1:
        return None
    base = currencies.pop()
    if any(base not in _AMBIGUOUS_SYMBOLS[token] for token in tokens if token in _AMBIGUOUS_SYMBOLS):
        return None
    scale = _SCALES[match["scale"]] if match["scale"] and not per_share else ""
    return scale + base


def is_annual_forecast(period: str | None) -> bool:
    return _ANNUAL.fullmatch((period or "").strip()) is not None


def forecast_unit_scale(unit: str | None) -> tuple[str, float]:
    """Return the unit used in aggregates and its multiplier within the original currency."""
    unit = (unit or "").strip()
    return _BASE_UNITS.get(unit, (unit, 1.0))


def group_annual_forecasts(rows):
    """Group annual forecasts and target prices, in input order within each group."""
    groups = {}
    for row in rows:
        metric, period = row["forecast_type"], row["forecast_period"]
        if not metric or not period or (metric != "target_price" and not is_annual_forecast(period)):
            continue
        unit, factor = forecast_unit_scale(row["forecast_unit"])
        if not unit:
            continue
        by_report = groups.setdefault((metric, period, unit), {})
        report_id = row.get("report_id")
        # A report may use more than one scale of the same currency. Its first
        # surviving row contributes the value to that currency's aggregate.
        key = report_id if report_id is not None else object()
        by_report.setdefault(key, (row["org_name"], float(row["forecast_value"]) * factor))
    return {key: list(by_report.values()) for key, by_report in groups.items()}


def _matches_subject(subject: str | None, ts_code: str, name: str | None) -> bool:
    subject = (subject or "").strip()
    code = _STOCK_SUBJECT.fullmatch(subject)
    return bool((subject and subject == name) or (code and code[1] == ts_code[:6]))


def merge_forecast_candidates(candidates, ts_code: str, name: str | None):
    """Select one source per report and one forecast per metric, period and unit."""
    forecasts, ratings = {}, []
    for row in candidates:
        source = row["source"]
        metric, period, unit = row["metric"], row["period"], row["unit"]
        metadata = {key: row[key] for key in ("report_id", "org_name", "publish_date", "title", "source")}
        if source == "v4":
            if row["has_document"]:
                continue
            unit = normalize_forecast_unit(unit, None, metric, structured=False) or unit
        else:
            if not _matches_subject(row["subject"], ts_code, name):
                continue
            anchor = _ANCHOR.fullmatch(row["anchor"] or "")
            metadata["page"] = int(anchor[1]) if anchor else None
            if row["fact_type"] == "rating":
                if rating := (row["rating"] or "").strip():
                    ratings.append({**metadata, "rating": rating})
                continue
            if row["fact_type"] == "target_price" and row["kind"] == "current":
                metric, period = "target_price", "NA"
            elif (
                row["fact_type"] == "financial" and row["kind"] == "estimate"
                and row["period_source"] not in {"consensus", "broker_previous"}
                and metric and metric != "other"
                and (period_match := _PERIOD.fullmatch((period or "").strip().upper()))
            ):
                period = period_match[1]
            else:
                continue
            unit = normalize_forecast_unit(unit, row["currency"], metric)
            if unit is None:
                continue
        forecast = {
            **metadata,
            "forecast_type": metric,
            "forecast_period": period,
            "forecast_value": row["value"],
            "forecast_unit": unit,
            "confidence": row["confidence"],
        }
        key = (row["report_id"], metric, period, unit)
        primary = source == "structured" and row.get("table_role") == "primary"
        forecasts.setdefault(key, []).append((forecast, primary))
    return [_preferred_forecast(group) for group in forecasts.values()], ratings


def _page_order(row):
    page = row.get("page")
    return page if page is not None else float("inf")


def _preferred_forecast(group):
    preferred, _ = min(group, key=lambda entry: (not entry[1], _page_order(entry[0])))
    # Use the earliest citation for the chosen value, even if it appears again
    # in a primary table. For v4, ties preserve the repository's row order.
    return min(
        (row for row, _ in group if row["forecast_value"] == preferred["forecast_value"]),
        key=_page_order,
        default=preferred,
    )


def forecast_source_counts(rows) -> dict[str, int]:
    return {
        source: len({row["report_id"] for row in rows if row["source"] == source})
        for source in ("structured", "v4")
    }
