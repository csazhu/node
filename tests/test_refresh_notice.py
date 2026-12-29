"""刷新按钮下方结果小字：刷新中… → 刷新完成 HH:MM / 刷新失败，3 秒后自动清空。

自动轮保持无感知：不改小字、不碰状态栏（R010/R034）。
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
from dota_stats.config import FETCH_NOTICE_MS  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


class TestRefreshNotice(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-refresh-notice-")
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

    def _text(self):
        return self.app.lbl_refresh_state.cget("text")

    def test_label_present_and_empty_by_default(self):
        self.assertTrue(self.app.lbl_refresh_state.winfo_exists())
        self.assertEqual(self._text().strip(), "", "默认占位空格，不显示文字")
        self.assertEqual(int(self.app.lbl_refresh_state.cget("width")), 18,
                         "固定宽度，文字长短变化不撑动顶栏")

    def test_manual_refresh_shows_running_notice(self):
        self.app.refresh()
        self.assertEqual(self._text(), "刷新中…")
        self.assertEqual(self.app.lbl_refresh_state.cget("style"), "Muted.TLabel")

    def test_success_notice_after_round_finishes(self):
        self.app.refresh()
        with mock.patch.object(self.app, "_set_refresh_notice") as notice:
            self.app._finish_round()
        text, style, keep = notice.call_args[0]
        self.assertTrue(text.startswith("刷新完成 "))
        self.assertEqual(style, "Success.TLabel")
        self.assertEqual(keep, FETCH_NOTICE_MS, "成功后自动清空")

    def test_failure_notice_when_any_interface_failed(self):
        self.app.refresh()
        self.app._round["failed"].add("排行榜")
        self.app._finish_round()
        self.assertEqual(self._text(), "刷新失败")
        self.assertEqual(self.app.lbl_refresh_state.cget("style"), "Error.TLabel")

    def test_notice_persists_then_clears(self):
        """「刷新完成」停留一段时间后自动清空为占位空格（不是销毁控件）。"""
        self.app._set_refresh_notice("刷新完成 12:00", keep_ms=FETCH_NOTICE_MS)
        self.assertEqual(self._text(), "刷新完成 12:00")
        self.assertIsNotNone(self.app._notice_timer)
        self.app._clear_refresh_notice()
        self.assertEqual(self._text().strip(), "")
        self.assertIsNone(self.app._notice_timer)

    def test_new_notice_cancels_previous_timer(self):
        self.app._set_refresh_notice("刷新完成 12:00", keep_ms=FETCH_NOTICE_MS)
        first = self.app._notice_timer
        self.app._set_refresh_notice("刷新中…")
        self.assertNotEqual(self.app._notice_timer, first, "换新文字应撤旧定时器")
        self.assertIsNone(self.app._notice_timer, "刷新中不设自动清空")

    def test_auto_round_does_not_touch_notice(self):
        """自动轮无感知：不改小字、不亮结果，收尾也不留「刷新完成」。"""
        self.app._begin_fetch(manual=False)
        self.assertEqual(self._text().strip(), "")
        self.app._finish_round()
        self.assertEqual(self._text().strip(), "")


if __name__ == "__main__":
    unittest.main()
