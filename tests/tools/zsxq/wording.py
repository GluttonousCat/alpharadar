# -*- encoding: utf-8 -*-
"""A channel of the tests' own, in place of the real one: its names as the environment
would give them, and what it prints on a page. Nothing here names a real account."""

NAMES = dict(account=r"乙\s*[哥姐]|丙\s*哥", account_name=r"乙\s*哥", account_start="[乙丙]",
             platform=r"(?:甲\s*)?方\s*星\s*球", platform_short=r"星\s*球", tail=r"资\s*讯\s*圈", tail_start="哥",
             follow="读资讯圈", handle="zxq", handle_digits=r"[1lIt]?848", slogan=r"每\s*日\s*更\s*新")
AD, WECHAT, LABEL, SIGN, QR = ("每日更新", "加微信：zxq1848", "甲方星球：乙哥的资讯圈", "公众号：乙哥读研报",
                               "微信扫码加入「乙哥的资讯圈」")
