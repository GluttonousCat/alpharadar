"""Every frozen golden case replays in full (recorded model and tools, no tokens) to the
answer it was recorded with: a change to the loop, routing or event handling that alters
what a recorded conversation produces shows up here. Re-record a case (python -m
evals.golden export --run <id>) when the change is intended."""
import pytest

from evals.golden import load_cases
from evals.replay import run_case

CASES = [case for case in load_cases() if (case.get("recording") or {}).get("llm")]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import tools.agent_runs as agent_runs
    monkeypatch.setattr(agent_runs, "new_recorder", lambda *a, **k: None)


@pytest.mark.skipif(not CASES, reason="evals/golden 里还没有录制的用例")
@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_golden_case_replays_to_its_recorded_answer(case):
    result = run_case(case, mode="full", strict=True)
    assert not result["drift"], result["error"]
    assert (result["answer"] or "").strip() == (case["recording"].get("final_text") or "").strip()
