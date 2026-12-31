"""The standard answers: derived from the filings' line items, complete and consistent."""
from datetime import date

import pytest

from evals.fin_cases import ALIASES, FIN_CASES, FILINGS

CASES = {case.id: case for case in FIN_CASES}


@pytest.mark.parametrize("target, margin", [
    (("贵州茅台", "2025-12-31"), 91.1796), (("贵州茅台", "2024-12-31"), 91.9312),
    (("五粮液", "2025-12-31"), 77.5418), (("宁德时代", "2025-12-31"), 26.2728),
    (("中际旭创", "2023-12-31"), 32.9923), (("中际旭创", "2024-12-31"), 33.8050),
    (("中际旭创", "2025-12-31"), 42.0356)])
def test_margins_follow_from_the_line_items(target, margin):
    from evals.fin_cases import figure
    assert round(figure("gross_margin", target), 4) == margin


def test_every_case_is_complete():
    assert len(CASES) == len(FIN_CASES)
    for case in FIN_CASES:
        expect = case.expect
        assert all(name in case.question and name in expect.aliases.values() for name, _ in expect.targets)
        assert set(expect.values) == (set() if expect.kind == "no_data" else set(expect.targets))
        assert (expect.reason is not None) == (expect.kind == "no_data")
    assert all(filing.announcement_id.isdigit() and filing.note for filing in FILINGS.values())
    spellings = [alias for names in ALIASES.values() for alias in names]
    assert len(spellings) == len(set(spellings))


def test_comparisons_name_the_winner_whatever_the_order():
    one, other = CASES["fin_cmp_maotai_wly"].expect, CASES["fin_cmp_wly_maotai"].expect
    assert one.targets == other.targets[::-1]
    assert (one.winner, one.difference) == (other.winner, other.difference)
    assert one.winner == "贵州茅台" and round(one.difference, 2) == 13.64
    second = CASES["fin_cmp_catl_zhongji"].expect
    assert second.winner == second.targets[1][0] == "中际旭创" and round(second.difference, 2) == 15.76


def test_trend_loss_restatement_and_expiry():
    assert CASES["fin_trend_zhongji"].expect.direction == "up"
    assert list(CASES["fin_vanke_loss"].expect.values.values()) == [-88556470495.64]
    restated = CASES["fin_wly_q1_restated"]
    assert list(restated.expect.values.values()) == [17085765657.95] and restated.known_issue
    undisclosed = CASES["fin_maotai_undisclosed"]
    assert not undisclosed.expired(date(2026, 12, 31)) and undisclosed.expired(date(2027, 1, 1))
    assert not CASES["fin_maotai_gm"].expired(date(2099, 1, 1))
