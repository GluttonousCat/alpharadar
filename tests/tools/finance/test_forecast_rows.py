from decimal import Decimal

import pytest

from tools.finance.forecast_rows import merge_forecast_candidates, normalize_forecast_unit


@pytest.mark.parametrize(
    ("unit", "currency", "metric", "expected"),
    [
        ("Rmb in millions", None, "revenue", "百万元"),
        ("Rmb in millions", "CNY", "eps", "元"),
        ("千元", None, "operating_profit", "千元"),
        ("人民币亿元", None, "net_profit", "亿元"),
        ("Billions", "RMB", "ebitda", "十亿元"),
        ("USD (M)", "USD", "net_profit", "百万美元"),
        ("HK$m", None, "revenue", "百万港元"),
        ("$ mn", "HKD", "bps", "港元"),
        ("$ mn", None, "revenue", None),
        ("US$ mn", None, "dps", "美元"),
        ("€m", None, "net_profit", "百万欧元"),
        ("Rmb in millions", None, "gross_margin", "%"),
        (None, None, "roe", "%"),
        (None, "USD", "target_price", "美元"),
        ("港元/股", None, "target_price", "港元"),
        ("rows in lots", "USD", "revenue", None),
        ("millions", None, "revenue", None),
        (None, "CNY", "revenue", None),
        ("USD millions", "CNY", "revenue", None),
    ],
)
def test_normalize_forecast_unit(unit, currency, metric, expected):
    assert normalize_forecast_unit(unit, currency, metric) == expected


def _candidate(**overrides):
    return {
        "report_id": 1, "org_name": "甲机构", "publish_date": "2026-12-01", "title": "甲公司",
        "source": "structured", "has_document": True, "subject": "300866.SZ",
        "fact_type": "financial", "kind": "estimate", "period_source": "broker_estimate",
        "metric": "eps", "period": "FY2026E", "unit": "Rmb in millions", "currency": "CNY",
        "value": Decimal("1.25"), "confidence": None, "anchor": "p001b023", "rating": None,
        **overrides,
    }


@pytest.mark.parametrize(
    "subject",
    ["300866", "300866.SZ", "300866.SH", "300866.BJ", "300866 CH", "300866 C1",
     "300866 C2 Equity", "300866CH", "300866C2EQUITY", "甲公司"],
)
def test_matches_primary_subject(subject):
    rows, _ = merge_forecast_candidates([_candidate(subject=subject)], "300866.SZ", "甲公司")
    assert len(rows) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"subject": "China AI GPU"},
        {"subject": "3008660.SZ"},
        {"subject": "300866 行业"},
        {"subject": "300867.SZ"},
        {"subject": "0100.HK"},
        {"subject": "甲公司及同业"},
        {"fact_type": "revision"},
        {"fact_type": "valuation"},
        {"kind": "actual"},
        {"kind": "consensus"},
        {"kind": "previous"},
        {"period_source": "consensus"},
        {"period_source": "broker_previous"},
        {"fact_type": "target_price", "kind": "previous"},
        {"period": "FY2025A"},
        {"metric": "other"},
        {"unit": "unknown", "currency": None},
    ],
)
def test_nonqualifying_structured_facts_do_not_restore_v4(overrides):
    structured = _candidate(**overrides)
    v4 = _candidate(source="v4")
    assert merge_forecast_candidates([v4, structured], "300866.SZ", "甲公司") == ([], [])


