"""Read a published close and preview the two v2.0 queues without changing the formal screen."""

import argparse
from datetime import date, timedelta
import json

from core.config import get_config
from lab.studies.support_forward import _published
from lab.studies.growth_v2 import SIZING
from skills.quant.growth import ACCESS, GrowthScreen
from tools.market.backtest_data import growth_disclosures


def preview(day):
    following = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    policy, rows, _, receipt = _published(day, following)
    screen = GrowthScreen(growth_disclosures(day, day))
    proposals = [(row["ts_code"], dict(score=-row["opportunity_rank"], evidence=row["evidence"],
                                      name=row["name"], family=row["pattern"])) for row in rows]
    queues = {}
    for access in ACCESS:
        ranked = screen.ranked(proposals, day, access)
        queues[access] = [dict(rank=i, ts_code=code, name=signal["name"], family=signal["family"],
                               style=signal["evidence"]["style"], growth=signal["evidence"]["growth"])
                          for i, (code, signal) in enumerate(ranked, 1)]
    return dict(day=day, source=receipt, strategy_version="v2.0", risk_multiplier=SIZING(policy).risk_multiplier,
                note="仅显示盘后研究排序。暂停日、已有持仓、现金和次日价格都会影响实际模拟成交。",
                queues=queues)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", help="Published close date YYYY-MM-DD")
    args = parser.parse_args()
    get_config()
    print(json.dumps(preview(args.day), ensure_ascii=False, indent=2, allow_nan=False))
