"""概览卡「今日获得 xx」：按游戏日汇总今日勇士积分，界面只读库、未变不重绘。"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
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

    def _label(self):
        return self.app._card_slots[0][2][3]

    def test_card_shows_today_gain_beside_level(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22})
        uid = self.app.identities[0]["uid"]
        self.app.today_points[uid] = 2633
        self.app._render_cards(force=True)
        self.assertEqual(self._label().cget("text"), "今日获得 2,633")
        self.assertEqual(self._label().cget("style"), "CardSub.TLabel")
        self.assertIn("(自己)", self.app._card_slots[0][2][0].cget("text"))

    def test_unchanged_today_gain_does_not_redraw(self):
        uid = self.app.identities[0]["uid"]
        self.app.today_points[uid] = 500
        self.app._render_cards(force=True)
        with mock.patch.object(self._label(), "config") as cfg:
            self.app._render_cards()
            cfg.assert_not_called()
        self.app.today_points[uid] = 800
        self.app._render_cards()
        self.assertEqual(self._label().cget("text"), "今日获得 800")

    def test_refresh_from_db_updates_today_gain(self):
        now = _utc_now()
        ended = (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
        uid = self.app.identities[0]["uid"]
        storage.upsert_matches(self.app.db_path, uid, [
            {"endedAt": ended, "battlePoints": 1450, "durationSec": 600, "win": True}])
        self.app._refresh_from_db(force=True)
        self.assertEqual(self.app.today_points[uid], 1450)
        self.assertEqual(self._label().cget("text"), "今日获得 1,450")


if __name__ == "__main__":
    unittest.main()
