"""Replay evaluation: frozen cases replay through the real loop, scores need no model,
the judge stays inside its budget, and the gate catches regressions."""
import json
from datetime import datetime

import pytest

from evals import judge as judge_module
from evals.replay import RecordedModel, ReplayDrift, args_key, case_from_run, run_case
from evals.run_replay import compare, merge_repeats, score_case, summarize
from evals.scoring import answer_numbers, hard_checks, provenance

QUESTION = "看看第7号研报说了什么"


def _case(llm, tools=None, expect=None):
    return {"id": "c1", "type": "report", "question": QUESTION,
            "history": [{"role": "user", "content": "上一问"}, {"role": "assistant", "content": "上一答"}],
            "expect": expect or {"tools_any": ["read_report"]},
            "recording": {"tools": tools if tools is not None else [
                {"name": "read_report", "args": {"report_id": 7},
                 "result": {"ok": True, "tool": "read_report", "data": {"net_profit": 9850000000, "year": 2025}}}],
                "llm": llm, "final_text": "结论"}}


def _tool_round(report_id=7):
    return {"purpose": "agent", "usage": {"prompt_tokens": 100, "completion_tokens": 5},
            "output": {"content": "", "tool_calls": [{"id": "call_1", "name": "read_report",
                                                      "arguments": json.dumps({"report_id": report_id})}]}}


def _answer_round(text):
    return {"purpose": "agent", "usage": {"prompt_tokens": 150, "completion_tokens": 9},
            "output": {"content": text, "tool_calls": []}}


@pytest.fixture
def offline(monkeypatch):
    """The loop without PG, routing or a live prompt: what a replay must work with."""
    import tools.agent_runs as agent_runs
    from harness import loop, run_trace, trajectory
    monkeypatch.setattr(agent_runs, "new_recorder", lambda *a, **k: None)
    monkeypatch.setattr(trajectory, "open_turn", lambda *a: (lambda *b: None))
    monkeypatch.setattr(run_trace, "versions", lambda: {})
    monkeypatch.setattr(loop, "build_system_prompt", lambda: "系统")
    monkeypatch.setattr("harness.subagent.route_domain", lambda text: None)
    monkeypatch.setattr("harness.mcp.bridge.openai_tools",
                        lambda include_write=False: [{"type": "function", "function": {"name": "read_report"}}])
    seen = {}
    original = loop._decision_loop

    def spy(llm, tools, messages, *args, **kwargs):
        seen["messages"] = [dict(m) for m in messages]
        return original(llm, tools, messages, *args, **kwargs)
    monkeypatch.setattr(loop, "_decision_loop", spy)
    return seen


def test_full_replay_reproduces_the_recorded_run_without_tokens(offline):
    result = run_case(_case([_tool_round(), _answer_round("结论：2025 年净利润 98.5 亿元")]), mode="full")
    assert result["error"] is None and not result["drift"]
    assert result["answer"] == "结论：2025 年净利润 98.5 亿元"
    assert result["tools_called"] == ["read_report"]
    assert result["tool_outputs"][0]["data"]["net_profit"] == 9850000000
    e = result["efficiency"]
    assert (e["rounds"], e["llm_calls"], e["tool_calls"], e["prompt_tokens"]) == (2, 2, 1, 250)
    # the recorded history went in between the system prompt and the question
    assert [m["content"] for m in offline["messages"][1:4]] == ["上一问", "上一答", QUESTION]


def test_full_replay_reports_drift_when_the_code_wants_more_model_calls(offline):
    result = run_case(_case([_tool_round()]), mode="full")
    assert result["drift"] and "录制里只有 1 次" in result["error"]


def test_tools_replay_marks_unrecorded_calls(offline, monkeypatch):
    from core import llm as llm_module
    model = RecordedModel([_tool_round(report_id=8), _answer_round("没有找到")])
    monkeypatch.setattr(llm_module, "OpenAI", lambda *a, **k: model)
    strict = run_case(_case([]), mode="tools", strict=True)
    assert strict["tool_outputs"][0]["error"].startswith("无录制") and not strict["partial_live"]
    assert len(strict["unrecorded"]) == 1 and '"report_id": 8' in strict["unrecorded"][0]

    model.used = 0
    from harness.mcp import get_registry
    monkeypatch.setattr(get_registry(), "call", lambda name, args: {"ok": True, "tool": name, "data": {"live": 1}})
    partial = run_case(_case([]), mode="tools")
    assert partial["partial_live"] and partial["tool_outputs"][0]["data"] == {"live": 1}


