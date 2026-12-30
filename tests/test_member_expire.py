"""会员到期日：从 info.member.expireDateString 入库快照、读库展示、变更才重绘。

口径：到期日字段进 profile.memberExpire；概览矩阵会员等级格「N 级」主行右侧
同行显示三态（有效期至 YYYY-MM-DD / 会员未开通 / 占位空格）。界面只读本地库
快照，快照未变不重建卡片（R060 单一数据源 + R010 无感知刷新）。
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
    def test_expire_text_truncates_date_string(self):
        self.assertEqual(
            domain.member_expire_text({"member": {"expireDateString": "2027-01-18"}}),
            "2027-01-18")
        self.assertEqual(
            domain.member_expire_text({"member": {"expireDateString": "2028-06-02T00:00:00Z"}}),
            "2028-06-02", "带时间后缀也只取日期部分")

    def test_expire_text_three_states(self):
        self.assertEqual(domain.member_expire_text({"member": {"enable": False,
                                                              "expireDateString": "2027-01-18"}}),
                         "", "未开通返回空串（界面显示「会员未开通」）")
        self.assertIsNone(domain.member_expire_text({}), "缺 member 字段视为未知")
        self.assertIsNone(domain.member_expire_text(None))
        self.assertEqual(domain.member_expire_text({"member": {"expireDateString": "2027-01-18"}}),
                         "2027-01-18", "enable 缺省视为已启用")

    def test_info_fields_extract_expire(self):
        app = A.App.__new__(A.App)
        fields = UIFetchMixin._info_fields(app, {
            "seasonLevel": 78, "memberLevel": 22,
            "member": {"enable": True, "expireDateString": "2027-01-18"}})
        self.assertEqual(fields["memberExpire"], "2027-01-18")

    def test_info_fields_keep_expire_from_aggregated_profile(self):
        app = A.App.__new__(A.App)
        fields = UIFetchMixin._info_fields(app, {
            "seasonLevel": 78, "memberLevel": 22, "memberExpire": "2027-03-26"})
        self.assertEqual(fields["memberExpire"], "2027-03-26", "聚合 profile 兜底沿用旧值")


class TestExpireCardRows(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-expire-ui-")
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

    def _expire_label(self):
        return self.app._card_slots[0][3][3]

    def test_card_shows_expire_date(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "member": {"enable": True,
                                           "expireDateString": "2027-01-18"}})
        self.assertEqual(self._expire_label().cget("text"), "有效期至 2027-01-18")
        self.assertIn(self._expire_label().cget("style"), ("CardSub.TLabel", "CardSubSelf.TLabel"))

    def test_card_shows_disabled_member(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "member": {"enable": False,
                                           "expireDateString": "2027-01-18"}})
        self.assertEqual(self._expire_label().cget("text"), "会员未开通")

    def test_card_blank_placeholder_when_missing(self):
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22})
        self.assertEqual(self._expire_label().cget("text"), " ",
                         "缺字段用占位空格保持行高，不显示 0")

    def test_db_snapshot_is_source_and_only_changed_redraws(self):
        """首次信息只写库不改界面；从库读快照渲染后，快照内容未变不重绘，
        到期日变化才重绘（R060 / R010）。"""
        payload = {"seasonLevel": 78, "memberLevel": 22, "matchCount": 10,
                   "winCount": 5, "member": {"enable": True,
                                             "expireDateString": "2027-01-18"}}
        written = storage.save_snapshot(
            self.app.db_path, self.app.uid, "info",
            json.dumps(payload, ensure_ascii=False))
        self.assertTrue(written)
        self.assertFalse(storage.save_snapshot(
            self.app.db_path, self.app.uid, "info",
            json.dumps(payload, ensure_ascii=False)), "同内容重复写库应幂等")
        self.app._on_data_info({"__db_written__": True, "changed": True})
        self.assertEqual(self._expire_label().cget("text"), "有效期至 2027-01-18")
        # 重渲染前打桩：changed=False 时直接返回，不读库不重绘
        with mock.patch.object(self.app, "_render_cards") as rc:
            self.app._on_data_info({"__db_written__": True, "changed": False})
            rc.assert_not_called()
        # 到期日变了：写库 changed=True 后卡片更新
        payload2 = dict(payload, member={"enable": True,
                                         "expireDateString": "2027-03-26"})
        self.assertTrue(storage.save_snapshot(
            self.app.db_path, self.app.uid, "info",
            json.dumps(payload2, ensure_ascii=False)))
        self.app._on_data_info({"__db_written__": True, "changed": True})
        self.assertEqual(self._expire_label().cget("text"), "有效期至 2027-03-26")


if __name__ == "__main__":
    unittest.main()
