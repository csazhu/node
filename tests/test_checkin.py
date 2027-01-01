"""概览卡新增两行：个人等级（勇士+会员）与周年庆签到积分 / 未签到提醒。

计算口径与渲染都以纯逻辑 + 隐藏窗口验证，不联网（遵守 R050 隔离口径）。
"""

import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import app as A  # noqa: E402
from dota_stats import domain  # noqa: E402
from dota_stats.ui_fetch import UIFetchMixin  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}

# 真实接口 checkInBoard 的裁剪样本：season 为积分，memberDays 是道具不计入
BOARD = {
    "period": "2026-12",
    "checkedToday": False,
    "flips": [
        {"day": "2026-12-01", "type": "season", "amount": 200},
        {"day": "2026-12-02", "type": "season", "amount": 100},
        {"day": "2026-12-04", "prize": {"type": "memberDays", "amount": 3}},
        {"day": "2026-12-07", "type": "season", "amount": 500},
        {"day": "2026-12-12", "prize": {"type": "resetVoucher", "amount": 1}},
        {"day": "2026-12-17", "type": "member", "amount": 50},
    ],
    "prizes": [{"at": 4, "type": "memberDays", "amount": 3}],
}


class TestPureRules(unittest.TestCase):
    def test_total_level_is_warrior_plus_member(self):
        self.assertEqual(domain.total_level(78, 22), 100)
        self.assertEqual(domain.total_level(0, 0), 0)
        self.assertIsNone(domain.total_level(None, 22), "缺勇士等级时视为未知")
        self.assertIsNone(domain.total_level(78, None), "缺会员等级时视为未知")

    def test_checkin_sum_only_counts_points(self):
        points, checked = domain.checkin_summary(BOARD)
        self.assertEqual(points, 850, "只加 season/member 积分，不含会员天数与重置券")
        self.assertIs(checked, False)

    def test_checkin_summary_handles_missing_board(self):
        self.assertEqual(domain.checkin_summary(None), (None, None))
        self.assertEqual(domain.checkin_summary({}), (0, None), "无 flips 记 0 分")

    def test_holiday_prize_season_points_counted(self):
        """元旦/节日大奖是 prize:{type:season,amount:2000}，必须算签到积分。"""
        board = {
            "period": "2027-01",
            "checkedToday": True,
            "flips": [
                {"day": "2027-01-01", "prize": {"type": "season", "amount": 2000}},
            ],
            "prizes": [{"at": 1, "type": "season", "amount": 2000}],
        }
        self.assertEqual(domain.checkin_summary(board), (2000, True))
        self.assertEqual(domain.checkin_today_gain(board, today="2027-01-01"),
                         ("2,000 分", True))
        self.assertEqual(domain.checkin_reward(board["flips"][0]),
                         ("season", 2000, "2,000 分", 2000))
        app = A.App.__new__(A.App)
        fields = UIFetchMixin._info_fields(app, {
            "seasonLevel": 78, "memberLevel": 22, "checkInBoard": board,
        })
        self.assertEqual(fields["checkinPoints"], 2000)
        self.assertIs(fields["checkinToday"], True)
        self.assertEqual(fields["checkinTodayText"], "2,000 分")

    def test_holiday_prize_member_points_counted(self):
        board = {"period": "2027-02", "checkedToday": True, "flips": [
            {"day": "2027-02-06", "prize": {"type": "member", "amount": 100}},
        ]}
        self.assertEqual(domain.checkin_summary(board), (100, True))
        self.assertEqual(domain.checkin_today_gain(board, today="2027-02-06"),
                         ("100 分", True))
        self.assertEqual(domain.checkin_reward(board["flips"][0]),
                         ("member", 100, "100 分", 100))

    def test_today_gain_shows_points_when_checked(self):
        board = dict(BOARD, checkedToday=True)
        board["flips"] = BOARD["flips"] + [
            {"day": "2026-12-17", "type": "season", "amount": 100}]
        text, is_point = domain.checkin_today_gain(board, today="2026-12-17")
        self.assertEqual(text, "100 分")
        self.assertTrue(is_point)

    def test_today_gain_shows_prize_name_on_item_day(self):
        """4/12/20/28 号翻出来的是道具，不能显示「今日 0 分」。"""
        board = dict(BOARD, checkedToday=True)
        text, is_point = domain.checkin_today_gain(board, today="2026-12-04")
        self.assertEqual(text, "会员 3 天")
        self.assertFalse(is_point)
        text, _ = domain.checkin_today_gain(board, today="2026-12-12")
        self.assertEqual(text, "重置券 1 张")

    def test_today_gain_empty_when_not_checked(self):
        self.assertEqual(domain.checkin_today_gain(BOARD, today="2026-12-17"), (None, False))
        self.assertEqual(domain.checkin_today_gain(None), (None, False))

    def test_today_gain_falls_back_to_last_cell(self):
        """时区边界上找不到今天的格子（板子还没翻）时退回最后一格，不留空白。"""
        board = dict(BOARD, checkedToday=True)
        text, _ = domain.checkin_today_gain(board, today="2026-12-25")
        self.assertEqual(text, "50 分", "最后一格是 12-17 的 member 50 分")

    def test_info_fields_extract_level_and_checkin(self):
        app = A.App.__new__(A.App)  # 只借方法，不建窗口/库
        fields = UIFetchMixin._info_fields(app, {
            "seasonLevel": 78, "memberLevel": 22, "matchCount": 10, "winCount": 5,
            "checkInBoard": BOARD,
        })
        self.assertEqual(fields["totalLevel"], 100)
        self.assertEqual(fields["checkinPoints"], 850)
        self.assertIs(fields["checkinToday"], False)

    def test_info_fields_keep_points_from_aggregated_profile(self):
        """render / collect 兜底路径传入聚合后的 profile（无 checkInBoard），
        签到字段必须原样沿用，不能被算成 0 / 未知。"""
        app = A.App.__new__(A.App)
        fields = UIFetchMixin._info_fields(app, {
            "seasonLevel": 78, "memberLevel": 22,
            "checkinPoints": 2150, "checkinToday": True,
        })
        self.assertEqual(fields["checkinPoints"], 2150)
        self.assertIs(fields["checkinToday"], True)
        self.assertEqual(fields["totalLevel"], 100)


