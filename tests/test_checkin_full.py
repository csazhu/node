"""签到板翻满 28 天后：不再提示「今日未签到」，改灰字「签到已满」（不抢眼）。

口径：flips 按 day 去重计数，≥ 28 即视为满（接口 prizes.at 最大 28）；
板子缺失返回 None（未知，界面保持占位），未满返回 False（照常提示待办）。
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import app as A  # noqa: E402
from dota_stats import domain  # noqa: E402
from dota_stats.ui_fetch import UIFetchMixin  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


def board(days, checked=False):
    return {
        "period": "2026-12",
        "checkedToday": checked,
        "flips": [{"day": f"2026-12-{d:02d}", "type": "season", "amount": 100}
                  for d in days],
        "prizes": [{"at": 4, "type": "memberDays", "amount": 3}],
    }


FULL = board(range(1, 29))          # 1~28 号，28 天翻满
PART = board(range(1, 28))          # 27 天，还差一格


class TestCheckinFullRule(unittest.TestCase):
    def test_full_board_is_detected(self):
        self.assertIs(domain.checkin_full(FULL), True)

    def test_partial_board_is_not_full(self):
        self.assertIs(domain.checkin_full(PART), False)

    def test_missing_board_is_unknown(self):
        self.assertIsNone(domain.checkin_full(None))
        self.assertIsNone(domain.checkin_full("oops"))

    def test_duplicate_days_do_not_fake_full(self):
        """接口补数造成重复日期时按 day 去重，27 个不同日期连发两次仍不算满。"""
        dup = board([d for d in range(1, 28) for _ in range(2)])
        self.assertIs(domain.checkin_full(dup), False)

    def test_full_flag_flows_through_info_fields(self):
        app = A.App.__new__(A.App)  # 只借方法，不建窗口/库
        fields = UIFetchMixin._info_fields(app, {"checkInBoard": FULL})
        self.assertIs(fields["checkinFull"], True)
        # 聚合后的 profile（无 checkInBoard）必须沿用已有值，别被算回未知
        keep = UIFetchMixin._info_fields(app, {"checkinFull": True,
                                               "checkinPoints": 2700})
        self.assertIs(keep["checkinFull"], True)


class TestFullCardRendering(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-checkin-full-")
        cfg = dict(CFG, dbPath=os.path.join(self.tmp, "ui.db"))
        with mock.patch.object(A, "load_json", side_effect=lambda n: dict(cfg)
                               if n == "config.json" else {"nevermore": "影魔"}):
            self.app = A.App(self.root)
        self.app.fetcher.fetch_ranking = lambda: {"rank": 12}
        self.app.fetcher.fetch_info = lambda: {}
        self.app.fetcher.fetch_recent = lambda: {"matches": []}

    def tearDown(self):
        self.app._on_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _warn(self):
        return self.app._card_slots[0][1][2]

    def test_full_board_shows_idle_notice_instead_of_warning(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": FULL})
        self.assertEqual(self._warn().cget("text"), "签到已满")
        self.assertIn(self._warn().cget("style"), ("CardIdle.TLabel", "CardIdleSelf.TLabel"),
                         "已满是完成态，用不显眼的灰字而不是黄色待办")

    def test_partial_board_keeps_warning(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": PART})
        self.assertEqual(self._warn().cget("text"), "今日未签到")
        self.assertIn(self._warn().cget("style"), ("CardWarn.TLabel", "CardWarnSelf.TLabel"))

    def test_full_board_still_shows_today_gain_when_checked(self):
        """满 28 天且今日已签到：仍显示今日所获，不显示「签到已满」。"""
        checked = board(range(1, 29), checked=True)
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": checked})
        self.assertIn("今日", self._warn().cget("text"))
        self.assertIn(self._warn().cget("style"), ("CardDone.TLabel", "CardDoneSelf.TLabel"))


if __name__ == "__main__":
    unittest.main()
