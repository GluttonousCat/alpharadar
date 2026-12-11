# -*- encoding: utf-8 -*-
"""tools/cninfo filters: category vocabulary and full-text screening (no network)."""
from __future__ import annotations

import pytest

from tools.cninfo.filters import (classify_category, is_full_periodic_report,
                                  is_hk_report, parse_report_year, pick_full_report)


@pytest.mark.parametrize("title, category", [
    ("2026年第一季度报告", "yjdbg"),
    ("2026年三季度报告", "sjdbg"),
    ("2026年半年度报告", "bndbg"),            # contains the substring "年度报告"
    ("中国平安2026年中期报告", "bndbg"),      # some A+H issuers title the interim report this way
    ("2025年年度报告", "ndbg"),
    ("关于召开2025年年度股东大会的通知", "other"),
])
def test_classify_category(title, category):
    assert classify_category(title) == category


@pytest.mark.parametrize("title, full", [
    ("2025年年度报告", True),
    ("2025年年度报告摘要", False),
    ("2025年年度报告（英文版）", False),
    ("2025年年度报告（修订版）", False),
    ("中国平安2026年中期报告", True),
    ("中国平安2026年中期报告摘要", False),
])
def test_is_full_periodic_report(title, full):
    assert is_full_periodic_report(title) is full


def test_pick_full_report_prefers_the_annual_report_then_the_latest():
    summary = {"announcementTitle": "2025年年度报告摘要", "announcementTime": 2}
    interim = {"announcementTitle": "2025年半年度报告", "announcementTime": 3}
    original = {"announcementTitle": "2025年年度报告", "announcementTime": 1}
    later = {"announcementTitle": "2025年年度报告", "announcementTime": 2}
    assert pick_full_report([summary, interim, original]) is original
    assert pick_full_report([original, later]) is later
    assert pick_full_report([summary]) is None


def test_parse_report_year():
    assert parse_report_year("2024年年度报告") == 2024
    assert parse_report_year("年度报告") is None


@pytest.mark.parametrize("a_title, hk_title, hk_time", [
    ("兖矿能源2025年年度报告全文", "2025年H股年度报告", 1),  # 600188.SH
    ("建设银行2025年度报告", "建设银行H股公告-2025年年度报告", 2),  # 601939.SH
    ("中国银行股份有限公司2025年年度报告", "H股公告-2025年年度报告", 1),  # 601988.SH
    ("中芯国际2025年年度报告", "港股公告：2025年年报", 2),  # 688981.SH
    ("中国平安2026年中期报告", "2026年H股中期报告", 2),
])
def test_pick_full_report_prefers_a_share_and_keeps_hk_fallback(a_title, hk_title, hk_time):
    a_share = {"announcementTitle": a_title, "announcementTime": 1}
    hk = {"announcementTitle": hk_title, "announcementTime": hk_time}
    hk_later = {**hk, "announcementTime": hk_time + 1}
    assert not is_hk_report(a_title)
    assert is_hk_report(hk_title) and is_full_periodic_report(hk_title)
    assert pick_full_report([hk, a_share]) is a_share
    assert pick_full_report([hk, hk_later]) is hk_later
