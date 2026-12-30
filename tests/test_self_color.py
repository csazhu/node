"""自己的账号所在整行用低饱和暖墨底区分，字体颜色保持不变（R077）。

覆盖三处：概览矩阵、每日/每月统计、近期/最佳战绩 Treeview（共用 _fill_tree）。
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
from dota_stats import theme  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


class TestSelfRowBackground(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-selfrow-")
        cfg = dict(CFG, dbPath=os.path.join(self.tmp, "ui.db"))
        with mock.patch.object(A, "load_json", side_effect=lambda n: dict(cfg)
                               if n == "config.json" else {"nevermore": "影魔"}):
            self.app = A.App(self.root)
        self.app.identities = [
            {"uid": "129175832", "name": "猪猪", "is_self": True},
            {"uid": "u2", "name": "归海碧空", "is_self": False},
        ]
        self.app.uid = "129175832"
        self.app.self_name = "猪猪"
        self.app.profiles = {p["uid"]: dict(self.app.profile) for p in self.app.identities}
        self.app.today_points = {"129175832": 0, "u2": 0}
        self.app._build_overview_rows()

    def tearDown(self):
        self.app._on_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_overview_self_row_uses_tinted_background_and_same_font_color(self):
        self.app._render_cards(force=True)
        style = A.ttk.Style(self.root)
        own = self.app._card_slots[0][0][0]
        other = self.app._card_slots[1][0][0]
        self.assertEqual(str(own.master.master.cget("bg")), theme.SELF_ROW_BG)
        self.assertEqual(str(other.master.master.cget("bg")), theme.PANEL)
        self.assertEqual(own.cget("style"), "SoftResultSelf.TLabel")
        self.assertEqual(other.cget("style"), "SoftResult.TLabel")
        self.assertEqual(str(style.lookup("SoftResultSelf.TLabel", "foreground")), theme.TEXT)
        self.assertEqual(str(style.lookup("SoftResult.TLabel", "foreground")), theme.TEXT)
        self.assertEqual(str(style.lookup("SoftResultSelf.TLabel", "background")), theme.SELF_ROW_BG)
        self.assertTrue(own.cget("text").startswith("猪猪"))
        self.assertEqual(other.cget("text"), "归海碧空")

    def test_stats_self_row_background_colors_whole_row_only(self):
        frame = A.tk.Frame(self.root)
        frame.pack()
        canvas = A.tk.Canvas(self.root, height=300)
        canvas.pack()
        rows = [
            {"date": "2026-12-30", "who": "猪猪", "count": 1, "points": 100,
             "time": "1时", "eff": 100.0, "sec": 3600},
            {"date": "2026-12-30", "who": "归海碧空", "count": 2, "points": 200,
             "time": "2时", "eff": 100.0, "sec": 7200},
            {"date": "2026-12-30", "who": "猪猪", "count": 3, "points": 300,
             "time": "3时", "eff": 100.0, "sec": 10800},
        ]
        self.app._render_stats_rows(frame, self.app.day_cols_def, rows, canvas)
        row_frames = [w for w in frame.winfo_children()
                      if isinstance(w, A.tk.Frame) and len(w.winfo_children()) >= 3]
        self.assertEqual(len(row_frames), 3)
        self.assertEqual(str(row_frames[0].cget("bg")), theme.SELF_ROW_BG)
        self.assertEqual(str(row_frames[1].cget("bg")), theme.PANEL_SOFT)
        self.assertEqual(str(row_frames[2].cget("bg")), theme.SELF_ROW_BG)
        labels = {}
        for row in row_frames:
            for lbl in row.winfo_children():
                if isinstance(lbl, A.tk.Label):
                    labels[str(lbl.cget("text"))] = lbl
                    self.assertEqual(str(lbl.cget("bg")), str(row.cget("bg")))
        self.assertEqual(str(labels["猪猪"].cget("fg")), theme.TEXT)
        self.assertEqual(str(labels["归海碧空"].cget("fg")), theme.TEXT)

    def test_tree_self_rows_get_tinted_tag_other_rows_keep_zebra(self):
        rows = []
        for i, (who, uid) in enumerate((("猪猪", "129175832"), ("归海碧空", "u2"), ("猪猪", "129175832"))):
            rows.append({
                "time": "2026-12-30 10:0%d" % i, "who": who, "uid": uid,
                "difficulty": "N8", "party": 0, "hero": "影魔", "awaken": False,
                "disconnected": False, "durationSec": 1000 + i, "durationText": "16分",
                "battlePoints": 200, "kills": 5, "deaths": 2, "assists": 3,
                "eff": 100.0, "taskBonus": 0,
            })
        self.app._fill_tree(self.app.tree, rows, None, 0)
        tree = self.app.tree
        tags = [tree.item(iid, "tags")[0] for iid in tree.get_children()]
        self.assertEqual(tags, ["self_odd", "even", "self_odd"])
        self.assertEqual(str(tree.tag_configure("self_odd", "background")), theme.SELF_ROW_BG)
        self.assertEqual(str(tree.tag_configure("self_even", "background")), theme.SELF_ROW_BG_ALT)
        self.assertEqual(str(tree.tag_configure("self_odd", "foreground")), theme.TEXT)
        self.assertEqual(str(tree.tag_configure("odd", "background")), theme.PANEL)


if __name__ == "__main__":
    unittest.main()