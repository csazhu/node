"""自动签到：签到板落 SQLite（checkin_log）、去重、开关默认开启与签到后界面刷新。"""

import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import app as A  # noqa: E402
import storage as S  # noqa: E402
from dota_stats import domain  # noqa: E402
from dota_stats.config import PREF_AUTO_CHECKIN  # noqa: E402
from dota_stats.network import AlreadyCheckedIn  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


def utc_day(offset=0):
    d = datetime.now(timezone.utc) + timedelta(days=offset)
    return d.strftime("%Y-%m-%d")


def make_board(checked=False, include_today=False, extra_days=1, prize=False):
    """构造签到板：默认含过去 extra_days 天（season 50 分），今天按需翻/未翻。"""
    flips = []
    for i in range(extra_days, 0, -1):
        flips.append({"day": utc_day(-i), "type": "season", "amount": 50})
    if include_today or checked:
        if prize:
            flips.append({"day": utc_day(), "prize": {"type": "memberDays", "amount": 3}})
        else:
            flips.append({"day": utc_day(), "type": "season", "amount": 100})
    return {
        "period": utc_day()[:7],
        "checkedToday": bool(checked),
        "flips": flips,
        "prizes": [{"at": 4, "type": "memberDays", "amount": 3}],
    }


class FakeFetcher:
    def __init__(self, checkin_resp=None, checkin_exc=None, info_resp=None,
                 fail_times=0):
        self.checkin_resp = checkin_resp
        self.checkin_exc = checkin_exc
        self.info_resp = info_resp
        self.fail_times = fail_times
        self.calls = []

    def fetch_checkin(self):
        self.calls.append("checkin")
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("boom")
        if self.checkin_exc is not None:
            raise self.checkin_exc
        return self.checkin_resp

    def fetch_info(self):
        self.calls.append("info")
        return self.info_resp


class TestCheckinReward(unittest.TestCase):
    def test_point_flip(self):
        self.assertEqual(domain.checkin_reward(
            {"day": "2026-12-01", "type": "season", "amount": 200}),
            ("season", 200, "200 分", 200))
        self.assertEqual(domain.checkin_reward(
            {"day": "2026-12-17", "type": "member", "amount": 50}),
            ("member", 50, "50 分", 50))

    def test_prize_flip_not_counted_as_points(self):
        self.assertEqual(domain.checkin_reward(
            {"day": "2026-12-04", "prize": {"type": "memberDays", "amount": 3}}),
            ("memberDays", 3, "会员 3 天", 0))
        self.assertEqual(domain.checkin_reward(
            {"day": "2026-12-12", "prize": {"type": "resetVoucher", "amount": 1}}),
            ("resetVoucher", 1, "重置券 1 张", 0))

    def test_holiday_prize_point_flip_counted(self):
        self.assertEqual(domain.checkin_reward(
            {"day": "2027-01-01", "prize": {"type": "season", "amount": 2000}}),
            ("season", 2000, "2,000 分", 2000))
        self.assertEqual(domain.checkin_reward(
            {"day": "2027-02-06", "prize": {"type": "member", "amount": 100}}),
            ("member", 100, "100 分", 100))

    def test_bad_flip(self):
        self.assertEqual(domain.checkin_reward(None), ("", 0, "", 0))


class TestCheckinStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-checkin-db-")
        self.db = os.path.join(self.tmp, "t.db")
        S.init_db(self.db)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sync_writes_history_and_today_unchecked(self):
        board = make_board(checked=False, extra_days=1)
        board["flips"].append(
            {"day": utc_day(-2), "prize": {"type": "memberDays", "amount": 3}})
        row = S.sync_checkin_board(self.db, "u1", board, today=utc_day(),
                                   now=datetime(2026, 12, 30, 10, 0, 0))
        self.assertIs(row["checked"], False, "今天没翻要写未签到")
        self.assertEqual(row["points"], 0)
        rows = {r["day"]: r for r in S.list_checkins(self.db, "u1")}
        self.assertIs(rows[utc_day(-1)]["checked"], True)
        self.assertEqual(rows[utc_day(-1)]["reward_text"], "50 分")
        self.assertEqual(rows[utc_day(-1)]["points"], 50)
        self.assertEqual(rows[utc_day(-1)]["checked_at"], "",
                         "历史格不知道具体签到时间，留空不乱填")
        self.assertEqual(rows[utc_day(-2)]["reward_text"], "会员 3 天")
        self.assertEqual(rows[utc_day(-2)]["reward_type"], "memberDays")
        self.assertEqual(row["total_points"], 50, "只累计积分，不含道具")

    def test_sync_holiday_prize_points_into_checkin_log(self):
        """手动签到拉回来的元旦 2000 分大奖要正确入库并计入总积分。"""
        day = utc_day()
        board = {
            "period": day[:7],
            "checkedToday": True,
            "flips": [{"day": day,
                       "prize": {"type": "season", "amount": 2000}}],
            "prizes": [{"at": 1, "type": "season", "amount": 2000}],
        }
        row = S.sync_checkin_board(self.db, "u1", board, today=day,
                                   now=datetime(2027, 1, 1, 10, 24, 41))
        self.assertIs(row["checked"], True)
        self.assertEqual(row["reward_type"], "season")
        self.assertEqual(row["reward_amount"], 2000)
        self.assertEqual(row["reward_text"], "2,000 分")
        self.assertEqual(row["points"], 2000)
        self.assertEqual(row["total_points"], 2000)

    def test_auto_checkin_records_time_source_and_preserves_it(self):
        unchecked = make_board(checked=False, extra_days=1)
        S.sync_checkin_board(self.db, "u1", unchecked, today=utc_day())
        checked = make_board(checked=True, extra_days=1)
        row = S.sync_checkin_board(
            self.db, "u1", checked, today=utc_day(),
            now=datetime(2026, 12, 30, 10, 20, 30), source="auto")
        self.assertIs(row["checked"], True)
        self.assertEqual(row["reward_text"], "100 分")
        self.assertEqual(row["points"], 100)
        self.assertEqual(row["source"], "auto")
        self.assertEqual(row["checked_at"], "2026-12-30 10:20:30")
        self.assertEqual(row["total_points"], 150)
        # 下一轮普通同步（时间已过）不能覆盖真实签到时间与来源
        S.sync_checkin_board(
            self.db, "u1", checked, today=utc_day(),
            now=datetime(2026, 12, 30, 11, 0, 0))
        again = S.get_checkin(self.db, "u1", utc_day())
        self.assertEqual(again["checked_at"], "2026-12-30 10:20:30")
        self.assertEqual(again["source"], "auto")
        # 旧快照说未签到也不能把已签到降级回 0
        S.sync_checkin_board(self.db, "u1", unchecked, today=utc_day())
        self.assertIs(S.is_checked_in(self.db, "u1", utc_day()), True)

    def test_mark_checkin_is_idempotent(self):
        a = S.mark_checkin(self.db, "u1", "2026-12-30", period="2026-12",
                           source="auto", checked_at="2026-12-30 09:00:00")
        b = S.mark_checkin(self.db, "u1", "2026-12-30", source="sync",
                           checked_at="2026-12-30 09:05:00")
        self.assertEqual(a["checked_at"], "2026-12-30 09:00:00")
        self.assertEqual(b["checked_at"], "2026-12-30 09:00:00", "已有签到时间不覆盖")
        self.assertIs(b["checked"], True)

    def test_users_are_isolated(self):
        S.mark_checkin(self.db, "u1", utc_day())
        self.assertIs(S.is_checked_in(self.db, "u1", utc_day()), True)
        self.assertIs(S.is_checked_in(self.db, "u2", utc_day()), False)


