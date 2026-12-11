import json

import pytest

from evals.compare_report_periods import main as compare_periods
from skills.report.periods import parse_period, period_details
from skills.report.table_periods import period_value, subannual_axes


@pytest.mark.parametrize("label,expected", [
    ("2026E", ("FY2026E", "estimate")), ("FY26E", ("FY2026E", "estimate")), ("12/26e", ("FY2026E", "estimate")),
    ("2024A", ("FY2024A", "actual")), ("C4Q26E", ("FY2026Q4E", "estimate")), ("4/27E", ("FY2027E", "estimate")),
    ("12/25", ("FY2025", None)), ("CY2023", ("CY2023", None)), ("Oct-25", (None, None)), ("FY22", ("FY2022", None)),
    ("1Q26", ("FY2026Q1", None)), ("Q127", ("FY2027Q1", None)), ("Q4 27E", ("FY2027Q4E", "estimate")),
    ("2026Q1", ("FY2026Q1", None)), ("1QFY27", ("FY2027Q1", None)), ("F1Q27", ("FY2027Q1", None)),
    ("3QE26", ("FY2026Q3E", "estimate")), ("1H26E", ("FY2026H1E", "estimate")), ("Mar-26", ("FY2026Q1", None)),
    ("Sep-26A", ("FY2026Q3A", "actual")), ("H2 2026A", ("FY2026H2A", "actual")),
    ("2026 / Q1", ("FY2026Q1", None)), ("FY2026H2E", ("FY2026H2E", "estimate")),
    ("1Q25 A", ("FY2025Q1A", "actual")), ("4Q26E (new)", ("FY2026Q4E", "estimate")),
    ("FY Dec 2026e", ("FY2026E", "estimate")), ("FY'26", ("FY2026", None)),
    ("Q1 2025R", ("FY2025Q1", None)), ("FY27F", ("FY2027", None)),
    ("Q1", (None, None)), ("Q4 E", (None, None)), ("Mar", (None, None)), ("1H", (None, None)),
    ("2026Q5", (None, None)), ("3H2026", (None, None)), ("3QE26A", (None, None)),
    ("Q1 202", (None, None)), ("2026.12", (None, None)), ("Q1/Q2 2026", (None, None)), ("2026/27", (None, None)),
    ("2024/3 FY Act", ("FY2024A", "actual")), ("2026/3 FY Act", ("FY2026A", "actual")),
    ("2026/3 3Q Act", ("FY2026Q3A", "actual")), ("2026/3 4Q Act", ("FY2026Q4A", "actual")),
    ("2028 EBITDA", ("FY2028", None)), ("1/31/2026", ("FY2026", None)), ("2/31/2026", (None, None)),
    ("F'4Q27E", ("FY2027Q4E", "estimate")), ("Dec 2027e", ("FY2027E", "estimate")),
    ("Jan 2028e", ("FY2028E", "estimate")), ("Dec 2025", ("FY2025", None)), ("Jan 2026", ("FY2026", None)),
    ("2026/3A", ("FY2026A", "actual")), ("2027/3E", ("FY2027E", "estimate")), ("1 2/27E", ("FY2027E", "estimate")),
    ("Oct 2027e", ("FY2027E", "estimate")), ("2027 Full-year forecast", ("FY2027", None)),
    ("2026 YTD", ("FY2026", None)), ("4Q26 Guidance", ("FY2026Q4", None)), ("4Q28 (E)", ("FY2028Q4E", "estimate")),
    ("3Q26 (A)", ("FY2026Q3A", "actual")), ("FY Act", (None, None)), ("EBITDA (cons.)", (None, None)),
    ("3Q Act", (None, None)), ("Scout24", (None, None)), ("2027 and 2028", (None, None)),
])
def test_period_labels_become_comparable_keys(label, expected):
    assert parse_period(label) == expected


