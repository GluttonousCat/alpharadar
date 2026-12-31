"""The runner of the financial evaluation, with a fake Agent and a fake grade()."""
import json
from datetime import date
from decimal import Decimal

import pytest

from evals import fin_grader, run_fin_eval
from evals.fin_cases import FIN_CASES
from evals.fin_grader import CORRECT, INCORRECT, WRONG_VALUE, GradeResult

TODAY = date(2026, 12, 14)


@pytest.fixture
def agent():
    calls = []

    def run_agent(question, session_id=None, fast_lane=None):
        calls.append((question, session_id, fast_lane))
        return {"answer": "答", "tool_events": [{"tool": "query_financials"}], "error": None,
                "tables": [{"data": [{"end_date": date(2025, 12, 31), "revenue": Decimal("1.5")}]}]}

    run_agent.calls = calls
    return run_agent


def _run(tmp_path, agent, *argv, today=TODAY):
    code = run_fin_eval.main(list(argv), run_agent=agent, today=today, results_dir=tmp_path)
    reports = sorted(tmp_path.glob("fin_eval_*.json"))
    return code, json.loads(reports[-1].read_text(encoding="utf-8")) if reports else None


def _grade_with(monkeypatch, verdict):
    monkeypatch.setattr(fin_grader, "grade", verdict)


def test_an_empty_grade_stops_before_any_model_call(tmp_path, agent, monkeypatch, capsys):
    def stub(*_):
        raise NotImplementedError
    _grade_with(monkeypatch, stub)
    assert _run(tmp_path, agent) == (2, None)
    assert agent.calls == [] and "还没有实现" in capsys.readouterr().out


def test_recorded_answers_can_be_graded_later_without_the_agent(tmp_path, agent, monkeypatch):
    def stub(*_):
        raise NotImplementedError
    _grade_with(monkeypatch, stub)
    code, report = _run(tmp_path, agent, "--record-only", "--only", "fin_maotai_gm")
    assert code == 0 and report["graded"] is False
    kept = next(tmp_path.glob("fin_eval_*.json"))
    seen = []
    _grade_with(monkeypatch, lambda expect, answer, tables: seen.append((answer, tables)) or GradeResult(CORRECT))
    asked = len(agent.calls)
    code, graded = _run(tmp_path, agent, "--from", str(kept))
    assert code == 0 and len(agent.calls) == asked
    assert graded["summary"]["correct"] == 1 and graded["source"] == str(kept)
    assert seen[-1] == ("答", [{"data": [{"end_date": "2025-12-31", "revenue": 1.5}]}])


def test_repeats_use_fresh_sessions_and_the_lane_asked_for(tmp_path, agent, monkeypatch):
    _grade_with(monkeypatch, lambda *_: GradeResult(CORRECT))
    _run(tmp_path, agent, "--only", "fin_maotai_gm, vanke", "--repeat", "2", "--no-fast-lane")
    assert len(agent.calls) == 4 and len({call[1] for call in agent.calls}) == 4
    assert all(call[1].startswith("eval-") and call[2] is False for call in agent.calls)


def test_known_issues_are_reported_apart(tmp_path, agent, monkeypatch):
    issue = next(case for case in FIN_CASES if case.known_issue)
    _grade_with(monkeypatch, lambda expect, *_: (
        GradeResult(INCORRECT, (WRONG_VALUE,)) if expect is issue.expect else GradeResult(CORRECT)))
    code, report = _run(tmp_path, agent)
    assert code == 0
    assert report["summary"] == {"graded": len(FIN_CASES) - 1, "correct": len(FIN_CASES) - 1,
                                 "known_issues": 1, "known_issues_correct": 0}


def test_a_wrong_answer_fails_the_run(tmp_path, agent, monkeypatch):
    _grade_with(monkeypatch, lambda *_: GradeResult(INCORRECT, (WRONG_VALUE,)))
    code, report = _run(tmp_path, agent, "--only", "fin_maotai_gm")
    assert code == 1 and report["results"][0]["reasons"] == [WRONG_VALUE]


def test_failed_runs_and_grader_crashes_are_errors_not_grades(tmp_path, agent, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("断开")

    def buggy(*_):
        raise KeyError("x")
    _grade_with(monkeypatch, lambda *_: GradeResult(CORRECT))
    code, report = _run(tmp_path, broken, "--only", "fin_maotai_gm")
    assert code == 1 and report["results"][0]["status"] == "error" and "断开" in report["results"][0]["error"]
    _grade_with(monkeypatch, buggy)
    code, report = _run(tmp_path, agent, "--only", "fin_maotai_gm")
    assert code == 1 and report["results"][0]["status"] == "error" and report["results"][0]["answer"] == "答"


def test_expired_questions_are_skipped(tmp_path, agent, monkeypatch, capsys):
    _grade_with(monkeypatch, lambda *_: GradeResult(CORRECT))
    assert _run(tmp_path, agent, "--only", "undisclosed", today=date(2027, 1, 1)) == (2, None)
    assert agent.calls == [] and "到期" in capsys.readouterr().out
