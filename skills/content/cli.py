# -*- encoding: utf-8 -*-
"""
Content pipeline CLI

    python -m skills.content profile 中际旭创                     # profile (pure data)
    python -m skills.content article --stock 中际旭创             # WeChat article (profile mode)
    python -m skills.content article --topic 光模块               # WeChat article (report-summary mode)
    python -m skills.content interpret 中芯国际                   # investment interpretation (annual-corpus enhanced)
"""
from __future__ import annotations

import argparse
import json
import sys


def main() -> int:
    p = argparse.ArgumentParser(description="内容管线: 画像/公众号文章")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("profile", help="上市公司画像 (纯数据组装)")
    sp.add_argument("stock")
    sp.add_argument("--years", type=int, default=5)

    sa = sub.add_parser("article", help="公众号文章")
    sa.add_argument("--stock", default="", help="股票画像模式")
    sa.add_argument("--topic", default="", help="研报综述模式")
    sa.add_argument("--years", type=int, default=5)

    si = sub.add_parser("interpret",
                        help="投研解读 (画像+年报语料+六模块+五图)")
    si.add_argument("stock")
    si.add_argument("--years", type=int, default=5)
    si.add_argument("--annual-year", type=int, default=0,
                    help="指定年报年度 (缺省最新已下载)")
    si.add_argument("--no-annual", action="store_true", help="不用年报语料")

    args = p.parse_args()
    if args.cmd == "profile":
        from skills.content.profile import build_company_profile, profile_digest
        prof = build_company_profile(args.stock, args.years)
        print(json.dumps({k: prof[k] for k in
                          ("name", "ts_code", "ok_sections", "failed_sections")},
                         ensure_ascii=False))
        print("\n---- 摘要 ----\n", profile_digest(prof))
        return 0
    if args.cmd == "article":
        from skills.content.article import write_stock_article, write_topic_article
        res = (write_topic_article(args.topic) if args.topic
               else write_stock_article(args.stock, args.years))
        print(json.dumps({k: v for k, v in res.items() if k != "preview"},
                         ensure_ascii=False, indent=1))
        print("\n---- 预览 ----\n", res["preview"])
        return 0
    if args.cmd == "interpret":
        from skills.content.article import write_stock_article
        res = write_stock_article(
            args.stock, args.years,
            annual_year=args.annual_year or None,
            use_annual=not args.no_annual)
        print(json.dumps({k: v for k, v in res.items() if k != "preview"},
                         ensure_ascii=False, indent=1))
        print("\n---- 预览 ----\n", res["preview"])
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
