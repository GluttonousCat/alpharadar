import json

from evals import report_structure_eval as evaluation

GOLDEN = {"report_id": 7, "rating": ["OW", "Overweight"], "target_price": 88.0, "facts": [
    {"metric": "eps", "period": "FY2025", "value": -0.25, "kind": "actual"},
    {"metric": "eps", "period": "FY2026E", "value": 0.08, "kind": "estimate"},
], "variants": [{"metric": "eps", "period": "FY2026E", "value": 0.02, "kind": "consensus"}]}


def _stored(rating, price, anchors):
    return {"stats": {"calls": 4, "seconds": 12.5}, "doc": {
        "report": {"rating": rating, "target_price": price}, "thesis": {"key_points": anchors}, "catalysts": [], "risks": []}}


def _fact(metric, period, value, kind="estimate", fact_type="financial"):
    return {"metric": metric, "period": period, "value": value, "kind": kind, "fact_type": fact_type}


def test_numbers_count_by_metric_year_and_value_and_variants_are_not_mistakes():
    facts = [_fact("eps", "FY2025", -0.25, "actual"), _fact("eps", "FY2026E", 0.08), _fact("eps", "FY2026E", 0.02, "consensus"),
             _fact("eps", "FY2026E", 0.02, fact_type="revision"), _fact("eps", "FY2027E", 0.18), _fact("roe", "FY2026E", 4.3)]
    result = evaluation.score(GOLDEN, _stored({"current": "OW"}, {"current": 88.0}, [{"text": "一句话", "anchors": [{}]}]), facts,
                             [{"forecast_type": "eps", "forecast_period": "2026E", "forecast_value": 0.08},
                              {"forecast_type": "revenue", "forecast_period": "2026E", "forecast_value": 954.0}])
    assert result["golden_facts"] == 2
    assert result["structure"] == {"found": 2, "extra": 1, "recall": 1.0, "precision": 0.667}
    # The consensus variant and the roe row are outside the scored set; the 0.18 under FY2027E is a real extra.
    assert result["v4"] == {"found": 1, "extra": 0, "recall": 0.5, "precision": 1.0}
    assert (result["rating"], result["target_price"], result["key_points"], result["calls"], result["seconds"]) == (
        True, True, 1, 4, 12.5)
    other = evaluation.score(GOLDEN, _stored({"current": "Buy"}, {"current": 89.0}, []), [], [])
    assert (other["rating"], other["target_price"]) == (False, False)
    assert evaluation.score({**GOLDEN, "rating": None, "target_price": None}, _stored(None, None, []), [], [])["rating"] is None


def test_anchors_are_checked_ignoring_cell_separators():
    doc = {"thesis": {"key_points": [
        {"text": "增持", "anchors": [{"block": "p001b002", "quote": "Stock Rating: Overweight"}]},
        {"text": "目标价", "anchors": [{"block": "p001b003", "quote": "Price target HK$99.00"}, {"block": "p999b001", "quote": "x"}]}]}}
    blocks = {"p001b002": {"text": "Stock Rating | Overweight"}, "p001b003": {"text": "Price target | HK$88.00"}}
    assert evaluation.anchors_hold(doc, blocks) == (3, 1)


def test_the_golden_set_is_well_formed():
    golden = json.loads(evaluation.GOLDEN.read_text(encoding="utf-8"))
    assert len(golden) == 24 and len({entry["report_id"] for entry in golden}) == 24
    for entry in golden:
        assert entry["facts"] and all(f["kind"] in ("estimate", "actual") and f["value"] is not None for f in entry["facts"])
        assert all(evaluation._year(f["period"]) is not None for f in entry["facts"])


def test_quarters_halves_and_annual_values_match_their_own_periods():
    report = {**GOLDEN, "facts": [
        {"metric": "eps", "period": "FY2026E", "value": 1},
        {"metric": "eps", "period": "FY2026Q1", "value": 1},
        {"metric": "eps", "period": "FY2026Q2E", "value": 2},
        {"metric": "eps", "period": "FY2026H2E", "value": 3},
        {"metric": "eps", "period": "FY2026Q2E", "value": 4, "excluded": True},
    ]}
    result = evaluation.score(report, None, [
        _fact("eps", "FY2026Q1A", 1), _fact("eps", "FY2026Q3E", 2), _fact("eps", "FY2026Q2A", 2),
        _fact("eps", "FY2026H2E", 3), _fact("eps", "FY2026Q2E", 4),
    ], [{"forecast_type": "eps", "forecast_period": "CY2026A", "forecast_value": 1},
        {"forecast_type": "eps", "forecast_period": "2026Q2E", "forecast_value": 2}])
    assert result["structure"]["found"] == result["v4"]["found"] == 2
    assert result["structure"]["extra"] == 2
    assert result["by_period"]["structure"] == {
        "annual": {"golden_facts": 1, "found": 0, "recall": 0},
        "quarterly_half_year": {"golden_facts": 3, "found": 2, "recall": 0.667}}
    assert result["by_period"]["v4"]["quarterly_half_year"]["found"] == 1


