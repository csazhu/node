"""概览卡「今日获得 xx / 昨日获得 xx」：按游戏日汇总，界面只读库、未变不重绘。"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import app as A  # noqa: E402
import storage  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


def _utc_now():
    return datetime.now(timezone.utc)


class TestTodayPointsStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-today-")
        self.db = os.path.join(self.tmp, "ui.db")
        storage.init_db(self.db)
        self.today = storage.game_date_of(_utc_now().isoformat())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_empty_day_returns_zero(self):
        self.assertEqual(storage.today_points(self.db, "u1"), 0)
        self.assertEqual(storage.yesterday_points(self.db, "u1"), 0)
        self.assertEqual(storage.today_tasks(self.db, "u1"), 0)
        self.assertEqual(storage.yesterday_tasks(self.db, "u1"), 0)

    def test_task_bonus_log_and_daily_task_count(self):
        """带任务奖励的对局按任务分落 task_bonus_log，按游戏日统计次数。"""
        # 与 tests/test_efficiency 同款：N8 胜、600 秒、bp=160 含 100 任务奖励
        bonus_match = {
            "endedAt": self.today + "T04:00:00Z", "battlePoints": 160,
            "durationSec": 600, "win": True, "kills": 100, "deaths": 0,
            "assists": 0, "heroDamage": 0, "damageTaken": 0, "healing": 0,
            "towerKills": 0, "stuns": 0, "difficulty": 8,
        }
        plain_match = dict(bonus_match, endedAt=self.today + "T05:00:00Z",
                           battlePoints=60)
        storage.upsert_matches(self.db, "u1", [bonus_match, plain_match])
        storage.upsert_matches(self.db, "u2", [bonus_match])
        self.assertEqual(storage.today_tasks(self.db, "u1", self.today), 1)
        self.assertEqual(storage.today_tasks(self.db, "u2", self.today), 1,
                         "按 uid 隔离")
        with storage.connect(self.db) as conn:
            rows = conn.execute(
                "SELECT user_id, ended_at, task_bonus, game_date FROM task_bonus_log "
                "WHERE user_id='u1' ORDER BY ended_at").fetchall()
        self.assertEqual([(r["task_bonus"], r["game_date"]) for r in rows],
                         [(100, self.today), (0, self.today)])
        # 回填幂等：重复跑结果不变
        self.assertEqual(storage.backfill_task_bonus(self.db), 3)
        self.assertEqual(storage.today_tasks(self.db, "u1", self.today), 1)
        # 已存在对局再次 upsert（如其他人更新/导入/补日志）也要回填任务分表
        with storage.connect(self.db) as conn:
            conn.execute("DELETE FROM task_bonus_log WHERE user_id='u2'")
            conn.execute("DELETE FROM matches WHERE user_id='u1' AND ended_at=?",
                         (bonus_match["endedAt"],))
        self.assertEqual(storage.upsert_matches(self.db, "u1", [bonus_match]), 1)
        self.assertEqual(storage.upsert_matches(self.db, "u1", [bonus_match]), 0)
        self.assertEqual(storage.today_tasks(self.db, "u1", self.today), 1)
        # 已在 matches 里的他人对局，重复 upsert 也能把缺失的 task_bonus_log 补回来
        storage.upsert_matches(self.db, "u2", [bonus_match])
        self.assertEqual(storage.today_tasks(self.db, "u2", self.today), 1)

    def test_sums_only_today_and_own_uid(self):
        now = _utc_now()
        matches = [
            {"endedAt": (now - timedelta(minutes=10)).isoformat().replace("+00:00", "Z"),
             "battlePoints": 1200, "durationSec": 600, "win": True},
            {"endedAt": (now - timedelta(minutes=30)).isoformat().replace("+00:00", "Z"),
             "battlePoints": 1433, "durationSec": 700, "win": True},
            {"endedAt": (now - timedelta(days=2)).isoformat().replace("+00:00", "Z"),
             "battlePoints": 9999, "durationSec": 600, "win": True},
        ]
        storage.upsert_matches(self.db, "u1", matches)
        storage.upsert_matches(self.db, "u2", [matches[0]])
        self.assertEqual(storage.today_points(self.db, "u1", self.today), 2633)
        self.assertEqual(storage.today_points(self.db, "u2", self.today), 1200,
                         "按 uid 隔离")
        self.assertEqual(storage.today_points(self.db, "u1"), 2633,
                         "默认游戏日与 game_date_of 同口径")

    def test_yesterday_points_uses_prev_game_date(self):
        y, m, d = (int(v) for v in self.today.split("-"))
        yesterday = (date(y, m, d) - timedelta(days=1)).isoformat()
        storage.upsert_matches(self.db, "u1", [
            {"endedAt": yesterday + "T12:00:00Z",
             "battlePoints": 1800, "durationSec": 600, "win": True}])
        self.assertEqual(storage.yesterday_points(self.db, "u1", self.today), 1800)
        self.assertEqual(storage.today_points(self.db, "u1", yesterday), 1800,
                         "昨日与今日按游戏日分界一致")


class TestTodayPointsCard(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-today-ui-")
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

    def _labels(self):
        return self.app._card_slots[0][2][3], self.app._card_slots[0][2][5]

    def test_card_shows_two_gain_lines_beside_level(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22})
        uid = self.app.identities[0]["uid"]
        self.app.today_points[uid] = 2633
        self.app.yesterday_points[uid] = 1800
        self.app.today_tasks[uid] = 1
        self.app.yesterday_tasks[uid] = 2
        self.app._render_cards(force=True)
        today, yesterday = self._labels()
        cells = self.app._card_slots[0][2]
        self.assertEqual(today.cget("text"), "今日获得 2,633")
        self.assertEqual(cells[4].cget("text"), "任务 1 次")
        self.assertEqual(cells[4].cget("style"), "CardAlert.TLabel")
        self.assertEqual(yesterday.cget("text"), "昨日获得 1,800")
        self.assertEqual(cells[6].cget("text"), "任务 2 次")
        self.assertIn(cells[6].cget("style"), ("CardSub.TLabel", "CardSubSelf.TLabel"))
        self.assertIn(today.cget("style"), ("CardSub.TLabel", "CardSubSelf.TLabel"))
        self.assertIn(yesterday.cget("style"), ("CardSub.TLabel", "CardSubSelf.TLabel"))
        self.assertIn("(自己)", self.app._card_slots[0][2][0].cget("text"))
        self.assertEqual(len(cells), 7, "已去掉「还差 x 次」独立标签，今日行只保留获得与任务次数")
        # 两行小字是上下堆叠，不是同一行并排
        today.update_idletasks()
        self.assertLess(today.master.winfo_y(), yesterday.master.winfo_y())

    def test_task_done_is_gray_and_unfinished_is_red_enlarged(self):
        uid = self.app.identities[0]["uid"]
        self.app.today_tasks[uid] = 3
        self.app._render_cards(force=True)
        cells = self.app._card_slots[0][2]
        self.assertEqual(cells[4].cget("text"), "任务 3 次")
        self.assertEqual(cells[4].cget("style"), "CardSub.TLabel",
                         "做完后与其它灰色小字同款")
        style = A.ttk.Style()
        self.assertEqual(style.lookup("CardAlert.TLabel", "foreground"),
                         A.DANGER)
        self.assertIn("11", str(style.lookup("CardAlert.TLabel", "font")))
        for unfinished in (0, 1, 2):
            self.app.today_tasks[uid] = unfinished
            self.app._render_cards(force=True)
            self.assertEqual(self.app._card_slots[0][2][4].cget("style"),
                             "CardAlert.TLabel")

    def test_unchanged_gains_do_not_redraw(self):
        uid = self.app.identities[0]["uid"]
        self.app.today_points[uid] = 500
        self.app.yesterday_points[uid] = 300
        self.app._render_cards(force=True)
        with mock.patch.object(self._labels()[1], "config") as cfg:
            self.app._render_cards()
            cfg.assert_not_called()
        self.app.yesterday_points[uid] = 400
        self.app._render_cards()
        self.assertEqual(self._labels()[1].cget("text"), "昨日获得 400")

    def test_refresh_from_db_updates_both_gains(self):
        now = _utc_now()
        ended = (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
        y, m, d = (int(v) for v in storage.game_date_of(now.isoformat()).split("-"))
        yesterday = (date(y, m, d) - timedelta(days=1)).isoformat() + "T12:00:00Z"
        uid = self.app.identities[0]["uid"]
        storage.upsert_matches(self.app.db_path, uid, [
            {"endedAt": ended, "battlePoints": 1450, "durationSec": 600, "win": True},
            {"endedAt": yesterday, "battlePoints": 900, "durationSec": 600, "win": True}])
        self.app._refresh_from_db(force=True)
        self.assertEqual(self.app.today_points[uid], 1450)
        self.assertEqual(self.app.yesterday_points[uid], 900)
        self.assertEqual(self.app.today_tasks[uid], 0)
        self.assertEqual(self.app.yesterday_tasks[uid], 0)
        self.assertEqual(self._labels()[0].cget("text"), "今日获得 1,450")
        self.assertEqual(self._labels()[1].cget("text"), "昨日获得 900")


class TestStartupBackfillForOtherUsers(unittest.TestCase):
    """其他人更新新版后：启动即把旧库里所有对局（含其他成员）回填 task_bonus_log。"""

    def test_app_startup_backfills_legacy_matches_without_log(self):
        tmp = tempfile.mkdtemp(prefix="dota-legacy-backfill-")
        root = A.tk.Tk()
        root.withdraw()
        try:
            db = os.path.join(tmp, "ui.db")
            storage.init_db(db)
            match = {
                "endedAt": self._today_utc(), "battlePoints": 160,
                "durationSec": 600, "win": True, "kills": 100, "deaths": 0,
                "assists": 0, "heroDamage": 0, "damageTaken": 0, "healing": 0,
                "towerKills": 0, "stuns": 0, "difficulty": 8,
            }
            # 模拟升级前的旧库：matches 里已有其他人的历史对局，但新表为空
            with storage.connect(db) as conn:
                conn.execute(
                    "INSERT INTO matches(user_id, ended_at, game_date, game_month, "
                    "duration_sec, battle_points, win, raw_json) VALUES (?,?,?,?,?,?,?,?)",
                    ("other-uid", match["endedAt"],
                     storage.game_date_of(match["endedAt"]), 
                     storage.game_date_of(match["endedAt"])[:7],
                     600, 160, 1, __import__("json").dumps(match)),
                )
            cfg = dict(CFG, dbPath=db)
            with mock.patch.object(A, "load_json", side_effect=lambda n: dict(cfg)
                                   if n == "config.json" else {"nevermore": "影魔"}):
                app = A.App(root)
            try:
                today = storage.game_date_of(_utc_now().isoformat())
                self.assertEqual(storage.today_tasks(db, "other-uid", today), 1)
                with storage.connect(db) as conn:
                    row = conn.execute(
                        "SELECT task_bonus FROM task_bonus_log WHERE user_id='other-uid'"
                    ).fetchone()
                self.assertIsNotNone(row, "新版启动时必须为旧库所有玩家回填任务分表")
                self.assertEqual(int(row[0]), 100)
            finally:
                app._on_close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def _today_utc():
        return _utc_now().isoformat().replace("+00:00", "Z")


if __name__ == "__main__":
    unittest.main()