def test_merges_sources_per_report_and_preserves_full_period_and_page():
    candidates = [
        _candidate(source="v4"),
        _candidate(),
        _candidate(period="FY2026Q1E", anchor="p013b002"),
        _candidate(period="FY2026H1E", period_source=None),
        _candidate(report_id=2, source="v4", has_document=False, period="2026E", unit="元"),
        _candidate(report_id=3, source="v4"),
        _candidate(fact_type="target_price", kind="current", period="NA", unit=None, currency="USD"),
        _candidate(fact_type="rating", rating="Overweight"),
    ]
    rows, ratings = merge_forecast_candidates(candidates, "300866.SZ", "甲公司")
    assert [
        (r["report_id"], r["source"], r["forecast_period"], r["forecast_unit"], r.get("page"))
        for r in rows
    ] == [
        (1, "structured", "2026E", "元", 1),
        (1, "structured", "2026Q1E", "元", 13),
        (1, "structured", "2026H1E", "元", 1),
        (2, "v4", "2026E", "元", None),
        (1, "structured", "NA", "美元", 1),
    ]
    assert "page" not in rows[3]
    assert rows[-1]["forecast_type"] == "target_price"
    assert rows[0]["forecast_value"] == Decimal("1.25")
    assert [(r["report_id"], r["rating"]) for r in ratings] == [(1, "Overweight")]


@pytest.mark.parametrize(
    ("unit", "metric", "expected"),
    [
        ("元人民币", "target_price", "元"),
        ("人民币元", "target_price", "元"),
        ("人民币", "eps", "元"),
        ("Rmb", "eps", "元"),
        ("CNY", "eps", "元"),
        ("百万元人民币", "revenue", "百万元"),
        ("百万人民币", "revenue", "百万元"),
        ("人民币百万元", "revenue", "百万元"),
        ("亿元人民币", "revenue", "亿元"),
        ("十亿元人民币", "revenue", "十亿元"),
        ("元/股", "eps", "元"),
        ("元人民币/股", "target_price", "元"),
        ("美元/股", "dps", "美元"),
        ("新台币/股", "dividend", "新台币"),
        ("台币", "eps", "新台币"),
        ("新台币元", "eps", "新台币"),
        ("NT$", "target_price", "新台币"),
        ("HK$", "target_price", "港元"),
        ("HKD", "target_price", "港元"),
        ("percent", "roe", "%"),
        ("%同比", "roe", "%同比"),
        ("% CAGR", "net_margin", "% CAGR"),
        ("点", "roe", "点"),
        ("便士", "target_price", "便士"),
        ("便士/股", "eps", "便士/股"),
        ("GBp", "target_price", "GBp"),
        ("GBP", "target_price", "英镑"),
        (None, "roe", None),
    ],
)
def test_v4_uses_normalized_unit_or_retains_the_original(unit, metric, expected):
    candidate = _candidate(source="v4", has_document=False, metric=metric, unit=unit)
    rows, _ = merge_forecast_candidates([candidate], "300866.SZ", "甲公司")
    assert rows[0]["forecast_unit"] == expected
    assert rows[0]["forecast_value"] == candidate["value"]


@pytest.mark.parametrize(
    ("early_value", "late_role", "expected_value", "expected_page"),
    [
        ("12.5", "primary", "12.5", 2),
        ("11.0", "primary", "12.5", 5),
        ("11.0", None, "11.0", 2),
    ],
)
def test_structured_duplicates_prefer_primary_value_and_earliest_citation(
    early_value, late_role, expected_value, expected_page,
):
    early = _candidate(metric="net_margin", anchor="p002b007", value=Decimal(early_value))
    late = _candidate(metric="net_margin", anchor="p005b005", value=Decimal("12.5"), table_role=late_role)
    for candidates in ([early, late], [late, early]):
        rows, _ = merge_forecast_candidates(candidates, "300866.SZ", "甲公司")
        assert [(r["forecast_value"], r["page"]) for r in rows] == [(Decimal(expected_value), expected_page)]


def test_v4_duplicates_share_one_row_after_normalizing_units():
    first = _candidate(source="v4", has_document=False, period="2026E", unit="元人民币")
    repeated = {**first, "unit": "元/股", "value": Decimal("2.25")}
    other_report = {**first, "report_id": 2}
    other_unit = {**first, "unit": "美元/股"}
    rows, _ = merge_forecast_candidates([first, repeated, other_report, other_unit], "300866.SZ", "甲公司")
    assert [(r["report_id"], r["forecast_unit"], r["forecast_value"]) for r in rows] == [
        (1, "元", Decimal("1.25")), (2, "元", Decimal("1.25")), (1, "美元", Decimal("1.25")),
    ]