class TestOverviewCardRows(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-checkin-ui-")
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

    def _slot_texts(self):
        cells = self.app._card_slots[0]
        return {
            "member": cells[0][0].cget("text"),
            "level": cells[0][1].cget("text"),
            "rank": cells[1][0].cget("text"),
            "points": cells[1][1].cget("text"),
            "warn": cells[1][2].cget("text"),
        }

    def test_card_shows_holiday_prize_points_after_manual_checkin(self):
        """2027-01 元旦第 1 次签到是大奖 2000 分：手动签到后不能显示 0。"""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        board = {
            "period": today[:7],
            "checkedToday": True,
            "flips": [{"day": today, "prize": {"type": "season", "amount": 2000}}],
            "prizes": [{"at": 1, "type": "season", "amount": 2000}],
        }
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": board})
        texts = self._slot_texts()
        self.assertEqual(texts["points"], "签到积分 2,000")
        self.assertEqual(texts["warn"], "今日 2,000 分")

    def test_card_shows_level_and_checkin_points(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": dict(BOARD)})
        texts = self._slot_texts()
        self.assertTrue(texts["member"].startswith("自己"))
        self.assertEqual(texts["level"], "等级 100")
        self.assertEqual(texts["points"], "签到积分 850")
        self.assertEqual(texts["warn"], "今日未签到", "未签到显示黄字提醒")

    def test_gap_number_is_enlarged_and_highlighted(self):
        """「距 N 级还差」的缺口数值单独放大并换强调色，与前面的说明文字分开。"""
        from dota_stats import theme
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": dict(BOARD)})
        season = self.app._card_slots[0][2]
        member = self.app._card_slots[0][3]
        # 「距 79 级还差」用灰小字，数值单独一格
        self.assertEqual(season[1].cget("text"), "距 79 级还差")
        self.assertEqual(season[2].cget("text"),
                         domain.fmt_gap(self.app.profile["seasonNeed"]))
        self.assertEqual(member[1].cget("text"), "距 23 级还差")
        for cell in (season[2], member[2]):
            self.assertIn(cell.cget("style"), ("CardSubNum.TLabel", "CardSubNumSelf.TLabel"))
        style = A.ttk.Style()
        font = str(style.lookup("CardSubNum.TLabel", "font"))
        self.assertIn("18", font, "缺口数值字号应为 18")
        self.assertEqual(style.lookup("CardSubNum.TLabel", "foreground"), theme.FULL,
                         "缺口数值用满级金色，比普通强调色更醒目")

    def test_gap_number_drops_thousands_separator_from_four_digits(self):
        """缺口数值 4 位以上不带千分位逗号（1000 → 1000，不是 1,000）。"""
        self.assertEqual(domain.fmt_gap(999), "999")
        self.assertEqual(domain.fmt_gap(1000), "1000", "4 位起就不写逗号")
        self.assertEqual(domain.fmt_gap(6642), "6642")
        self.assertEqual(domain.fmt_gap(52000), "52000")
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "seasonNextLevelPoint": 7800,
                                "seasonCurrrentLevelPoint": 1158,
                                "memberNextLevelPoint": 2050,
                                "memberCurrentLevelPoint": 700,
                                "checkInBoard": dict(BOARD)})
        season = self.app._card_slots[0][2]
        member = self.app._card_slots[0][3]
        self.assertNotIn(",", season[2].cget("text"), "4 位缺口不能带逗号")
        self.assertEqual(season[2].cget("text"), "6642", "7800-1158，四位连写")
        self.assertEqual(member[2].cget("text"), "1350", "2050-700，四位连写")

    def test_card_hides_warning_after_checkin(self):
        """已签到不再显示黄字提醒，改成绿色的「今日 N 分」。"""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        checked = dict(BOARD, checkedToday=True, flips=BOARD["flips"] + [
            {"day": today, "type": "season", "amount": 100}])
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": checked})
        texts = self._slot_texts()
        self.assertEqual(texts["warn"], "今日 100 分")
        self.assertEqual(texts["points"], "签到积分 950")
        self.assertIn(self.app._card_slots[0][1][2].cget("style"),
                      ("CardDone.TLabel", "CardDoneSelf.TLabel"))
        # 同一天又补一笔 50 分：950 → 1,000
        more = dict(checked, flips=checked["flips"] + [
            {"day": today, "type": "season", "amount": 50}])
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": more})
        self.assertEqual(self._slot_texts()["points"], "签到积分 1,000")


if __name__ == "__main__":
    unittest.main()