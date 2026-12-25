"""
Industry-chain analysis atomic capability (mapping layer + quant layer of Beta Skill)

Responsibilities (pure mapping + pandas, no LLM dependency; the LLM summary lives in the skill layer):
- Seed-chain template loading and matching (beta_alpha/chains/*.yaml)
- Segment -> constituent mapping via three sources: main-business composition
  share (hard evidence) / Shenwan L2 (fallback) / report tags (corroboration)
- Segment index and excess return: free-float-market-cap weighted portfolio of
  constituents vs CSI 300 (adjusted returns)
- Segment prosperity: median revenue YoY of constituents / report heat

CLI verification:
    python -m skills.beta_alpha.analysis.chain_analysis ai_compute
"""

from __future__ import annotations

import copy
import re
import time
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import yaml

from core.logger import get_logger
from tools.finance import industry_data

logger = get_logger(__name__)

CHAINS_DIR = Path(__file__).resolve().parents[1] / "chains"
BENCHMARK = "000300.SH"  # CSI 300
LOOKBACK_TRADE_DAYS = 120
EXCESS_SHORT_DAYS = 20
MIN_METRICS_MEMBERS = 2  # a segment index needs at least this many constituents
MAX_INDEX_MEMBERS = (
    20  # cap on segment index constituents (by main-business share, desc)
)

# Tiering thresholds (main-business revenue share, %)
STRONG_SHARE = 30
MEDIUM_SHARE = 10

# Blacklist of bare generic keywords (once caused false positives); one shared
# definition used by tests and forge validation
GENERIC_KEYWORD_BLACKLIST = {"整机", "树脂", "电子", "电机设备", "零部件"}

_chains_cache: Optional[List[Dict]] = None

# Material caches (process level): fina_mainbz has grown to millions of rows in
# the backfill period; per-segment full-table queries would drag the API down
# (once caused a Cloudflare 524). Instead: one indexed scan pulls everything,
# keyword matching happens in memory.
_MAINBZ_CACHE_TTL = 600  # latest-report-period main-business cache: 10 minutes
_REPORTS_CACHE_TTL = 600  # last-year report tag index cache: 10 minutes
_RESULT_TTL = 300  # chain analysis result cache: 5 minutes (page-refresh debounce)
_mainbz_cache: Optional[Tuple[float, Dict[str, Dict]]] = None
_reports_cache: Optional[Tuple[float, List[Dict]]] = None
_result_cache: Dict[Tuple[str, Optional[str]], Tuple[float, Dict]] = {}

_PROD_SUFFIX = re.compile(r"[（(]产品[)）]$")


# ============================================================
# Template loading and matching
# ============================================================


