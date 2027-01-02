"""每日任务弹窗：今日 1/2/3 星任务、点击入口与任务日历颜色回归（离线）。"""

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import app as A  # noqa: E402
import storage  # noqa: E402
from dota_stats import daily_tasks, network, windows  # noqa: E402
from dota_stats.theme import DANGER, MUTED  # noqa: E402

CFG = {"userId": "111", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}

SAMPLE = {
    "dayId": "20270102",
    "candidates": [
        {"taskId": "general_damage_taken", "scope": "personal_general",
         "metric": "damage_taken", "star": 3, "target": 300000,
         "rewardSeasonPoint": 100},
        {"taskId": "hero_arc_warden_1", "scope": "personal_hero",
         "metric": "hero_damage", "heroName": "npc_dota_hero_arc_warden",
         "star": 2, "target": 825000, "rewardSeasonPoint": 80},
        {"taskId": "general_roshan_kills", "scope": "personal_general",
         "metric": "roshan_kills", "star": 1, "target": 1,
         "rewardSeasonPoint": 60},
    ],
    "completedTasks": [],
}


def _add_task_rows(db, uid, day, count):
    with storage.connect(db) as conn:
        for i in range(count):
            conn.execute(
                "INSERT INTO task_bonus_log(user_id, ended_at, game_date, "
                "task_bonus, source, computed_at) VALUES (?,?,?,?,?,?)",
                (uid, f"{day}T0{i}:00:00Z", day, 100, "test", "now"),
            )


class TestDailyTaskPure(unittest.TestCase):
    def test_format_tasks_and_order(self):
        heroes = {"arc_warden": "天穹守望者"}
        cands = daily_tasks.candidate_tasks(SAMPLE)
        self.assertEqual([t["star"] for t in cands], [1, 2, 3])
        texts = [daily_tasks.format_task_description(t, heroes) for t in cands]
        self.assertIn("击杀肉山 1 次", texts[0])
        self.assertIn("使用 天穹守望者 造成 825,000 点英雄伤害", texts[1])
        self.assertIn("承受 300,000 点伤害", texts[2])
        self.assertEqual(daily_tasks.star_label(1), "★ 1 星")
        self.assertEqual(daily_tasks.star_label(3), "★★★ 3 星")
        self.assertEqual(daily_tasks.reward_text(cands[0]), "奖励 +60 勇士积分")

    def test_week_calendar_starts_monday(self):
        weeks = daily_tasks.month_calendar(2027, 1)
        self.assertEqual(weeks[0][:4], [0, 0, 0, 0])  # 2027-01-01 是周五
        self.assertEqual(weeks[0][4], 1)
        self.assertEqual(daily_tasks.month_bounds(2027, 1), ("2027-01-01", "2027-01-31"))

    def test_datafetcher_calls_daily_task_endpoint(self):
        fetcher = network.DataFetcher(CFG, {})
        fetcher._token = "tok"
        fetcher._token_at = time.monotonic()
        with mock.patch.object(network, "api_get", return_value={"dayId": "x"}) as get:
            out = fetcher.fetch_daily_task()
        self.assertEqual(out, {"dayId": "x"})
        get.assert_called_once_with(
            "tok", network.API_BASE + "/api/daily-task/111", timeout=fetcher.api_timeout,
        )


class TestTaskCountsStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-task-count-")
        self.db = os.path.join(self.tmp, "ui.db")
        storage.init_db(self.db)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_counts_by_date_isolated_by_uid(self):
        _add_task_rows(self.db, "u1", "2027-01-01", 3)
        _add_task_rows(self.db, "u1", "2027-01-02", 2)
        _add_task_rows(self.db, "u2", "2027-01-01", 1)
        got = storage.task_counts_between(self.db, "u1", "2027-01-01", "2027-01-31")
        self.assertEqual(got, {"2027-01-01": 3, "2027-01-02": 2})
        self.assertEqual(storage.task_counts_between(self.db, "u2", "2027-01-01", "2027-01-31"),
                         {"2027-01-01": 1})