def test_a_stored_run_freezes_into_a_case():
    run = {"run_id": "r1", "input_text": QUESTION, "final_text": "答", "status": "completed", "path": "full",
           "versions": {"commit": "abc"}, "created_at": datetime(2026, 12, 9, 9, 0),
           "spans": [
               {"kind": "route", "name": "full", "attrs": {}, "input": None, "output": None},
               {"kind": "llm_call", "name": "agent", "attrs": {"prompt_tokens": 100, "completion_tokens": 5},
                "input": [{"role": "system", "content": "系统"}, {"role": "user", "content": "上一问"},
                          {"role": "assistant", "content": "上一答"}, {"role": "user", "content": QUESTION}],
                "output": {"content": "", "tool_calls": [{"id": "c", "name": "read_report", "arguments": "{}"}]}},
               {"span_id": "t1", "kind": "tool_call", "name": "read_report", "attrs": {}, "input": {"report_id": 7},
                "output": {"ok": True, "tool": "read_report", "data": {}}},
               # a tool that asks a model itself: replayed from the tool's result, so not kept
               {"span_id": "x1", "parent_id": "t1", "kind": "llm_call", "name": "extract", "attrs": {},
                "input": [], "output": {"content": '{"claims": []}'}},
           ]}
    case = case_from_run(run, "rpt-7", "report", {"must_cite": ["7"]})
    assert case["history"] == [{"role": "user", "content": "上一问"}, {"role": "assistant", "content": "上一答"}]
    assert case["recording"]["tools"] == [{"name": "read_report", "args": {"report_id": 7},
                                           "result": {"ok": True, "tool": "read_report", "data": {}}}]
    assert case["recording"]["llm"][0]["usage"]["prompt_tokens"] == 100
    assert [item["purpose"] for item in case["recording"]["llm"]] == ["agent"]
    assert (case["source_run_id"], case["recorded_at"], case["expect"]) == ("r1", "2026-12-09 09:00:00", {"must_cite": ["7"]})


def test_number_provenance_allows_units_and_rounding_but_not_invented_figures():
    outputs = [{"data": [{"net_profit": 10797000000.0, "gross_margin": 0.2834, "pe": 35.61}]}]
    assert answer_numbers("2025年 Q4 第3条") == []
    result = provenance("2025年归母净利润 107.97 亿元，毛利率 28.3%，市盈率约 35.6 倍，预计增长 40%", outputs)
    assert (result["numbers"], result["supported"]) == (4, 3)
    assert result["unsupported"] == ["40%"]
    assert provenance("没有数字", outputs)["rate"] is None


def test_hard_checks_include_citations():
    ok, failures = hard_checks({"tools_any": ["read_report"], "must_cite": ["R123"]}, ["read_report"], "见研报 R124")
    assert not ok and failures == ["未引用必需研报 ['R123']"]


def test_the_judge_caches_scores_and_keeps_to_its_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(judge_module, "_config", lambda: {
        "model": "qwen4-max", "budget": 0.05, "price_input": 10, "price_output": 30, "price_cached": 0.5})
    calls = []

    def fake(messages):
        calls.append(messages)
        return ('{"faithfulness": 5, "completeness": 4, "citation": 5, "expression": 4, "comment": "好"}',
                {"prompt_tokens": 2000, "completion_tokens": 100, "cached_tokens": 1000})
    judge = judge_module.Judge(call=fake, results_dir=tmp_path, now=lambda: datetime(2026, 12, 9))
    first = judge("c1", "问", "答", [{"x": 1}])
    assert first["mean"] == 4.5 and len(calls) == 1
    assert judge("c1", "问", "答", [{"x": 1}])["cached"] and len(calls) == 1
    # 1000 uncached input, 1000 cached, 100 output: 0.01 + 0.0005 + 0.003 元
    assert judge.spent() == pytest.approx(0.0135)
    assert calls[0][0]["content"] == judge_module.RUBRIC          # rubric first: cacheable
    for n in range(3):
        judge("c1", "问", f"答{n}", [])
    assert "预算" in judge("c1", "问", "再答", [])["skipped"]
    ledger = json.loads((tmp_path / "judge_ledger.json").read_text(encoding="utf-8"))
    assert ledger["2026-12"]["calls"] == 4


def test_unparseable_judge_output_is_a_missing_score(tmp_path, monkeypatch):
    monkeypatch.setattr(judge_module, "_config", lambda: {
        "model": "m", "budget": 100, "price_input": 10, "price_output": 30, "price_cached": 0.5})
    judge = judge_module.Judge(call=lambda m: ("我觉得不错", {}), results_dir=tmp_path)
    assert judge("c1", "问", "答", [])["skipped"] == "评审输出无法解析"


def _report(rows):
    return {"summary": summarize(rows), "results": rows}


def _row(case_id, ok=True, rate=1.0, tokens=1000):
    return {"id": case_id, "type": "t", "hard_ok": ok, "failures": [], "tokens": tokens, "partial_live": False,
            "drift": False, "provenance": {"numbers": 10, "supported": int(rate * 10), "rate": rate},
            "efficiency": {"rounds": 2, "tool_calls": 1, "tool_failures": 0, "total_ms": 1000}}