@pytest.mark.parametrize("label,expected", [
    ("2028/3 FY JPMe", ("FY2028", None, "broker_estimate")),
    ("2029/3 FY JPMo", ("FY2029", None, "broker_previous")),
    ("2027/3 4Q JPMo", ("FY2027Q4", None, "broker_previous")),
    ("2027/3 FY CoE", ("FY2027", None, "company_guidance")),
    ("FY28E (JPMe)", ("FY2028E", "estimate", "broker_estimate")),
    ("FY28E (cons.)", ("FY2028E", "estimate", "consensus")),
    ("4Q26E (JPMe)", ("FY2026Q4E", "estimate", "broker_estimate")),
    ("4Q26E (cons.)", ("FY2026Q4E", "estimate", "consensus")),
    ("4Q (cons.)", (None, None, None)),
])
def test_period_source_is_separate_from_the_key(label, expected):
    assert period_details(label) == expected


def test_comparison_reports_weighted_changes_and_signals_lost_labels(tmp_path, capsys):
    sample = tmp_path / "labels.json"
    sample.write_text(json.dumps([
        {"label": "4Q26E", "count": 7}, "2026/3 3Q Act", "Q127", "FY27E", "1Q26/27",
    ]), encoding="utf-8")
    assert compare_periods([str(sample)]) == 1
    changes = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(row["label"], row["change"]) for row in changes[:-1]] == [
        ("4Q26E", "fy_prefix"), ("2026/3 3Q Act", "changed"), ("Q127", "gained"), ("1Q26/27", "lost"),
    ]
    assert changes[-1] == {
        "labels": {"same": 1, "fy_prefix": 1, "changed": 1, "gained": 1, "lost": 1},
        "facts": {"same": 1, "fy_prefix": 7, "changed": 1, "gained": 1, "lost": 1},
    }


def test_fiscal_half_year_panel_uses_the_annual_close_but_keeps_labels_separate():
    cells = [
        ["Forecast", "12/25", "12/26E", "12/27E", ""],
        ["EPS", "0.02", "0.08", "0.10", ""],
        ["", "1 2/25", "6/26", "1 2/26E", ""],
        ["EPS", "0.03", "0.03", "0.03", "–"],
    ]
    rows, periods, boundaries = subannual_axes(cells, "", [])
    assert boundaries == [2] and rows[:2] == cells[:2]
    assert periods == {
        "1 2/25 [FY2025H2]": ("1 2/25", "FY2025H2"),
        "6/26 [FY2026H1]": ("6/26", "FY2026H1"),
        "1 2/26E [FY2026H2E]": ("1 2/26E", "FY2026H2E"),
    }
    assert rows[3] == cells[3]


def test_year_matrix_preserves_all_eight_raw_cells_and_their_markers():
    cells = [
        ["", "2026", "2027"],
        ["Q1", "0.35A", "0.41A"], ["Q2", "0.33A", "0.36A"],
        ["Q3", "0.32A", "0.37E"], ["Q4", "0.28A", "0.37E"],
    ]
    rows, periods, boundaries = subannual_axes(cells, "Quarterly Earnings Estimates", [])
    assert boundaries == [0]
    assert [key for _, key in periods.values()] == [
        "FY2026Q1A", "FY2027Q1A", "FY2026Q2A", "FY2027Q2A",
        "FY2026Q3A", "FY2027Q3E", "FY2026Q4A", "FY2027Q4E",
    ]
    assert rows[1][0] == "Quarterly Earnings Estimates"
    assert rows[1][1:] == ["0.35A", "0.41A", "0.33A", "0.36A", "0.32A", "0.37E", "0.28A", "0.37E"]
    assert period_value("0.37E", reconstructed=True) == "0.37"
    assert period_value("0.37E") == "0.37E"


def test_dates_without_a_matching_fiscal_close_or_with_ambiguous_alignment_are_left_as_printed():
    panel = [["", "10/26", "1/27E", "4/27E"], ["EPS", "", "1.04", "0.98", "1.00"]]
    unrelated = [["Annual", "1/26", "1/27E", "1/28E"], ["Revenue", "100", "200", "300"]]
    assert subannual_axes(panel, "", unrelated) == (panel, {}, [0])
    annual = [unrelated[0], ["EPS", "1", "2", "3"]]
    shifted = [panel[0], ["EPS", "", "1.04", "", "0.98", "1.00"]]
    assert subannual_axes(shifted, "", annual) == (shifted, {}, [0])
