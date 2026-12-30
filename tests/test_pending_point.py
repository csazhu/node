"""未加点提示：概览卡成员格主行右侧黄字「（N 点还没加）」。

口径：info.useableLevel ≥ 1 时显示，文案由 domain.pending_point_text 生成；
0 / 缺失 / 非法不显示（占位空格保行高），随 info 快照只读库渲染。
"""
import json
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
import storage  # noqa: E402
from dota_stats import domain  # noqa: E402
from dota_stats.ui_fetch import UIFetchMixin  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


class TestPureRules(unittest.TestCase):
    def test_pending_point_text_formats(self):
        self.assertEqual(domain.pending_point_text(1), "（1 点还没加）")
        self.assertEqual(domain.pending_point_text(12), "（12 点还没加）")
        self.assertIsNone(domain.pending_point_text(0), "0 点不显示")
        self.assertIsNone(domain.pending_point_text(None), "缺字段不显示")
        self.assertIsNone(domain.pending_point_text("abc"), "非法值不显示")

    def test_info_fields_extract_pending(self):
        app = A.App.__new__(A.App)
        fields = UIFetchMixin._info_fields(app, {
            "seasonLevel": 91, "memberLevel": 23, "useableLevel": 1})
        self.assertEqual(fields["pendingPoint"], "（1 点还没加）")

    def test_info_fields_keep_pending_from_aggregated_profile(self):
        app = A.App.__new__(A.App)
        fields = UIFetchMixin._info_fields(app, {
            "seasonLevel": 91, "memberLevel": 23, "pendingPoint": "（2 点还没加）"})
        self.assertEqual(fields["pendingPoint"], "（2 点还没加）", "聚合 profile 兜底沿用旧值")


class TestPendingCardRows(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-pending-ui-")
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

    def _pending_label(self):
        return self.app._card_slots[0][0][2]

    def test_card_shows_pending_points_in_yellow(self):
        self.app._on_data_info({"seasonLevel": 91, "memberLevel": 23,
                                "useableLevel": 1})
        lbl = self._pending_label()
        self.assertEqual(lbl.cget("text"), "（1 点还没加）")
        self.assertIn(lbl.cget("style"), ("CardWarn.TLabel", "CardWarnSelf.TLabel"),
                      "黄色强调小字")

    def test_card_blank_when_no_pending(self):
        self.app._on_data_info({"seasonLevel": 91, "memberLevel": 23,
                                "useableLevel": 0})
        self.assertEqual(self._pending_label().cget("text"), " ",
                         "没有未加点用占位空格保持行高")
        self.assertEqual(self.app._card_slots[0][0][1].cget("text"), "等级 114")

    def test_pending_from_db_snapshot(self):
        payload = {"seasonLevel": 91, "memberLevel": 23, "useableLevel": 3,
                   "matchCount": 10, "winCount": 5}
        storage.save_snapshot(self.app.db_path, self.app.uid, "info",
                              json.dumps(payload, ensure_ascii=False))
        self.app._on_data_info({"__db_written__": True, "changed": True})
        self.assertEqual(self._pending_label().cget("text"), "（3 点还没加）")


if __name__ == "__main__":
    unittest.main()