class TestAutoCheckinWorker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-checkin-worker-")
        self.db = os.path.join(self.tmp, "t.db")
        S.init_db(self.db)
        self.app = A.App.__new__(A.App)
        self.app.cfg = dict(CFG)
        self.app.db_path = self.db
        self.app._closed = False
        self.app.uid = "u1"
        self.cancel = threading.Event()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, fetcher, info, max_attempts=2):
        return self.app._auto_checkin_worker(
            "u1", fetcher, info, self.cancel, max_attempts, 0)

    def test_unchecked_and_enabled_posts_once_then_updates_db(self):
        info = {"seasonLevel": 78, "checkInBoard": make_board(checked=False)}
        new_info = {"seasonLevel": 78, "checkInBoard": make_board(checked=True)}
        f = FakeFetcher(checkin_resp=new_info)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        self.assertIs(after, new_info)
        self.assertEqual(f.calls, ["checkin"])
        row = S.get_checkin(self.db, "u1", utc_day())
        self.assertIs(row["checked"], True)
        self.assertEqual(row["reward_text"], "100 分")
        self.assertEqual(row["source"], "auto")
        self.assertTrue(row["checked_at"], "要记录签到时间")
        self.assertEqual(row["total_points"], 150)

    def test_already_checked_in_db_skips_post(self):
        S.mark_checkin(self.db, "u1", utc_day())
        info = {"checkInBoard": make_board(checked=False)}
        f = FakeFetcher(checkin_resp={"checkInBoard": make_board(checked=True)})
        after, posted = self._run(f, info)
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [], "库里已签到就不能再发签到请求")
        self.assertIs(S.get_checkin(self.db, "u1", utc_day())["checked"], True)

    def test_board_checked_today_skips_post_and_syncs_reward(self):
        info = {"checkInBoard": make_board(checked=True, prize=True)}
        f = FakeFetcher(checkin_resp={"checkInBoard": make_board(checked=True)})
        after, posted = self._run(f, info)
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [])
        row = S.get_checkin(self.db, "u1", utc_day())
        self.assertIs(row["checked"], True)
        self.assertEqual(row["reward_text"], "会员 3 天")
        self.assertEqual(row["points"], 0)
        self.assertEqual(row["total_points"], 50, "道具日不加积分")

    def test_toggle_off_skips_post_but_records_status(self):
        S.set_meta(self.db, PREF_AUTO_CHECKIN, "0")
        info = {"checkInBoard": make_board(checked=False)}
        f = FakeFetcher(checkin_resp={"checkInBoard": make_board(checked=True)})
        after, posted = self._run(f, info)
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [], "关闭自动签到后只记录状态、不签到")
        row = S.get_checkin(self.db, "u1", utc_day())
        self.assertIs(row["checked"], False)

    def test_default_on_even_without_meta_record(self):
        self.assertIs(self.app._auto_checkin_enabled(), True, "自动签到默认开启")
        S.set_meta(self.db, PREF_AUTO_CHECKIN, "0")
        self.assertIs(self.app._auto_checkin_enabled(), False)
        S.set_meta(self.db, PREF_AUTO_CHECKIN, "1")
        self.assertIs(self.app._auto_checkin_enabled(), True)

    def test_config_fallback_when_no_meta(self):
        self.app.cfg["autoCheckin"] = 0
        self.assertIs(self.app._auto_checkin_enabled(), False)
        S.set_meta(self.db, PREF_AUTO_CHECKIN, "1")
        self.assertIs(self.app._auto_checkin_enabled(), True, "用户选择优先于 config 默认")

    def test_full_board_unchecked_skips_post(self):
        flips = [{"day": f"2026-12-{d:02d}", "type": "season", "amount": 10}
                 for d in range(1, 29)]
        board = {"period": "2026-12", "checkedToday": False, "flips": flips}
        f = FakeFetcher(checkin_resp={"checkInBoard": make_board(checked=True)})
        after, posted = self._run(f, {"checkInBoard": board})
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [], "翻满 28 天后不再发签到请求")

    def test_409_already_checked_refetches_info(self):
        info = {"checkInBoard": make_board(checked=False)}
        checked_info = {"checkInBoard": make_board(checked=True)}
        f = FakeFetcher(checkin_exc=AlreadyCheckedIn(), info_resp=checked_info)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        self.assertIs(after, checked_info)
        self.assertEqual(f.calls, ["checkin", "info"])
        row = S.get_checkin(self.db, "u1", utc_day())
        self.assertIs(row["checked"], True)
        self.assertEqual(row["reward_text"], "100 分")

    def test_response_without_board_refetches_info(self):
        info = {"checkInBoard": make_board(checked=False)}
        checked_info = {"checkInBoard": make_board(checked=True)}
        f = FakeFetcher(checkin_resp={"ok": True}, info_resp=checked_info)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        self.assertIs(after, checked_info)
        self.assertEqual(f.calls, ["checkin", "info"])
        row = S.get_checkin(self.db, "u1", utc_day())
        self.assertIs(row["checked"], True)
        self.assertEqual(row["source"], "auto")

    def test_partial_board_response_merges_into_old_info(self):
        """签到响应只带签到板（缺资料字段）且回查失败时，只并签到板别冲掉资料。"""
        info = {"seasonLevel": 78, "checkInBoard": make_board(checked=False)}
        checked_board = make_board(checked=True)
        f = FakeFetcher(checkin_resp={"checkInBoard": checked_board}, info_resp=None)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        self.assertEqual(after.get("seasonLevel"), 78, "旧资料字段必须保留")
        self.assertIs(after["checkInBoard"]["checkedToday"], True)
        self.assertEqual(f.calls, ["checkin", "info"])
        self.assertIs(S.get_checkin(self.db, "u1", utc_day())["checked"], True)

    def test_success_without_board_marks_checked_to_avoid_repeat(self):
        info = {"checkInBoard": make_board(checked=False)}
        f = FakeFetcher(checkin_resp={"ok": True}, info_resp=None)
        after, posted = self._run(f, info)
        self.assertIs(posted, False)
        self.assertIs(after, info)
        row = S.get_checkin(self.db, "u1", utc_day())
        self.assertIs(row["checked"], True, "签到成功但没拿到板子也要先记已签，防重复")
        self.assertEqual(row["source"], "auto")

    def test_failed_post_leaves_unchecked_for_next_round(self):
        info = {"checkInBoard": make_board(checked=False)}
        f = FakeFetcher(checkin_resp={"checkInBoard": make_board(checked=True)},
                        fail_times=2)
        after, posted = self._run(f, info, max_attempts=2)
        self.assertIs(posted, False)
        self.assertEqual(f.calls, ["checkin", "checkin"])
        row = S.get_checkin(self.db, "u1", utc_day())
        self.assertIs(row["checked"], False)

    def test_missing_board_does_not_blind_post(self):
        f = FakeFetcher(checkin_resp={"checkInBoard": make_board(checked=True)})
        after, posted = self._run(f, {"seasonLevel": 78})
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [])