class TestTaskWindow(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-task-win-")
        cfg = dict(CFG, dbPath=os.path.join(self.tmp, "ui.db"))
        with mock.patch.object(A, "load_json", side_effect=lambda n: dict(cfg)
                               if n == "config.json" else {"nevermore": "影魔"}):
            self.app = A.App(self.root)
        self.app.fetcher.fetch_ranking = lambda: {"rank": 12}
        self.app.fetcher.fetch_info = lambda: {}
        self.app.fetcher.fetch_recent = lambda: {"matches": []}
        self.app.heroes = {"arc_warden": "天穹守望者"}
        self.uid = self.app.identities[0]["uid"]

    def tearDown(self):
        self.app._on_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_overview_task_counts_are_clickable(self):
        today_task = self.app._card_slots[0][2][4]
        yday_task = self.app._card_slots[0][2][6]
        for label in (today_task, yday_task):
            self.assertEqual(str(label.cget("cursor")), "hand2")
            self.assertTrue(label.bind("<Button-1>"))
        with mock.patch.object(self.app, "_show_task_window") as show:
            today_task.event_generate("<Button-1>", when="now")
            show.assert_called_once_with(self.uid)
        with mock.patch.object(self.app, "_show_task_window") as show:
            yday_task.event_generate("<Button-1>", when="now")
            show.assert_called_once_with(self.uid)

    def test_today_tasks_render_1_2_3_star_and_completed(self):
        win = windows.TaskWindow(self.root, self.app, self.uid,
                                 auto_load=False, today="2027-01-05")
        try:
            payload = dict(SAMPLE, completedTasks=[{
                "taskId": "general_tower_kills", "scope": "personal_general",
                "metric": "tower_kills", "star": 3, "target": 6,
                "rewardSeasonPoint": 100,
            }])
            win._apply_task_data(payload, None)
            self.assertEqual(len(win.task_rows), 4)
            texts = [(r["badge"].cget("text"), r["desc"].cget("text"),
                      r["status"].cget("text")) for r in win.task_rows]
            self.assertEqual(texts[0][0], "★ 1 星")
            self.assertIn("击杀肉山 1 次", texts[0][1])
            self.assertEqual(texts[0][2], "未完成")
            self.assertIn("使用 天穹守望者 造成 825,000 点英雄伤害", texts[1][1])
            self.assertEqual(texts[3][2], "已完成")
            self.assertIn("摧毁 6 座防御塔", texts[3][1])
            self.assertIn("今日已完成 1 次", win.lbl_today_stat.cget("text"))
        finally:
            win.destroy()

    def test_calendar_colors_3_gray_and_0_1_2_red(self):
        _add_task_rows(self.app.db_path, self.uid, "2027-01-01", 3)
        _add_task_rows(self.app.db_path, self.uid, "2027-01-02", 1)
        _add_task_rows(self.app.db_path, self.uid, "2027-01-03", 2)
        win = windows.TaskWindow(self.root, self.app, self.uid,
                                 auto_load=False, today="2027-01-05")
        try:
            cells = {c["date"]: c for c in win.cal_cells}
            d1 = cells["2027-01-01"]
            self.assertEqual(d1["count"], 3)
            self.assertEqual(d1["label"].cget("text"), "任务 3 次")
            self.assertEqual(str(d1["label"].cget("fg")), MUTED)
            self.assertNotIn("bold", str(d1["label"].cget("font")))
            for day, cnt in (("2027-01-02", 1), ("2027-01-03", 2), ("2027-01-04", 0)):
                c = cells[day]
                self.assertEqual(c["count"], cnt)
                self.assertEqual(c["label"].cget("text"), f"任务 {cnt} 次")
                self.assertEqual(str(c["label"].cget("fg")), DANGER)
                self.assertIn("bold", str(c["label"].cget("font")))
            # 未来日期不显示红色任务次数
            self.assertEqual(cells["2027-01-06"]["state"], "future")
            self.assertEqual(cells["2027-01-06"]["label"].cget("text").strip(), "")
            # 翻到上个月再翻回本月仍正常
            win._shift_month(-1)
            self.assertEqual(win.lbl_month.cget("text"), "2026 年 12 月")
            win._shift_month(1)
            self.assertEqual(win.lbl_month.cget("text"), "2027 年 1 月")
        finally:
            win.destroy()


if __name__ == "__main__":
    unittest.main()