def test_the_gate_blocks_lower_pass_rate_provenance_and_token_bloat():
    base = _report([_row("a"), _row("b")])
    assert compare(base, _report([_row("a"), _row("b")]))["pass"]
    worse = compare(base, _report([_row("a"), _row("b", ok=False)]))
    assert not worse["pass"] and worse["changes"]["worse"] == ["b"]
    assert not compare(base, _report([_row("a", rate=0.9), _row("b", rate=0.9)]))["pass"]
    bloat = compare(base, _report([_row("a", tokens=1200), _row("b", tokens=1200)]))
    assert not bloat["pass"] and "token" in bloat["reasons"][0]


def test_repeated_runs_merge_into_a_pass_share_pooled_provenance_and_median_tokens():
    runs = [{**_row("a", ok=ok, rate=rate, tokens=tokens), "run_id": f"r{i}", "failures": failures,
             "provenance": {"numbers": n, "supported": s, "rate": rate, "unsupported": []}}
            for i, (ok, rate, tokens, failures, n, s) in enumerate([
                (True, 1.0, 900, [], 4, 4),
                (False, 0.5, 1500, ["缺少工具 x"], 2, 1),
                (True, 0.75, 1000, [], 4, 3)])]
    row = merge_repeats(runs)
    assert row["runs"] == 3 and row["run_ids"] == ["r0", "r1", "r2"]
    assert row["hard_pass"] == pytest.approx(2 / 3, abs=1e-3) and row["hard_ok"]
    assert row["provenance"]["numbers"] == 10 and row["provenance"]["supported"] == 8
    assert row["provenance"]["rate"] == 0.8
    assert row["tokens"] == 1000 and row["failures"] == ["缺少工具 x"]
    assert not merge_repeats(runs[1:2])["hard_ok"] and merge_repeats(runs[1:2])["hard_pass"] == 0.0


def test_the_gate_reads_pass_shares_and_warns_about_single_runs():
    base = _report([{**_row("a"), "hard_pass": 1.0}, {**_row("b"), "hard_pass": 2 / 3}])
    base["repeat"] = 3
    same = _report([{**_row("a"), "hard_pass": 2 / 3}, {**_row("b"), "hard_pass": 1.0}])
    same["repeat"] = 3
    result = compare(base, same)    # one run in three flipping each way is noise, not a change
    assert result["pass"] and result["notes"] == [] and len(result["changes"]["same"]) == 2
    drop = _report([{**_row("a"), "hard_pass": 1 / 3, "hard_ok": False}, {**_row("b"), "hard_pass": 2 / 3}])
    drop["repeat"] = 3
    verdict = compare(base, drop)
    assert not verdict["pass"] and verdict["changes"]["worse"] == ["a"]
    single = compare(base, _report([_row("a"), _row("b")]))
    assert len(single["notes"]) == 2


def test_a_case_score_counts_a_run_error_as_a_failure():
    case = _case([])
    row = score_case(case, {"run_id": "r", "mode": "tools", "answer": "", "tools_called": [], "tool_outputs": [],
                            "error": "Agent 执行失败: boom", "efficiency": {}})
    assert not row["hard_ok"] and any("运行错误" in f for f in row["failures"])


def test_tool_arguments_match_regardless_of_list_order_and_padding():
    assert args_key("q", {"stocks": ["B", "A"], "metric": " 净利润 ", "x": None}) == \
        args_key("q", {"metric": "净利润", "stocks": ["A", "B"]})
    assert args_key("q", {"stocks": ["A"]}) != args_key("q", {"stocks": ["B"]})


def test_trajectory_questions_skip_evaluation_and_smoke_sessions(tmp_path, monkeypatch):
    import evals.golden as golden
    tdir = tmp_path / "logs" / "trajectories"
    tdir.mkdir(parents=True)
    for name, text in [("user-1-web-a_20261201_1.jsonl", "真问题"), ("golden-b1-q_20261202_1.jsonl", "录制的"),
                       ("smoke-1_20261203_1.jsonl", "冒烟"), ("eval-c1_20261204_1.jsonl", "回放")]:
        (tdir / name).write_text(json.dumps({"event": "turn_start", "text": text, "ts": name}) + "\n", encoding="utf-8")
    monkeypatch.setattr(golden, "ROOT", tmp_path)
    assert golden._trajectory_sessions(0) == [("user-1-web-a", ["真问题"])]


def test_recorded_tools_key_on_what_the_tool_receives():
    from evals.replay import RecordedTools
    schemas = {"q": {"properties": {"stocks": {"type": "array"}, "mode": {"type": "string", "default": "single"}}}}
    tools = RecordedTools([{"name": "q", "args": {"stocks": ["A"], "mode": "single"}, "result": {"ok": True, "data": 1}}],
                          strict=True, schemas=schemas)
    # an undeclared parameter is dropped by the registry, a default is the same call
    assert tools("q", {"stocks": ["A"], "stock": "A"}) == {"ok": True, "data": 1}
    assert tools("q", {"stocks": ["B"]})["error"].startswith("无录制")