class TestAutoCheckinUI(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-checkin-ui-")
        self.cfg = dict(CFG, dbPath=os.path.join(self.tmp, "ui.db"))
        with mock.patch.object(A, "load_json", side_effect=lambda n: dict(self.cfg)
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
            "points": cells[1][1].cget("text"),
            "warn": cells[1][2].cget("text"),
            "warn_style": cells[1][2].cget("style"),
        }

    def test_toggle_default_on_and_persists(self):
        self.assertEqual(int(self.app.auto_checkin_var.get()), 1, "自动签到默认开启")
        self.assertEqual(str(self.app.auto_checkin_chk.cget("text")), "自动签到")
        with mock.patch.object(self.app, "_begin_fetch") as begin:
            self.app.auto_checkin_chk.invoke()   # 关
            self.assertEqual(int(self.app.auto_checkin_var.get()), 0)
            self.assertEqual(
                S.get_meta(self.app.db_path, PREF_AUTO_CHECKIN, None), "0")
            self.assertFalse(begin.called, "关掉不需要立刻取数")
            self.app.auto_checkin_chk.invoke()   # 开
            self.assertEqual(int(self.app.auto_checkin_var.get()), 1)
            self.assertEqual(
                S.get_meta(self.app.db_path, PREF_AUTO_CHECKIN, None), "1")
            self.assertTrue(begin.called, "重新开启立刻检查并补签")

    def test_saved_off_is_restored_on_restart(self):
        S.set_meta(self.app.db_path, PREF_AUTO_CHECKIN, "0")
        root2 = A.tk.Tk()
        root2.withdraw()
        try:
            with mock.patch.object(A, "load_json", side_effect=lambda n: dict(self.cfg)
                                   if n == "config.json" else {"nevermore": "影魔"}):
                app2 = A.App(root2)
            try:
                self.assertEqual(int(app2.auto_checkin_var.get()), 0,
                                 "用户关过自动签到，重启沿用关闭")
            finally:
                app2._on_close()
        finally:
            try:
                root2.destroy()
            except Exception:
                pass

    def test_card_updates_after_checkin_triggered(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": make_board(checked=False)})
        before = self._slot_texts()
        self.assertEqual(before["warn"], "今日未签到")
        self.assertIn(before["warn_style"], ("CardWarn.TLabel", "CardWarnSelf.TLabel"))
        self.assertEqual(before["points"], "签到积分 50")
        checked = make_board(checked=True)
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "checkInBoard": checked})
        after = self._slot_texts()
        self.assertEqual(after["warn"], "今日 100 分")
        self.assertIn(after["warn_style"], ("CardDone.TLabel", "CardDoneSelf.TLabel"))
        self.assertEqual(after["points"], "签到积分 150")


if __name__ == "__main__":
    unittest.main()