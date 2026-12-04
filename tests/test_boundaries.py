"""Fail when new code increases the explicitly tracked legacy dependency debt."""

import ast
from collections import Counter
import json
import re

from workflows.diagnostics.check_boundaries import check, new_violations, violations


def test_no_new_upward_imports_sql_or_stale_baseline_entries():
    assert check() == (Counter(), Counter())
    assert not new_violations()


def test_sql_runs_in_the_storage_layer_only(tmp_path):
    for layer in ("storage", "tools", "workflows"):
        (tmp_path / layer).mkdir()
    (tmp_path / "storage" / "repo.py").write_text(
        "def rows(pg):\n    return pg.fetch_all('SELECT 1')\n", encoding="utf-8")
    (tmp_path / "tools" / "adapter.py").write_text(
        "def run(pg, sql, queue):\n"
        "    pg.fetch_all(sql)\n"
        "    pg.cursor.execute(sql)\n"
        "    execute('DELETE FROM t')\n"
        "    queue.execute_batch(items)\n", encoding="utf-8")
    (tmp_path / "workflows" / "tests").mkdir()
    (tmp_path / "workflows" / "tests" / "test_x.py").write_text("pg.execute('SELECT 1')\n", encoding="utf-8")
    assert violations(tmp_path) == Counter({
        "tools/adapter.py -> fetch_all()": 1,
        "tools/adapter.py -> execute()": 2,      # attribute or bare name, whatever the text passed
    })


def test_production_never_imports_research(tmp_path):
    for layer in ("skills", "workflows", "lab"):
        (tmp_path / layer).mkdir()
    (tmp_path / "skills" / "rule.py").write_text("from lab.quant import v4_impulse\n", encoding="utf-8")
    (tmp_path / "workflows" / "job.py").write_text("import lab.studies.tranches\n", encoding="utf-8")
    (tmp_path / "lab" / "study.py").write_text("from skills.quant import prepare\n", encoding="utf-8")
    assert violations(tmp_path) == Counter({
        "skills/rule.py -> lab.quant": 1,
        "workflows/job.py -> lab.studies.tranches": 1,
    })


def test_a_baseline_entry_must_still_occur_at_its_recorded_count(tmp_path):
    root = tmp_path / "root"
    (root / "tools").mkdir(parents=True)
    (root / "tools" / "adapter.py").write_text("pg.execute('SELECT 1')\n", encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({
        "tools/adapter.py -> execute()": 2,
        "tools/gone.py -> fetch_all()": 1,
    }), encoding="utf-8")
    assert check(root, baseline) == (Counter(), Counter({
        "tools/adapter.py -> execute()": 1,     # recorded twice, occurs once
        "tools/gone.py -> fetch_all()": 1,      # the code is gone
    }))


def test_mcp_adapters_no_longer_embed_query_implementations(pytestconfig):
    root = pytestconfig.rootpath / "harness" / "mcp" / "tools"
    assert root.is_dir()
    forbidden = re.compile(
        r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\s", re.I
    )
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not forbidden.match(node.value), (path.name, node.lineno)


def test_report_and_industry_domains_do_not_regain_embedded_sql(pytestconfig):
    root = pytestconfig.rootpath
    forbidden = re.compile(
        r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\s", re.I
    )
    for name in (
        "skills/report/skill.py",
        "skills/beta_alpha/analysis/chain_analysis.py",
        "core/security.py",
    ):
        tree = ast.parse((root / name).read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not forbidden.match(node.value), (name, node.lineno)
