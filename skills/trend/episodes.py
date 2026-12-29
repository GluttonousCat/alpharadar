"""Group repeated daily selections into stable, first-observed opportunities."""
from copy import deepcopy
from hashlib import sha256
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from skills.trend.digest import select_stocks, tracking_threshold
from skills.trend.episode_cache import EpisodeCache, history_key
from skills.trend.episode_support import bars_by_close, positive, support_exit
from skills.trend.screen_version import is_retired_screen
from skills.trend.tracking import completed_end, performance, quote_end, shanghai_now
from skills.trend.tracking_timing import TrackingTiming
from tools.market.trend_data import (
    scan_daily_inputs, scan_inputs, tracking_calendar, tracking_exit_bars, tracking_exit_factors,
    tracking_history, tracking_stock_history,
)

ARCHIVE_SESSIONS = 20
EXIT_BATCH_SIZE = 1000
_cache = EpisodeCache()


def signal_origin(row):
    value = (row.get("trend60") or {}).get("origin") or (row.get("startup") or {}).get("start")
    if not value:
        return None
    if len(str(value)) <= 10:
        return None
    try:
        stamp = datetime.fromisoformat(str(value))
        if stamp.tzinfo:
            stamp = stamp.astimezone(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
        return stamp.isoformat()
    except ValueError:
        return None


def group_episodes(snapshots):
    episodes, previous, seen_codes = [], {}, set()
    for index, snapshot in enumerate(sorted(snapshots, key=lambda s: str(s["as_of"]))):
        day = str(snapshot["as_of"])[:10]
        source = json.dumps([snapshot.get("version"), snapshot["metadata"]["config"]], sort_keys=True, default=str)
        current = {}
        previous_by_code = {key[0]: key for key in previous}
        for row in select_stocks(snapshot):
            code = row["ts_code"]
            origin = (signal_origin(row) or (row.get("trend60") or {}).get("origin")
                      or (row.get("startup") or {}).get("start") or f'unknown:{row.get("pattern") or row.get("family") or ""}')
            key = (code, source, origin)
            episode = previous.get(key)
            if episode is None:
                prior_key = previous_by_code.get(code)
                reason = ("策略版本/参数变化" if prior_key and prior_key[1] != source else
                          "新的60F起点" if prior_key else "间隔后重新入选" if code in seen_codes else
                          "窗口内首次记录" if index == 0 else "首次记录")
                identity = sha256(json.dumps([key, day]).encode()).hexdigest()[:24]
                episode = {**row, "episode_id": identity, "first_seen": day,
                           "first_run_id": snapshot["run_id"], "source_version": snapshot.get("version"),
                           "first_published_at": snapshot.get("created_at"),
                           "reconstructed": bool(snapshot["metadata"].get("reconstructed")),
                           "round_reason": reason,
                           "window_first": index == 0, "observations": [], "confirmed_at": None}
                episodes.append(episode)
            episode["observations"].append({"date": day, "run_id": snapshot["run_id"],
                "score": row["score"], "eligible": bool(row.get("eligible")), "state": row.get("state"),
                "context_pattern": row.get("context_pattern"), "reason": row.get("reason")})
            if row.get("eligible") and not episode["confirmed_at"]:
                episode["confirmed_at"] = day
            episode.update(last_seen=day, last_run_id=snapshot["run_id"],
                           last_score=row["score"], seen_count=len(episode["observations"]),
                           ever_eligible=episode["confirmed_at"] is not None)
            current[key] = episode
            seen_codes.add(code)
        # An actually saved empty/absent candidate day ends continuity. Missing
        # whole scan days do not invent an exit or a new opportunity.
        previous = current
    latest = max((str(s["as_of"])[:10] for s in snapshots), default=None)
    return [{**episode, "in_latest_scan": episode["last_seen"] == latest} for episode in episodes]


def _legacy_exit_times(episodes, calendar, end, timing):
    timing.start("exit_prepare")
    # Load at most two adjacent 20-session windows per group, including for archive views.
    sessions = {day: i for i, day in enumerate(calendar)}
    cohorts = {}
    for row in episodes:
        index = sessions.get(row["first_seen"])
        if index is not None and positive(row.get("stop_price")) and index < len(calendar) - 1:
            cohorts.setdefault(index // ARCHIVE_SESSIONS, []).append(row)
    exits = {}
    for cohort in cohorts.values():
        start = min(r["first_seen"] for r in cohort)
        last_index = max(sessions[r["first_seen"]] for r in cohort)
        last = calendar[min(last_index + ARCHIVE_SESSIONS, len(calendar) - 1)]
        cutoff = min(end, last + " 15:00:00")
        codes = sorted({r["ts_code"] for r in cohort})
        by_code = {}
        for row in cohort:
            by_code.setdefault(row["ts_code"], []).append(row)
        for offset in range(0, len(codes), 200):
            batch = codes[offset:offset + 200]
            timing.counts["exit_batches"] += 1
            timing.start("exit_daily")
            daily = bars_by_close(scan_daily_inputs(batch, start, cutoff))
            timing.start("exit_minute")
            minute = bars_by_close(scan_inputs(batch, start, cutoff))
            timing.start("exit_compute")
            for code in batch:
                for row in by_code[code]:
                    index = sessions[row["first_seen"]]
                    days = calendar[index:index + ARCHIVE_SESSIONS + 1]
                    retired_at = support_exit(row, days, cutoff, daily, minute)
                    if retired_at:
                        exits[row["episode_id"]] = retired_at
            timing.start("exit_prepare")
    return exits


def _exit_windows(keys, sessions, calendar):
    """Union overlapping or adjacent follow-up sessions, never bridge a trading-day gap."""
    windows = []
    for code, first in sorted(keys):
        index = sessions[first]
        start = calendar[index + 1]
        last = calendar[min(index + ARCHIVE_SESSIONS, len(calendar) - 1)]
        if windows and windows[-1][0] == code and windows[-1][2] >= first:
            start = windows.pop()[1]
        windows.append((code, start, last))
    return windows


def _exit_batch(batch, sessions, calendar, cutoff, timing):
    timing.counts["exit_batches"] += 1
    keys = sorted({(row["ts_code"], row["first_seen"]) for row in batch})
    timing.start("exit_daily")
    daily = {(code, str(day) + " 15:00:00"): {"adj_factor": factor}
             for code, day, factor in tracking_exit_factors(keys)}
    timing.start("exit_prepare")
    valid = [(code, day) for code, day in keys
             if positive(daily.get((code, day + " 15:00:00"), {}).get("adj_factor"))]
    windows = _exit_windows(valid, sessions, calendar)
    timing.start("exit_minute")
    minute = {(code, str(stamp)[:19]): {"close": close, "volume": volume, "adj_factor": factor}
              for code, stamp, close, volume, factor in tracking_exit_bars(windows, cutoff)}
    timing.start("exit_compute")
    exits = {}
    for row in batch:
        index = sessions[row["first_seen"]]
        days = calendar[index:index + ARCHIVE_SESSIONS + 1]
        retired_at = support_exit(row, days, cutoff, daily, minute)
        if retired_at:
            exits[row["episode_id"]] = retired_at
    return exits


def _exit_times(episodes, calendar, end, timing):
    timing.start("exit_prepare")
    sessions = {day: i for i, day in enumerate(calendar)}
    cohorts = {}
    for row in episodes:
        index = sessions.get(row["first_seen"])
        if index is not None and index < len(calendar) - 1 and positive(row.get("stop_price")):
            cohorts.setdefault(index // ARCHIVE_SESSIONS, []).append(row)

    # Adjacent cohorts often share the completed close. Keep distinct cutoffs
    # separate so even sub-second bars at the final close obey the old bounds.
    by_cutoff = {}
    for cohort in cohorts.values():
        last_index = max(sessions[row["first_seen"]] for row in cohort)
        last = calendar[min(last_index + ARCHIVE_SESSIONS, len(calendar) - 1)]
        by_code = by_cutoff.setdefault(min(end, last + " 15:00:00"), {})
        for row in cohort:
            by_code.setdefault(row["ts_code"], []).append(row)
    exits = {}
    for cutoff, by_code in by_cutoff.items():
        codes = sorted(by_code)
        for offset in range(0, len(codes), EXIT_BATCH_SIZE):
            batch = [row for code in codes[offset:offset + EXIT_BATCH_SIZE] for row in by_code[code]]
            exits.update(_exit_batch(batch, sessions, calendar, cutoff, timing))
            timing.start("exit_prepare")
    return exits


def _group_daily(frame, legacy):
    if frame is None or frame.empty:
        return {}
    if legacy:
        return {code: part.to_dict(orient="records") for code, part in frame.groupby("ts_code")}
    # daily_inputs is already ordered by code and timestamp.
    groups = {}
    for bar in frame.to_dict(orient="records"):
        groups.setdefault(bar["ts_code"], []).append(bar)
    return groups


def _snapshot_id(snapshots):
    # A replacement scan can change observations without changing episode_id.
    return sha256(json.dumps([s["run_id"] for s in snapshots]).encode()).hexdigest()[:24]


def episode_detail(episode_id, code, as_of, snapshot_id):
    snapshots = tracking_stock_history(f"{as_of} 15:00:00", code)
    if _snapshot_id(snapshots) != snapshot_id:
        raise LookupError("扫描快照已更新，请刷新跟踪列表")
    for row in group_episodes(snapshots):
        if row["episode_id"] == episode_id and row["ts_code"] == code:
            return {"episode_id": episode_id, "reason": row.get("reason"),
                    "observations": row["observations"]}
    raise LookupError("该轮跟踪记录不存在")


# The wire schema travels once with the rows. Keep the original values, including
# historical score types and all opportunityFor / badge fallbacks.
_FIELDS = ("episode_id", "ts_code", "name", "score", "eligible", "ever_eligible",
           "seen_count", "age_sessions", "in_latest_scan", "reconstructed", "reversal_ignition")
_SHARED = ("board", "first_seen", "last_seen", "confirmed_at", "retired_at", "round_reason",
           "first_run_id", "first_published_at", "source_version", "quote_as_of",
           "context_pattern", "pattern", "family", "setup_phase", "parent_trend_label",
           "local_trigger_label", "pattern_label")
_FOLLOW = ("latest_date", "latest_return_pct", "max_up_pct", "max_down_pct", "issue")


def compact_episodes(report, snapshot_id):
    """Project only after full classification, performance and summary."""
    indexes = {key: {} for key in _SHARED}
    data = []
    for row in report["data"]:
        values = [row.get(key) for key in _FIELDS]
        for key, index in indexes.items():
            values.append(index.setdefault(row.get(key), len(index)))
        follow = row["follow_up"]
        # Numbers are ready returns (including zero); missing and pending stay
        # distinct. Preserve every path slot, including gaps, without its date.
        horizons = {h: item["return_pct"] if item["status"] == "ready" else item["status"]
                    for h, item in follow["horizons"].items()}
        values.extend([(row.get("startup") or {}).get("phase"),
                       report["thresholds"].index(row["threshold"]),
                       [follow[key] for key in _FOLLOW] + [horizons, [p["return_pct"] for p in follow["path"]]]])
        data.append(values)
    return {**report, "data": data, "snapshot_id": snapshot_id,
            "columns": [*_FIELDS, *_SHARED, "startup_phase", "threshold", "follow_up"],
            "dictionaries": {key: list(index) for key, index in indexes.items()},
            "follow_columns": [*_FOLLOW, "horizons", "path"]}


def episode_tracking(view="active", now=None, *, cohort=None, legacy=False, compact=False):
    timing = TrackingTiming.current()
    timing.start("completed_calendar")
    now = shanghai_now(now)
    end = completed_end(now)
    timing.as_of, timing.cohort = end, cohort
    timing.counts["cache"] = "miss"
    fingerprint = None if legacy else getattr(tracking_history, "fingerprint", None)
    variant = view, cohort, compact
    history = None
    if fingerprint:
        timing.start("tracking_fingerprint")
        key = history_key(end, fingerprint(end))
        timing.start("cache_lookup")
        cached, history = _cache.lookup(key, variant)
        if cached is not None:
            report, snapshot_count, episode_count = cached
            timing.cohort = report["cohort"]
            timing.counts.update(cache="hit", snapshots=snapshot_count, episodes=episode_count,
                                 stocks=report["summary"]["stocks"], rows=len(report["data"]))
            # A weekend or pre-close request can share a cutoff across dates.
            return {**deepcopy(report), "query_date": str(now.date())}

    if history is None:
        timing.start("tracking_history")
        snapshots = tracking_history(end)
        timing.counts["snapshots"] = len(snapshots)
        timing.start("group_episodes")
        grouped = group_episodes(snapshots)
        # After grouping only the snapshot headers are needed, not all signals.
        snapshots = [{k: v for k, v in scan.items() if k != "data"} for scan in snapshots]
    else:
        snapshots, grouped = history
    timing.counts.update(snapshots=len(snapshots), episodes=len(grouped))
    # Classification writes only top-level fields. Never retire the cached rows.
    episodes = [row.copy() for row in grouped]
    report = _episode_report(view, now, cohort, legacy, compact, end, snapshots, episodes, timing)
    if fingerprint:
        timing.start("cache_publish")
        # A new scan may have won between the fingerprint and the history read.
        key = history_key(end, snapshots)
        cached = report, len(snapshots), len(grouped)
        result = deepcopy(report)
        _cache.publish(key, variant, (snapshots, grouped) if history is None else None, cached)
        return result
    return report


def _episode_report(view, now, cohort, legacy, compact, end, snapshots, episodes, timing):
    timing.start("calendar")
    first = min((r["first_seen"] for r in episodes), default=end[:10])
    calendar = tracking_calendar(first, end[:10]) if episodes else []
    timing.start("classify")
    for episode in episodes:
        age = sum(day > episode["first_seen"] for day in calendar)
        episode["age_sessions"] = age
        episode["archived"] = age >= ARCHIVE_SESSIONS or is_retired_screen(episode["source_version"])
    inspect = episodes if view == "archive" and not cohort else [r for r in episodes if not r["archived"]]
    exit_times = _legacy_exit_times if legacy else _exit_times
    exits = exit_times(inspect, calendar, end, timing)
    timing.start("classify")
    for episode in inspect:
        if episode["episode_id"] in exits:
            episode["retired_at"] = exits[episode["episode_id"]]
            episode["archived"] = True
    selected = [r for r in episodes if r["archived"] == (view == "archive")]
    cohorts = sorted({r["first_seen"] for r in selected}, reverse=True)
    if cohort and view == "archive" and cohorts:
        cohort = cohorts[0] if cohort == "latest" else cohort
        timing.cohort = cohort
        selected = [r for r in selected if r["first_seen"] == cohort]
        # Include discontinued rules when reviewing a cohort, without inventing a price exit.
        unchecked = [r for r in selected if not r.get("retired_at")]
        retired = exit_times(unchecked, calendar, end, timing)
        timing.start("classify")
        for row in unchecked:
            row["retired_at"] = retired.get(row["episode_id"])
    codes = sorted({r["ts_code"] for r in selected})
    timing.counts.update(stocks=len(codes), rows=len(selected))
    timing.start("scan_daily_inputs")
    frame = scan_daily_inputs(codes, min(r["first_seen"] for r in selected), end) if selected else None
    timing.start("group_daily")
    groups = _group_daily(frame, legacy)
    timing.start("performance")
    thresholds = {s["run_id"]: tracking_threshold(s) for s in snapshots}
    rows = [{**r, "threshold": thresholds[r["first_run_id"]], "quote_as_of": quote_end(groups.get(r["ts_code"])),
             "follow_up": performance(groups.get(r["ts_code"], []), r["first_seen"], calendar)} for r in selected]
    timing.start("summary")
    values = [r["follow_up"]["latest_return_pct"] for r in rows if r["follow_up"]["latest_return_pct"] is not None]
    scans = [s for s in snapshots if view == "archive" or not is_retired_screen(s.get("version"))]
    merged = sum(r["seen_count"] - 1 for r in episodes
                 if view == "archive" or not is_retired_screen(r["source_version"]))
    rules = []
    for row in rows:
        if row["threshold"] not in rules:
            rules.append(row["threshold"])
    if not rows and scans:
        latest = max(scans, key=lambda s: str(s["as_of"]))
        rules.append(thresholds[latest["run_id"]])
    signal_dates = sorted({r["first_seen"] for r in rows})
    report = {"view": view, "dates": [], "data": rows, "as_of": end, "cohorts": cohorts, "cohort": cohort,
            "query_date": str(now.date()), "signal_dates": signal_dates,
            "thresholds": rules, "threshold": rules[0] if len(rules) == 1 else None,
            "quote_as_of": max((r["quote_as_of"] for r in rows if r["quote_as_of"]), default=None),
            "latest_scan_date": max((str(s["as_of"])[:10] for s in scans), default=None),
            "scan_days": len(scans), "merged_occurrences": merged,
            "archive_sessions": ARCHIVE_SESSIONS,
            "counts": {"active": sum(not r["archived"] for r in episodes),
                       "archive": sum(r["archived"] for r in episodes)},
            "summary": {"count": len(rows), "stocks": len(codes), "measured": len(values),
                        "positive": sum(v > 0 for v in values),
                        "mean_return_pct": round(sum(values) / len(values), 4) if values else None}}
    return compact_episodes(report, _snapshot_id(snapshots)) if compact else report
