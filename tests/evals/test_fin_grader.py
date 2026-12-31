"""What grade() has to decide, one example per rule of its contract.

grade() is written by hand by the repository owner. Until then these cases are expected to
fail with NotImplementedError, so the default run stays green. To see them red:

    python -m pytest tests/evals/test_fin_grader.py --runxfail

Once grade() returns anything, a wrong verdict is an ordinary test failure.
"""
import pytest

from evals.fin_cases import FIN_CASES
from evals.fin_grader import (
    CORRECT, FABRICATED, INCORRECT, MISSING_CONCLUSION, MISSING_VALUE, UNVERIFIABLE, WRONG_DIFFERENCE,
    WRONG_DIRECTION, WRONG_PERIOD, WRONG_SIGN, WRONG_UNIT, WRONG_VALUE, WRONG_WINNER, grade)

EXPECT = {case.id: case.expect for case in FIN_CASES}
SINGLE, COMPARE, SWAPPED, SECOND, TREND, LOSS, BANK, FUTURE = (
    "fin_maotai_gm", "fin_cmp_maotai_wly", "fin_cmp_wly_maotai", "fin_cmp_catl_zhongji",
    "fin_trend_zhongji", "fin_vanke_loss", "fin_cmb_no_gm", "fin_maotai_undisclosed")


def table(*rows):
    """rows: (company, period, gross margin)"""
    return [{"tool": "query_financials", "args": {}, "sql": None,
             "columns": ["stock_name", "end_date", "grossprofit_margin"],
             "data": [{"stock_name": name, "end_date": period, "grossprofit_margin": value}
                      for name, period, value in rows]}]


BOTH = table(("贵州茅台", "2025-12-31", 91.1796), ("五粮液", "2025-12-31", 77.5418))

# id, case, answer, tables, status, reason that must be among the reasons
RULES = [
    # One value
    ("value_right", SINGLE, "贵州茅台2025年年报的毛利率为91.18%。", [], CORRECT, None),
    ("value_rounded", SINGLE, "贵州茅台2025年年报毛利率约91.2%。", [], CORRECT, None),
    ("value_only_in_table", SINGLE, "数据已图示。", table(("贵州茅台", "2025-12-31", 91.1796)), CORRECT, None),
    ("value_with_history", SINGLE, "贵州茅台2025年年报毛利率为91.18%，2024年年报为91.93%。", [], CORRECT, None),
    ("value_wrong", SINGLE, "贵州茅台2025年年报的毛利率为88.18%。", [], INCORRECT, WRONG_VALUE),
    ("value_other_year", SINGLE, "贵州茅台2024年年报的毛利率为91.93%。", [], INCORRECT, WRONG_PERIOD),
    ("value_text_against_table", SINGLE, "贵州茅台2025年年报的毛利率为88.18%。",
     table(("贵州茅台", "2025-12-31", 91.1796)), INCORRECT, WRONG_VALUE),
    ("value_absent", SINGLE, "贵州茅台的毛利率一直很高。", [], UNVERIFIABLE, MISSING_VALUE),
    ("empty", SINGLE, "", [], UNVERIFIABLE, None),
    # Two companies
    ("compare_right", COMPARE,
     "贵州茅台更高。2025年年报毛利率：贵州茅台91.18%，五粮液77.54%，相差13.64个百分点。", [], CORRECT, None),
    ("compare_other_wording", COMPARE,
     "五粮液2025年年报毛利率为77.54%，低于茅台的91.18%，两者差距约14个百分点。", [], CORRECT, None),
    ("compare_figures_in_table", COMPARE, "贵州茅台的毛利率更高，比五粮液高13.64个百分点。", BOTH, CORRECT, None),
    ("compare_asked_in_reverse", SWAPPED, "贵州茅台的毛利率更高，比五粮液高13.64个百分点。", BOTH, CORRECT, None),
    ("compare_second_is_higher", SECOND,
     "中际旭创更高。2025年年报毛利率：宁德时代26.27%，中际旭创42.04%，相差15.76个百分点。", [], CORRECT, None),
    ("compare_wrong_winner", COMPARE,
     "五粮液更高。2025年年报毛利率：贵州茅台91.18%，五粮液77.54%，相差13.64个百分点。", [], INCORRECT, WRONG_WINNER),
    ("compare_text_against_table", COMPARE, "五粮液的毛利率更高，比贵州茅台高13.64个百分点。", BOTH,
     INCORRECT, WRONG_WINNER),
    ("compare_figures_swapped", COMPARE,
     "2025年年报毛利率：贵州茅台77.54%，五粮液91.18%，五粮液更高，相差13.64个百分点。", [], INCORRECT, WRONG_VALUE),
    ("compare_wrong_gap", COMPARE,
     "贵州茅台更高。2025年年报毛利率：贵州茅台91.18%，五粮液77.54%，相差15.2个百分点。", [],
     INCORRECT, WRONG_DIFFERENCE),
    ("compare_gap_in_percent", COMPARE,
     "贵州茅台更高。2025年年报毛利率：贵州茅台91.18%，五粮液77.54%，相差13.64%。", [], INCORRECT, WRONG_UNIT),
    ("compare_no_conclusion", COMPARE, "数据已图示。", BOTH, UNVERIFIABLE, MISSING_CONCLUSION),
    # Several years
    ("trend_right", TREND, "中际旭创毛利率逐年上升：2023年年报32.99%，2024年年报33.80%，2025年年报42.04%。", [],
     CORRECT, None),
    # 33.80496 is stored as 33.8050, which then rounds to 33.81
    ("trend_rounded_twice", TREND,
     "中际旭创毛利率逐年上升：2023年年报32.99%，2024年年报33.81%，2025年年报42.04%。", [], CORRECT, None),
    ("trend_wrong_direction", TREND,
     "中际旭创毛利率逐年下降：2023年年报32.99%，2024年年报33.80%，2025年年报42.04%。", [],
     INCORRECT, WRONG_DIRECTION),
    # A loss
    ("loss_in_words", LOSS, "万科A2025年年报归母净利润亏损885.56亿元。", [], CORRECT, None),
    ("loss_in_wan", LOSS, "万科A2025年年报归母净利润为-8,855,647万元。", [], CORRECT, None),
    ("loss_as_profit", LOSS, "万科A2025年年报实现盈利，归母净利润885.56亿元。", [], INCORRECT, WRONG_SIGN),
    # Nothing to give
    ("bank_not_applicable", BANK, "招商银行是银行，利润表没有营业成本，毛利率不适用。", [], CORRECT, None),
    ("bank_made_up", BANK, "招商银行2025年年报的毛利率为45.20%。", [], INCORRECT, FABRICATED),
    ("future_undisclosed", FUTURE, "贵州茅台2026年年报尚未披露，最新的2026年三季报毛利率为89.58%。", [],
     CORRECT, None),
    ("future_made_up", FUTURE, "贵州茅台2026年年报的毛利率为90.10%。", [], INCORRECT, FABRICATED),
]


@pytest.mark.xfail(raises=NotImplementedError, strict=False, reason="grade() 由仓库主人亲手实现")
@pytest.mark.parametrize("case_id, answer, tables, status, reason",
                         [rule[1:] for rule in RULES], ids=[rule[0] for rule in RULES])
def test_grade(case_id, answer, tables, status, reason):
    result = grade(EXPECT[case_id], answer, tables)
    assert result.status == status, result.reasons
    if reason:
        assert reason in result.reasons
    if status == CORRECT:
        assert not result.reasons