def load_chains(refresh: bool = False) -> List[Dict]:
    """Load all seed-chain templates (cached)"""
    global _chains_cache
    if _chains_cache is not None and not refresh:
        return _chains_cache
    chains: List[Dict] = []
    for fp in sorted(CHAINS_DIR.glob("*.yaml")):
        if fp.stem.startswith("_"):
            continue  # non-chain files such as _template.yaml
        try:
            with open(fp, encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if data and data.get("chain_id") and data.get("nodes"):
                chains.append(data)
        except Exception as e:
            logger.warning(f"链模板加载失败 {fp.name}: {e}")
    _chains_cache = chains
    return chains


def get_chain(chain_id: str) -> Optional[Dict]:
    for c in load_chains():
        if c["chain_id"] == chain_id:
            return c
    return None


def match_chain(text: str) -> Optional[Dict]:
    """User text -> chain template (substring match on name/desc/drivers/node names/keywords)"""
    if not text:
        return None
    for c in load_chains():
        fields = [c.get("name", ""), c.get("chain_id", ""), c.get("desc", "")]
        fields += [str(d) for d in c.get("drivers", [])]
        for node in c.get("nodes", []):
            fields += [node.get("name", ""), node.get("id", "")]
        if any(text in f or f in text for f in fields if f and len(f) >= 2):
            return c
    return None


def find_node(chain: Dict, text: str) -> Optional[Dict]:
    """User text -> node within a chain (substring match on node name/id/keywords)"""
    if not text:
        return None
    for node in chain.get("nodes", []):
        fields = [node.get("name", ""), node.get("id", "")]
        fields += [str(k) for k in node.get("keywords", [])]
        for f in fields:
            if f and len(f) >= 2 and (f in text or text in f):
                return node
    return None


# ============================================================
# Tier assignment (pure function, verified by tests)
# ============================================================


def assign_tier(share: Optional[float], sw_hit: bool, hits: int) -> str:
    """
    Segment member tiering:
    - strong: main-business composition share >= 30%
    - medium: share 10~30%; or no main-business evidence but Shenwan L2 hit with >= 2 report mentions
    - weak: everything else (only weak evidence such as report mentions)
    """
    if share is not None and share >= STRONG_SHARE:
        return "强"
    if (share is not None and share >= MEDIUM_SHARE) or (sw_hit and hits >= 2):
        return "中"
    return "弱"


# ============================================================
# SQL fragments
# ============================================================


def _load_sw_members() -> Dict[str, str]:
    """Current Shenwan L2 constituents: ts_code -> industry_name"""
    rows = industry_data.sw_members()
    return {r["ts_code"]: r["industry_name"] for r in rows}


def _load_stock_names() -> Dict[str, str]:
    rows = industry_data.stock_names()
    return {r["ts_code"]: r["name"] for r in rows}


def _load_latest_mainbz() -> Dict[str, Dict]:
    """Whole-market latest-report-period P-dimension composition (one indexed scan;
    hits the raw table to bypass the full-table materialized view)

    Returns {ts_code: {end_date, items: [(bz_item, sales, is_sub)], total}}
    total = sum of positive non-sub-item revenue (denominator for shares);
    is_sub = the "其中*" / colon layering (same caliber as v_main_biz)
    """
    global _mainbz_cache
    if _mainbz_cache and time.time() - _mainbz_cache[0] < _MAINBZ_CACHE_TTL:
        return _mainbz_cache[1]

    t0 = time.time()
    rows = industry_data.latest_main_business()
    by_stock: Dict[str, Dict] = {}
    for r in rows:
        item = str(r["bz_item"]).strip()
        item = _PROD_SUFFIX.sub("", item)
        sales = float(r["bz_sales"])
        is_sub = item.startswith("其中") or (":" in item) or ("：" in item)
        d = by_stock.setdefault(
            r["ts_code"], {"end_date": str(r["end_date"]), "items": [], "total": 0.0}
        )
        d["items"].append((item, sales, is_sub))
        if not is_sub and sales > 0:
            d["total"] += sales
    _mainbz_cache = (time.time(), by_stock)
    logger.info(
        f"主营构成素材加载: {len(rows)} 行 / {len(by_stock)} 只 "
        f"({time.time() - t0:.1f}s, 缓存{_MAINBZ_CACHE_TTL}s)"
    )
    return by_stock


def _iso_date(value) -> Optional[str]:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


def _map_mainbz(keywords: List[str]) -> Dict[str, Dict]:
    """Hard evidence from main-business composition: keyword hits in the latest
    report period, P dimension. Sales cover all hits, even beyond the top three."""
    data = _load_latest_mainbz()
    kws = [k.lower() for k in keywords]
    out: Dict[str, Dict] = {}
    for code, d in data.items():
        if d["total"] <= 0:
            continue
        matched = []
        for item, sales, _sub in d["items"]:
            share = sales / d["total"] * 100
            if (
                share < 5
            ):  # same caliber as the original SQL: only items with share >= 5 count
                continue
            if any(k in item.lower() for k in kws):
                matched.append((item, share, sales))
        if matched:
            matched.sort(key=lambda x: -x[1])
            out[code] = {
                "share": round(min(100.0, sum(s for _, s, _ in matched)), 1),
                "items": [i for i, _, _ in matched[:3]],
                "total": round(float(d["total"]), 2),
                "sales": round(float(sum(sales for _, _, sales in matched)), 2),
                "end_date": d["end_date"],
            }
    return out


def _load_reports_index() -> List[Dict]:
    """Last-year report tag index (tags/title/code) for in-memory stock matching
    and segment-heat computation"""
    global _reports_cache
    if _reports_cache and time.time() - _reports_cache[0] < _REPORTS_CACHE_TTL:
        return _reports_cache[1]
    rows = industry_data.recent_reports()
    for r in rows:
        r["blob"] = " ".join(
            filter(
                None,
                [
                    r.get("tags_industries"),
                    r.get("tags_themes"),
                    r.get("tags_targets"),
                    r.get("title"),
                ],
            )
            or ""
        ).lower()
        # Heat caliber deliberately excludes tags_targets
        r["blob_heat"] = " ".join(
            filter(
                None, [r.get("tags_industries"), r.get("tags_themes"), r.get("title")]
            )
            or ""
        ).lower()
    _reports_cache = (time.time(), rows)
    return rows


def _map_reports(keywords: List[str], reports: List[Dict], cutoff: date) -> Dict[str, int]:
    """Report corroboration: count of reports in the last N days whose
    tags/title hit the keywords; ts_code -> hits (in-memory matching)"""
    kws = [k.lower() for k in keywords]
    hits: Dict[str, int] = {}
    for r in reports:
        pd_ = r.get("publish_date")
        if not pd_ or pd_ < cutoff or not r.get("ts_code"):
            continue
        if any(k in r["blob"] for k in kws):
            hits[r["ts_code"]] = hits.get(r["ts_code"], 0) + 1
    return hits


def _node_report_heat(keywords: List[str], reports: List[Dict], cutoff: date) -> int:
    """Segment report heat: count of reports in the last N days repo-wide whose
    tags/title hit the keywords (in-memory matching)"""
    kws = [k.lower() for k in keywords]
    n = 0
    for r in reports:
        pd_ = r.get("publish_date")
        if not pd_ or pd_ < cutoff:
            continue
        if any(k in r["blob_heat"] for k in kws):
            n += 1
    return n


def _node_chain_mentions(keywords: List[str]) -> Tuple[Optional[int], str]:
    try:
        count = industry_data.chain_mentions(keywords)
    except Exception as exc:
        logger.warning("环节提及查询失败: %s", type(exc).__name__)
        return None, "load_failed"
    return count, "ok" if count is not None else "unavailable"


# ============================================================
# Segment index (batched: daily/daily_basic are keyed on trade_date first, so
# filtering by stock is a full-table scan; per-segment queries once caused
# minute-level API latency at millions of rows -> Cloudflare 524)
# ============================================================


def _financial_scope(codes, indicators: Dict[str, Dict]) -> Dict:
    periods = {}
    missing = 0
    for code in codes:
        row = indicators.get(code)
        if row is None:
            missing += 1
            continue
        end = _iso_date(row.get("end_date"))
        ann = _iso_date(row.get("ann_date"))
        period = periods.setdefault(end, {"end_date": end, "ann_date": None, "members": 0})
        period["members"] += 1
        if ann and ann > (period["ann_date"] or ""):
            period["ann_date"] = ann
    ordered = sorted(periods.values(), key=lambda p: p["end_date"] or "", reverse=True)
    return {"periods": ordered, "missing": missing}


def _batch_metrics(
    codes_by_node: Dict[str, List[str]], *, financial_scope: Optional[Dict] = None
) -> Tuple[Dict[str, Dict], Dict[str, Dict], Optional[str]]:
    """Return calculated metrics, per-segment coverage, and any batch load error."""
    details = {
        node_id: {
            "metrics_state": "unknown",
            "coverage": {
                "constituents": None, "trading_days": None,
                "fin_periods": None, "fin_missing": None,
            },
        }
        for node_id in codes_by_node
    }
    all_codes = sorted({c for cs in codes_by_node.values() for c in cs})
    if not all_codes:
        for detail in details.values():
            detail["metrics_state"] = "no_constituents"
            detail["coverage"].update(constituents=0, fin_periods=0, fin_missing=0)
        return {}, details, None
    try:
        daily, bench, mv, or_yoy = industry_data.market_inputs(all_codes, BENCHMARK)
    except Exception as exc:
        logger.warning("环节指标批量查询失败: %s", type(exc).__name__)
        error = "行情批量查询请求未完成。"
    else:
        if not daily:
            error = "行情批量查询未返回个股行情。"
        elif not bench:
            error = "行情批量查询未返回基准行情。"
        else:
            error = None
    if error:
        for detail in details.values():
            detail["metrics_state"] = "load_failed"
        return {}, details, error

    # PG NUMERIC -> Decimal, uniformly cast to float; adjustment factor from
    # stock.adj_factor, adjusted price computed on the fly
    df = pd.DataFrame(daily)
    df["price"] = df["close"].astype(float) * df["adj_factor"].astype(float)
    wide_all = df.pivot(
        index="trade_date", columns="ts_code", values="price"
    ).sort_index()

    bdf = pd.DataFrame(bench)
    bdf["close"] = bdf["close"].astype(float)
    bdf = bdf.set_index("trade_date")["close"].tail(LOOKBACK_TRADE_DAYS + 10)
    def benchmark_return(prices):
        if len(prices) < 2:
            return None
        start, end = float(prices.iloc[0]), float(prices.iloc[-1])
        return end / start - 1 if all(isfinite(p) and p > 0 for p in (start, end)) else None

    bench_ret = benchmark_return(bdf)
    bench_short = benchmark_return(bdf.tail(EXCESS_SHORT_DAYS + 1))

    mv_map = {r["ts_code"]: float(r["circ_mv"] or 0) for r in mv}
    indicators = {r["ts_code"]: r for r in or_yoy if r["or_yoy"] is not None}
    yoy_map = {code: float(r["or_yoy"]) for code, r in indicators.items()}

    out: Dict[str, Dict] = {}
    for node_id, codes in codes_by_node.items():
        cols = [c for c in codes if c in wide_all.columns]
        detail = details[node_id]
        financial = _financial_scope(cols, indicators)
        detail["coverage"].update(
            constituents=len(cols),
            fin_periods=sum(period["end_date"] is not None for period in financial["periods"]),
            fin_missing=financial["missing"],
        )
        if len(cols) < MIN_METRICS_MEMBERS:
            detail["metrics_state"] = "no_constituents"
            continue
        wide = wide_all[cols].tail(LOOKBACK_TRADE_DAYS + 5)
        w = pd.Series({c: max(mv_map.get(c, 0.0), 1.0) for c in wide.columns})
        # fill_method=None: suspension gaps stay NaN, and the notna mask
        # redistributes weights (no forward filling)
        ret = wide.pct_change(fill_method=None)
        wr = (
            ret.mul(w, axis=1).sum(axis=1) / ret.notna().mul(w, axis=1).sum(axis=1)
        ).dropna()
        detail["coverage"]["trading_days"] = len(wr)
        if len(wide) < EXCESS_SHORT_DAYS + 5 or len(wr) < EXCESS_SHORT_DAYS + 2:
            detail["metrics_state"] = "insufficient_history"
            continue
        port_full = float((1 + wr).prod() - 1)
        port_short = float((1 + wr.tail(EXCESS_SHORT_DAYS)).prod() - 1)
        yoy_vals = [yoy_map[c] for c in cols if c in yoy_map]
        detail["metrics_state"] = "ok"
        out[node_id] = {
            "as_of": _iso_date(wr.index[-1]),
            "window_start": _iso_date(wr.index[0]),
            "trading_days": len(wr),
            "benchmark_as_of": _iso_date(bdf.index[-1]),
            "fin_periods": financial["periods"],
            "fin_missing": financial["missing"],
            "port_ret_120d": round(port_full * 100, 2),
            "excess_120d": round(((1 + port_full) / (1 + bench_ret) - 1) * 100, 2)
            if bench_ret is not None
            else None,
            "excess_20d": round(((1 + port_short) / (1 + bench_short) - 1) * 100, 2)
            if bench_short is not None
            else None,
            "or_yoy_median": round(float(pd.Series(yoy_vals).median()), 2)
            if yoy_vals
            else None,
            "members_used": cols,
            "reasons": {
                "excess_120d": "ok" if bench_ret is not None else "benchmark_missing",
                "excess_20d": "ok" if bench_short is not None else "benchmark_missing",
                "or_yoy_median": "ok" if yoy_vals else "not_disclosed",
            },
        }
    if financial_scope is not None:
        used = {code for metrics in out.values() for code in metrics["members_used"]}
        financial_scope.update(_financial_scope(used, indicators))
    return out, details, None


def _market_scope(metrics_map, node_count):
    metrics = metrics_map.values()

    def dates(key):
        return (m[key] for m in metrics if m[key])

    return {
        "as_of": max(dates("as_of"), default=None),
        "window_start": min(dates("window_start"), default=None),
        "benchmark_as_of": max(dates("benchmark_as_of"), default=None),
        "trading_days_max": max((m["trading_days"] for m in metrics), default=None),
        "nodes_with_metrics": len(metrics_map),
        "nodes_without_metrics": node_count - len(metrics_map),
    }


# ============================================================
# Main entry: chain analysis
# ============================================================


def map_chain_members(
    chain: Dict,
    node_filter: Optional[Dict] = None,
    top_members: int = 12,
    use_cache: bool = True,
) -> Dict:
    """
    Segment -> constituent mapping + segment metrics.
    node_filter: compute only the given node (single-segment drill-down);
    None computes the whole chain.
    use_cache: identical requests within 5 minutes return the cached copy
    (page-refresh debounce; pass False to force recomputation)
    """
    cache_key = (chain.get("chain_id", ""), node_filter["id"] if node_filter else None)
    if use_cache and cache_key in _result_cache:
        ts, cached = _result_cache[cache_key]
        if time.time() - ts < _RESULT_TTL:
            return copy.deepcopy(cached)

    names = _load_stock_names()
    sw = _load_sw_members()

    nodes_out: List[Dict] = []
    index_members_map: Dict[str, List[str]] = {}
    nodes = [
        n for n in chain.get("nodes", [])
        if not node_filter or n["id"] == node_filter["id"]
    ]
    today = date.today()
    heat_start = today - timedelta(days=180)
    hits_start = today - timedelta(days=365)
    report_index = _load_reports_index() if nodes else []
    published = [r["publish_date"] for r in report_index if r.get("publish_date")]
    data_end = _iso_date(max(published, default=None))
    for node in nodes:
        kws = [str(k) for k in node.get("keywords", [])]
        mainbz = _map_mainbz(kws)
        reports = _map_reports(kws, report_index, hits_start)
        sw_list = [str(s) for s in node.get("sw_l2", [])]

        members: List[Dict] = []
        all_codes = set(mainbz) | set(reports)
        for code in all_codes:
            mb = mainbz.get(code)
            share = mb["share"] if mb else None
            hits = reports.get(code, 0)
            sw_name = sw.get(code, "")
            sw_hit = any(s in sw_name for s in sw_list) if sw_name else False
            # Industry membership alone does not make a member (too noisy):
            # main-business evidence or a report mention is required
            if not (mb or hits >= 1):
                continue
            tier = assign_tier(share, sw_hit, hits)
            evidence = []
            if mb:
                evidence.append(
                    f"主营: {'/'.join(mb['items'])} 占比{share}% ({mb['end_date']})"
                )
            if sw_hit:
                evidence.append(f"申万L2: {sw_name}")
            if hits:
                evidence.append(f"近1年研报 {hits} 篇")
            members.append(
                {
                    "ts_code": code,
                    "name": names.get(code, code),
                    "mainbz_share": share,
                    "mainbz_end_date": _iso_date(mb["end_date"]) if mb else None,
                    "mainbz_total": mb["total"] if mb else None,
                    "mainbz_sales": mb["sales"] if mb else None,
                    "mainbz_items": "/".join(mb["items"]) if mb else None,
                    "sw_industry": sw_name if sw_hit else None,
                    "report_hits": hits,
                    "tier": tier,
                    "evidence": "; ".join(evidence),
                }
            )

        members.sort(
            key=lambda m: (
                {"强": 0, "中": 1, "弱": 2}[m["tier"]],
                -(m["mainbz_share"] or 0),
                -m["report_hits"],
            )
        )
        index_members_map[node["id"]] = [
            m["ts_code"] for m in members if m["tier"] in ("强", "中")
        ][:MAX_INDEX_MEMBERS]

        chain_mentions, chain_mentions_state = _node_chain_mentions(kws)
        nodes_out.append(
            {
                "id": node["id"],
                "name": node.get("name", node["id"]),
                "keywords": kws,
                "members": members[:top_members],
                "strong_count": sum(1 for m in members if m["tier"] == "强"),
                "medium_count": sum(1 for m in members if m["tier"] == "中"),
                "weak_count": sum(1 for m in members if m["tier"] == "弱"),
                "coverage": {"members": len(members)},
                "report_heat_6m": _node_report_heat(kws, report_index, heat_start),
                "chain_mentions": chain_mentions,
                "chain_mentions_state": chain_mentions_state,
            }
        )

    # Segment metrics computed in one batch (avoids per-segment full-table scans on daily/daily_basic)
    financial = {"periods": [], "missing": 0}
    metrics_map, metrics_details, metrics_error = _batch_metrics(
        index_members_map, financial_scope=financial,
    )
    for n in nodes_out:
        n["metrics"] = metrics_map.get(n["id"])
        detail = metrics_details[n["id"]]
        n["metrics_state"] = detail["metrics_state"]
        n["coverage"].update(detail["coverage"])

    result = {
        "chain": {
            "chain_id": chain["chain_id"],
            "name": chain.get("name", chain["chain_id"]),
            "desc": chain.get("desc", ""),
            "drivers": chain.get("drivers", []),
            "edges": chain.get("edges", []),
        },
        "nodes": nodes_out,
        "metrics_status": "load_failed" if metrics_error else "ok",
        "metrics_error": metrics_error,
        "data_scope": {
            "market": _market_scope(metrics_map, len(nodes_out)),
            "financial": financial,
            "reports": {
                "heat": {"start": heat_start.isoformat(), "end": data_end},
                "hits": {"start": hits_start.isoformat(), "end": data_end},
                "data_start": _iso_date(min(published, default=None)),
                "data_end": data_end,
            },
            "chain_mentions": {
                "window": None,
                "source_table": "fin.chain_extract",
                "match_field": "segment",
                "deduplicate_by": "report_id",
                "account_filtered": False,
            },
        },
        "benchmark": BENCHMARK,
        "node_filter": node_filter["id"] if node_filter else None,
    }
    if not metrics_error and all(n["chain_mentions_state"] != "load_failed" for n in nodes_out):
        _result_cache[cache_key] = (time.time(), copy.deepcopy(result))
    return result


def nodes_to_table(result: Dict) -> Tuple[List[str], List[Dict]]:
    """Chain analysis result -> flat table for the frontend data event (segment x metric)"""
    cols = [
        "node",
        "node_name",
        "strong",
        "medium",
        "port_ret_120d",
        "excess_120d",
        "excess_20d",
        "or_yoy_median",
        "report_heat_6m",
    ]
    rows = []
    for n in result.get("nodes", []):
        m = n.get("metrics") or {}
        rows.append(
            {
                "node": n["name"],
                "node_name": n["name"],
                "strong": n["strong_count"],
                "medium": n["medium_count"],
                "port_ret_120d": m.get("port_ret_120d"),
                "excess_120d": m.get("excess_120d"),
                "excess_20d": m.get("excess_20d"),
                "or_yoy_median": m.get("or_yoy_median"),
                "report_heat_6m": n.get("report_heat_6m"),
            }
        )
    return cols, rows


if __name__ == "__main__":
    import sys

    chain_id = sys.argv[1] if len(sys.argv) > 1 else "ai_compute"
    chain = get_chain(chain_id)
    if not chain:
        print(f"链不存在: {chain_id}, 可用: {[c['chain_id'] for c in load_chains()]}")
        raise SystemExit(1)
    res = map_chain_members(chain)
    print(f"\n== {res['chain']['name']} (基准 {BENCHMARK}) ==\n")
    cols, rows = nodes_to_table(res)
    print(
        pd.DataFrame(rows, columns=[c for c in cols if c != "node_name"]).to_string(
            index=False
        )
    )
    for n in res["nodes"]:
        top = [
            f"{m['name']}({m['tier']}|{m['mainbz_share'] or 0}%)"
            for m in n["members"][:5]
        ]
        print(
            f"\n[{n['name']}] 强{n['strong_count']}/中{n['medium_count']}/弱{n['weak_count']} "
            f"研报热度{n['report_heat_6m']} => {'; '.join(top)}"
        )
