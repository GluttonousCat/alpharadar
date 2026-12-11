# -*- encoding: utf-8 -*-
"""
Report structure evaluator (v1.1)

Scores the structured documents stored in fin.report_doc against a golden set of facts read
by hand from the reports (evals/datasets/report_structure_golden.json), and scores what the
earlier extraction (v4, fin.report_forecast) found in the same reports for comparison.

Nothing calls a model: the reports must already be structured. The check is independent of
the pipeline in what it measures, not in what it reads: it reads the stored document and the
stored facts, and it looks every anchor up again in the stored parse.

Usage (from project root):
    .venv\\Scripts\\python.exe -m evals.report_structure_eval              # every golden report
    .venv\\Scripts\\python.exe -m evals.report_structure_eval --ids 19624  # a few

Report: evals/results/report_structure_eval_<ts>.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from skills.report.anchors import flat_quote, matching_quote

GOLDEN = ROOT / "evals" / "datasets" / "report_structure_golden.json"
_YEAR = re.compile(r"FY\s?(\d{4}|\d{2})|(?:19|20)\d{2}")
_SUBANNUAL = re.compile(r"(?:FY|CY)?((?:19|20)\d{2})\s*[-/]?\s*(Q[1-4]|H[12])([EA])?")


def _year(period) -> int | None:
    found = _YEAR.search(str(period or "").upper())
    if not found:
        return None
    digits = found.group(1) or found.group(0)
    return int(digits) if len(digits) == 4 else 2000 + int(digits)


def _key(metric, period, value):
    label = str(period or "").strip().upper()
    subannual = _SUBANNUAL.fullmatch(label)
    if subannual:
        year, span, suffix = subannual.groups()
        period_key = f"FY{year}{span}{'E' if suffix == 'E' else ''}"
    else:
        period_key = _year(label)
    return metric, period_key, round(float(value), 4)


def _golden_keys(items) -> Counter:
    return Counter(_key(f["metric"], f["period"], f["value"]) for f in items
                   if f.get("period") and f.get("value") is not None)


def _by_period(want, matched) -> dict:
    return {
        name: {"golden_facts": sum(count for key, count in want.items() if isinstance(key[1], period_type)),
               "found": sum(count for key, count in matched.items() if isinstance(key[1], period_type))}
        for name, period_type in (("annual", int), ("quarterly_half_year", str))
    }


def _recall(found, total):
    return round(found / total, 3) if total else None


def anchors_hold(doc, blocks) -> tuple[int, int]:
    """Return the number of checked and supported anchors."""
    checked, failed = _audit_anchors(doc, blocks)
    return checked, checked - len(failed)


def _audit_anchors(doc, blocks) -> tuple[int, list]:
    checked, failed = 0, []
    for field, finding in _anchored(doc):
        for anchor in finding.get("anchors") or []:
            block_id, quote = anchor.get("block"), anchor.get("quote")
            checked += 1
            rating = finding.get("current") if field == "report.rating" else None
            if matching_quote(quote, blocks.get(block_id), rating=rating,
                              table_values=_anchor_values(field, finding, quote)) is None:
                failed.append({"block": block_id, "quote": quote, "field": field})
    return checked, failed


def _anchor_values(field, finding, quote) -> tuple:
    if field.startswith(("financials[", "valuation.tables[")) and "value_raw" in finding:
        return (finding["value_raw"],)
    if field.startswith("revisions[") and "before" in finding and "after" in finding:
        before, after = finding["before"]["value_raw"], finding["after"]["value_raw"]
        # Earlier extractors stored both cells as one quote, in before/after order.
        if quote == f"{before} | {after}":
            return before, after
        return (before if quote == before else after,)
    return ()


def _anchored(node, field=""):
    """Yield findings with their document paths, including list indices."""
    if isinstance(node, dict):
        if "anchors" in node:
            yield field, node
        for key, value in node.items():
            if key != "anchors":
                path = f"{field}.{key}" if field else key
                yield from _anchored(value, path)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from _anchored(item, f"{field}[{index}]")


def _same_rating(found, wanted) -> bool:
    wanted = wanted if isinstance(wanted, list) else [wanted]
    return flat_quote(found).casefold() in [flat_quote(name).casefold() for name in wanted]


def _missing_facts(gold, matched) -> list:
    # Equal keys consume matches in golden order, just as the aggregate counts each key.
    remaining = matched.copy()
    missing = []
    for fact in gold:
        if not fact.get("period") or fact.get("value") is None:
            continue
        key = _key(fact["metric"], fact["period"], fact["value"])
        if remaining[key]:
            remaining[key] -= 1
        else:
            missing.append({**{field: fact.get(field) for field in ("metric", "period", "value", "page", "table")},
                            **{field: fact[field] for field in ("label", "note") if field in fact}})
    return missing


def score(golden: dict, stored: dict | None, facts: list, earlier: list) -> dict:
    """Score each gold fact once. Annual figures compare by year, quarterly and half-year
    figures by their full period. Variants and excluded figures do not affect recall."""
    gold = [fact for fact in golden["facts"] if not fact.get("excluded")]
    excluded = [fact for fact in golden["facts"] if fact.get("excluded")] + (golden.get("excluded") or [])
    want = _golden_keys(gold)
    metrics = {key[0] for key in want}
    mine = [fact for fact in facts if fact["fact_type"] in ("financial", "revision")
            and fact["metric"] in metrics and fact["kind"] in ("estimate", "actual") and fact["value"] is not None]
    old = [row for row in earlier if row["forecast_type"] in metrics and row["forecast_value"] is not None]
    allowed = want.keys() | _golden_keys(golden.get("variants") or []).keys() | _golden_keys(excluded).keys()
    result = {"report_id": golden["report_id"], "golden_facts": want.total(), "by_period": {}}
    for name, rows, metric, period, value in (("structure", mine, "metric", "period", "value"),
                                              ("v4", old, "forecast_type", "forecast_period", "forecast_value")):
        keys = Counter(_key(row[metric], row[period], row[value]) for row in rows)
        matched = keys & want
        if name == "structure":
            result["missing_facts"] = _missing_facts(gold, matched)
        found, extra = matched.total(), len(keys.keys() - allowed)
        result[name] = {"found": found, "extra": extra, "recall": _recall(found, want.total()),
                        "precision": _recall(found, found + extra) if keys.keys() & allowed else None}
        result["by_period"][name] = {
            period_name: {**counts, "recall": _recall(counts["found"], counts["golden_facts"])}
            for period_name, counts in _by_period(want, matched).items()
        }
    doc = (stored or {}).get("doc") or {}
    rating = ((doc.get("report") or {}).get("rating") or {}).get("current")
    wanted_rating = golden.get("rating")
    result["rating"] = None if wanted_rating is None else bool(rating) and _same_rating(rating, wanted_rating)
    price = ((doc.get("report") or {}).get("target_price") or {}).get("current")
    want_price = golden.get("target_price")
    result["target_price"] = None if want_price is None else price is not None and abs(price - want_price) < 0.005
    result["key_points"] = len((doc.get("thesis") or {}).get("key_points") or [])
    result["catalysts"] = len(doc.get("catalysts") or [])
    result["risks"] = len(doc.get("risks") or [])
    result["calls"] = ((stored or {}).get("stats") or {}).get("calls")
    stats = (stored or {}).get("stats") or {}
    result["seconds"] = stats.get("seconds")
    result["table_reads"] = stats.get("table_reads") or []
    return result


def _aggregate(scores):
    facts_found = sum(row["found"] for row in scores)
    facts_total = sum(row["golden_facts"] for row in scores)
    reports_hit = sum(row["found"] > 0 for row in scores)
    reports_total = sum(row["golden_facts"] > 0 for row in scores)
    return {"found": facts_found, "golden_facts": facts_total,
            "fact_recall": _recall(facts_found, facts_total),
            "reports_hit": reports_hit, "golden_reports": reports_total,
            "report_recall": _recall(reports_hit, reports_total)}


def _summarize(results, anchors):
    scored = [r for r in results if r["golden_facts"]]
    total = {
        "reports": len(results), "structured": sum(1 for r in results if r["calls"]),
        "golden_facts": sum(r["golden_facts"] for r in scored),
        "anchors": {"checked": anchors[0], "holding": anchors[1]},
    }
    for name in ("structure", "v4"):
        counts = _aggregate([{**r[name], "golden_facts": r["golden_facts"]} for r in scored])
        extra = sum(r[name]["extra"] for r in scored)
        by_period = {period: _aggregate([r["by_period"][name][period] for r in scored])
                     for period in ("annual", "quarterly_half_year")}
        total[name] = {**counts, "extra": extra, "recall": counts["fact_recall"],
                       "precision": _recall(counts["found"], counts["found"] + extra), "by_period": by_period}
    for field in ("rating", "target_price"):
        judged = [r[field] for r in results if r[field] is not None]
        total[field] = {"ok": sum(judged), "judged": len(judged)}
    return total


def main(argv=None):
    from core.config import get_config

    get_config()
    from tools.finance import report_catalog, report_doc, report_parse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ids", nargs="*", type=int, help="only these reports")
    args = parser.parse_args(argv)
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    results, anchors = [], [0, 0]
    for entry in golden:
        report_id = entry["report_id"]
        if args.ids and report_id not in args.ids:
            continue
        stored = report_doc.load_doc(report_id)
        facts = report_doc.load_facts(report_id)
        earlier = report_catalog.forecasts_of([report_id])
        parse = report_parse.load_parse(report_id)
        result = score(entry, stored, facts, earlier)
        blocks = {b["id"]: b for p in (parse or {}).get("parse_json") or [] for b in p["blocks"]}
        checked, failed = _audit_anchors((stored or {}).get("doc"), blocks)
        result["failed_anchors"] = failed
        anchors[0] += checked
        anchors[1] += checked - len(failed)
        results.append(result)
    total = _summarize(results, anchors)
    print(f"{'report':>8} {'rating':>7} {'price':>6} {'v1 found':>9} {'extra':>6} {'v4 found':>9} {'extra':>6} {'gold':>5} "
          f"{'calls':>5} {'sec':>5}  points/catalysts/risks")
    for r in results:
        print(f"{r['report_id']:>8} {str(r['rating']):>7} {str(r['target_price']):>6} {r['structure']['found']:>9} "
              f"{r['structure']['extra']:>6} {r['v4']['found']:>9} {r['v4']['extra']:>6} {r['golden_facts']:>5} "
              f"{str(r['calls']):>5} {str(r['seconds']):>5}  {r['key_points']}/{r['catalysts']}/{r['risks']}")
    print("\ntotals:", json.dumps(total, ensure_ascii=False))
    out = ROOT / "evals" / "results" / f"report_structure_eval_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"totals": total, "reports": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("report:", out)


if __name__ == "__main__":
    main()
