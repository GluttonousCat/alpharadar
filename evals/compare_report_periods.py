"""Compare v1.0 and current period parsing on a read-only JSON label export."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from skills.report.periods import period_details

# Frozen v1.0 rules, including its unanchored year search and year-first precedence.
_YEAR = re.compile(r"(?:19|20)\d{2}")
_FISCAL = re.compile(r"\bF[Y]?(\d{2,4})")
_MONTH_YEAR = re.compile(r"\d{1,2}/(\d{2,4})")
_QUARTER = re.compile(r"([1-4])\s?Q\s?(\d{2,4})")
_HALF = re.compile(r"([12])\s?H\s?(\d{2,4})")


def _legacy_period(label):
    upper = " ".join(str(label or "").upper().split())
    if re.search(r"[0-9]E$|EST$|预测$|预计$", upper):
        kind = "estimate"
    elif re.search(r"[0-9]A$|ACTUAL$|实际$", upper):
        kind = "actual"
    else:
        kind = None
    for pattern, group in ((_YEAR, 0), (_FISCAL, 1), (_MONTH_YEAR, 1), (_QUARTER, 2), (_HALF, 2)):
        if (found := pattern.search(upper)):
            digits = found.group(group)
            year = digits if len(digits) == 4 else "20" + digits
            break
    else:
        return None, None
    for pattern, mark in ((_QUARTER, "Q"), (_HALF, "H")):
        if (found := pattern.search(upper)):
            key = f"{year}{mark}{found[1]}"
            break
    else:
        key = ("CY" if "CY" in upper else "FY") + year
    return key + {"estimate": "E", "actual": "A"}.get(kind, ""), kind


def _change(old_key, old_kind, key, kind):
    if old_key is None and key is not None:
        return "gained"
    if old_key is not None and key is None:
        return "lost"
    if (old_key, old_kind) == (key, kind):
        return "same"
    if key == "FY" + old_key and old_kind == kind:
        return "fy_prefix"
    return "changed"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path, help="JSON array of strings or objects with label and count")
    args = parser.parse_args(argv)
    labels = json.loads(args.labels.read_text(encoding="utf-8-sig"))
    label_counts, fact_counts = Counter(), Counter()
    for entry in labels:
        label, count = (entry, 1) if isinstance(entry, str) else (entry["label"], entry["count"])
        old_key, old_kind = _legacy_period(label)
        key, kind, source = period_details(label)
        change = _change(old_key, old_kind, key, kind)
        label_counts[change] += 1
        fact_counts[change] += count
        if change != "same" or source:
            print(json.dumps({"label": label, "count": count, "old": [old_key, old_kind], "new": [key, kind],
                              "source": source, "change": change}, ensure_ascii=False))
    changes = ("same", "fy_prefix", "changed", "gained", "lost")
    print(json.dumps({"labels": {key: label_counts[key] for key in changes},
                      "facts": {key: fact_counts[key] for key in changes}}))
    return int(label_counts["lost"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
