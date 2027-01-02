"""概览矩阵共享列宽：某人有「（N 点还没加）」时不能把该行列撑宽导致错位。

旧实现每人一个独立 tk.Frame，各自 minsize=130；成员格多出未加点黄字后
请求宽度 185 > 130，只有那一行列 0 被撑到 205，与表头及其它行错开。
表头若也套一层独立 head Frame，则按 minsize 分列，和数据行仍整体偏移。
现表头 Label 与所有数据格直接挂在 cards_frame 的同一个 grid 上（R065）。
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

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


class TestCardAlignment(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-align-")
        cfg = dict(CFG, dbPath=os.path.join(self.tmp, "ui.db"))
        with mock.patch.object(A, "load_json", side_effect=lambda n: dict(cfg)
                               if n == "config.json" else {"nevermore": "影魔"}):
            self.app = A.App(self.root)
        self.app.identities = [
            {"uid": "u1", "name": "猪猪", "is_self": True},
            {"uid": "u2", "name": "归海碧空", "is_self": False},
            {"uid": "u3", "name": "Sniper", "is_self": False},
        ]
        self.app.profiles = {p["uid"]: dict(self.app.profile) for p in self.app.identities}
        self.app.today_points = {"u1": 1661, "u2": 0, "u3": 2027}
        self.app._build_overview_rows()

    def tearDown(self):
        self.app._on_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _col_starts(self, row):
        """该行各列文字的真实屏幕起点（表头用 Label 内边距，数据格用 grid 外边距）。"""
        cf = self.app.cards_frame
        slaves = cf.grid_slaves(row=row)
        return [w.winfo_rootx() + int(str(w.cget("padx") or 0))
                for w in sorted(slaves, key=lambda w: w.grid_info()["column"])]

    def test_pending_point_keeps_all_rows_aligned_with_header(self):
        self.root.deiconify()
        self.app.profiles["u1"].update(
            {"seasonLevel": 80, "memberLevel": 22, "totalLevel": 102,
             "pendingPoint": "（1 点还没加）"})
        for uid in ("u2", "u3"):
            self.app.profiles[uid].update({"seasonLevel": 65, "memberLevel": 58})
        self.app._render_cards(force=True)
        self.root.update_idletasks()
        head = self._col_starts(0)
        for r in range(len(self.app.identities)):
            self.assertEqual(self._col_starts(r * 2 + 1), head,
                             f"第 {r} 行列边界应与表头一致")
        self.assertEqual(self.app._card_slots[0][0][2].cget("text"), "（1 点还没加）")

    def test_overview_cells_have_no_top_short_line(self):
        """概览卡每格顶部不再画灰白短线装饰（用户反馈猪猪上方有灰白横线）。"""
        cf = self.app.cards_frame
        for row in range(1, len(self.app.identities) * 2 + 1, 2):
            for cell in cf.grid_slaves(row=row):
                for child in cell.winfo_children():
                    if isinstance(child, A.tk.Frame):
                        self.assertFalse(
                            str(child.cget("height")) == "2" and
                            str(child.cget("bg")) == A.LINE,
                            "单元格内不应再有 LINE 色 2px 装饰短线")

    def test_rebuild_rows_leaves_no_stale_widgets(self):
        self.root.deiconify()
        self.app._build_overview_rows()
        self.root.update_idletasks()
        # ncols 个表头 Label + 每人 ncols 个格 + 每人 1 条分隔线，重建不得残留旧行
        ncols = len(self.app.cards_headers)
        expected = ncols + len(self.app.identities) * (ncols + 1)
        self.assertEqual(len(self.app.cards_frame.grid_slaves()), expected)


if __name__ == "__main__":
    unittest.main()