def test_multiple_gold_targets_and_excluded_rows_and_report_recall():
    report = {**GOLDEN, "facts": [
        {"metric": "eps", "period": "FY2026Q1E", "value": 1, "note": "Reported", "label": "Q1", "unit": "$", "page": 2},
        {"metric": "eps", "period": "FY2026Q1E", "value": 2, "note": "Adjusted"},
        {"metric": "eps", "period": "FY2026Q1E", "value": 2, "note": "Diluted"},
    ], "excluded": [{"metric": "eps", "period": "FY2026Q1E", "value": 5}],
        "valuation": [{"method": "P/E", "period": "FY2026E", "multiple": 20}]}
    found = evaluation.score(report, None, [
        _fact("eps", "FY2026Q1E", 1), _fact("eps", "FY2026Q1E", 2), _fact("eps", "FY2026Q1E", 5),
        _fact("pe", "FY2026E", 20, fact_type="valuation"),
    ], [])
    missed = evaluation.score({**GOLDEN, "report_id": 8}, None, [], [])
    assert found["golden_facts"] == 3 and found["structure"]["found"] == 2 and found["structure"]["extra"] == 0
    totals = evaluation._summarize([found, missed], (0, 0))["structure"]
    assert (totals["fact_recall"], totals["report_recall"], totals["reports_hit"], totals["golden_reports"]) == (0.4, 0.5, 1, 2)
    assert totals["by_period"]["quarterly_half_year"]["report_recall"] == 1
    assert totals["by_period"]["annual"]["report_recall"] == 0


def test_audit_distinguishes_short_rating_table_row_breaks_and_legacy_revision_cells():
    doc = {
        "report": {"rating": {"current": "Buy", "anchors": [{"block": "rating", "quote": "BUY"}]}},
        "thesis": {"key_points": [
            {"anchors": [{"block": "preview", "quote": "Rating | Buy / Remains"},
                         {"block": "preview", "quote": "Rating / Buy / Remains"},
                         {"block": "preview", "quote": ""}]},
        ]},
        "revisions": [{"items": [{"series": [
            {"before": {"value_raw": "1.0"}, "after": {"value_raw": "2.0"},
             "anchors": [{"block": "cells", "quote": "1.0 | 2.0"}, {"block": "cells", "quote": "2.0"}]},
            {"before": {"value_raw": "3.0"}, "after": {"value_raw": "2.0"},
             "anchors": [{"block": "cells", "quote": "3.0 | 2.0"}]},
        ]}]}],
    }
    blocks = {
        "rating": {"text": "Buy"},
        "preview": {"kind": "table", "text": "Rating | Buy\nRemains"},
        "cells": {"kind": "table", "cells": [["EPS", "2.0", "5%", "1.0"], ["GAAP EPS", "3.0", "4.0"]]},
    }
    assert evaluation._audit_anchors(doc, blocks) == (7, [
        {"block": "preview", "quote": "Rating / Buy / Remains", "field": "thesis.key_points[0]"},
        {"block": "preview", "quote": "", "field": "thesis.key_points[0]"},
        {"block": "cells", "quote": "3.0 | 2.0", "field": "revisions[0].items[0].series[1]"},
    ])


def test_missing_facts_keep_locations_and_consume_duplicate_matches_once():
    first = {"metric": "eps", "period": "FY2027H1E", "value": 2, "page": 5, "table": "Adjusted EPS"}
    duplicate = {**first, "page": 6, "table": "Diluted EPS"}
    excluded = {**first, "value": 7, "excluded": True}
    report = {**GOLDEN, "facts": [first, duplicate, excluded]}
    scored = evaluation.score(report, None, [_fact("eps", "FY2027H1E", 2)], [])
    assert scored["missing_facts"] == [duplicate]
    assert scored["structure"]["found"] + len(scored["missing_facts"]) == scored["golden_facts"]
