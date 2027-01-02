"""多人身份导入、合并排重与三人界面回归（离线）。"""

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
from dota_stats import identity, properties, windows  # noqa: E402

CFG = {"userId": "111", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


def raw(ended, hero="nevermore"):
    return {"endedAt": ended, "durationSec": 1200, "battlePoints": 100,
            "heroName": "npc_dota_hero_" + hero, "win": True, "difficulty": 8}


def make_files(tmp, uid, matches):
    cfg_file = os.path.join(tmp, "config.json")
    db_file = os.path.join(tmp, "other.db")
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump({"userId": uid, "refreshToken": "OTHER_RT"}, f)
    storage.init_db(db_file)
    storage.upsert_matches(db_file, uid, matches)
    return cfg_file, db_file


class TestIdentityLogic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-people-")
        self.db = os.path.join(self.tmp, "main.db")
        storage.init_db(self.db)
        self.cfg_file, self.db_file = make_files(self.tmp, "222", [
            raw("2026-11-01T12:00:00.000Z"), raw("2026-11-02T12:00:00.000Z")])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_import_twice_dedupes_and_persists(self):
        people = identity.load(CFG, self.tmp)
        self.assertEqual(len(people), 1)
        _, msg = identity.import_person(people, self.tmp, self.db,
                                        8, 8, "Sniper", self.cfg_file, self.db_file)
        self.assertIn("新增 2 场", msg)
        _, msg = identity.import_person(people, self.tmp, self.db,
                                        8, 8, "Sniper", self.cfg_file, self.db_file)
        self.assertIn("新增 0 场", msg)
        back = identity.load(CFG, self.tmp)
        self.assertEqual(len(back), 2)
        self.assertEqual(back[1]["refresh_token"], "OTHER_RT")
        self.assertEqual(storage.count_matches(self.db, "222"), 2)

    def test_self_config_renames_self_without_extra_slot(self):
        folder = os.path.join(self.tmp, "self")
        os.makedirs(folder, exist_ok=True)
        cfg_file, db_file = make_files(folder, "111", [])
        people = identity.load(CFG, self.tmp)
        identity.import_person(people, self.tmp, self.db, 8, 8,
                               "猪猪", cfg_file, db_file)
        back = identity.load(CFG, self.tmp)
        self.assertEqual(len(back), 1)
        self.assertEqual(back[0]["name"], "猪猪")

    def test_import_multi_uid_db_keeps_each_owner(self):
        """源库含多人对局时按原始 uid 各归各，不能全算到本次 config 名下。"""
        folder = os.path.join(self.tmp, "mixed")
        os.makedirs(folder, exist_ok=True)
        cfg_file = os.path.join(folder, "config.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"userId": "111", "refreshToken": "RT"}, f)
        # 模拟猪猪库：111 是猪猪自己，222 是猪猪导入的归海
        mixed = os.path.join(folder, "mixed.db")
        storage.init_db(mixed)
        storage.upsert_matches(mixed, "111", [
            raw("2026-11-01T12:00:00.000Z"), raw("2026-11-02T12:00:00.000Z")])
        storage.upsert_matches(mixed, "222", [raw("2026-11-03T12:00:00.000Z")])
        people = identity.load(CFG, self.tmp)
        _, msg = identity.import_person(people, self.tmp, self.db,
                                        8, 8, "猪猪", cfg_file, mixed)
        # 归海那场必须仍归 222，绝不能变成猪猪的
        self.assertEqual(storage.count_matches(self.db, "111"), 2)
        self.assertEqual(storage.count_matches(self.db, "222"), 1)

    def test_import_repairs_wrongly_keyed_rows_from_previous_bug(self):
        """历史被错误重键到 111 名下的归海对局，重新导入应被纠正回 222。"""
        folder = os.path.join(self.tmp, "repair")
        os.makedirs(folder, exist_ok=True)
        cfg_file = os.path.join(folder, "config.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"userId": "111", "refreshToken": "RT"}, f)
        # 源库：猪猪 1 场、归海 1 场
        mixed = os.path.join(folder, "mixed.db")
        storage.init_db(mixed)
        storage.upsert_matches(mixed, "111", [raw("2026-11-01T12:00:00.000Z")])
        storage.upsert_matches(mixed, "222", [raw("2026-11-03T12:00:00.000Z")])
        # 目标库现状（旧 bug 产物）：归海那场被错写成 111
        storage.upsert_matches(self.db, "111", [
            raw("2026-11-01T12:00:00.000Z"), raw("2026-11-03T12:00:00.000Z")])
        people = identity.load(CFG, self.tmp)
        identity.import_person(people, self.tmp, self.db,
                               8, 8, "猪猪", cfg_file, mixed)
        self.assertEqual(storage.count_matches(self.db, "111"), 1)
        self.assertEqual(storage.count_matches(self.db, "222"), 1)

    def test_invalid_files_are_rejected(self):
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("{}")
        with self.assertRaises(ValueError):
            identity.read_config(bad)
        with self.assertRaises(ValueError):
            identity.read_db_count(bad)

    def test_properties_from_info_snapshot(self):
        info = {"properties": [
            {"name": "property_cooldown_percentage", "level": 8},
            {"name": "property_flying", "level": 8}]}
        levels = properties.level_map(info)
        self.assertEqual(levels["property_cooldown_percentage"], 8)
        self.assertEqual(properties.display_level(
            "property_flying", 8, True), "已激活")
        self.assertEqual(len(properties.PROPERTY_ROWS), 26)


class TestPeopleGui(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-people-ui-")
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

    def test_sync_window_has_three_named_entries_and_self(self):
        self.app._show_sync_window()
        win = self.app._sync_window
        self.assertIn("无需同步", str(win.lbl_self.cget("text")))
        self.assertEqual(set(win.person_buttons), set(identity.KNOWN_NAMES))
        self.assertTrue(all(b is not None for b in win.person_buttons.values()))

    def test_import_requires_both_files(self):
        ok, msg = self.app.import_person("Sniper", "", "")
        self.assertFalse(ok)
        self.assertIn("两份文件", msg)

    def test_import_merges_rows_and_updates_filters(self):
        cfg_file, db_file = make_files(self.tmp, "222", [
            raw("2026-11-01T12:00:00.000Z"),
            raw("2026-11-02T12:00:00.000Z", "invoker")])
        self.app.rows = []
        with mock.patch.object(self.app, "_begin_fetch"), \
                mock.patch.object(self.app, "_load_from_db"):
            ok, msg = self.app.import_person("Sniper", cfg_file, db_file)
        self.assertTrue(ok, msg)
        self.assertEqual(len(self.app.identities), 2)
        self.assertEqual(set(self._who_values()),
                         {"自己", "Sniper", identity.ALL_PEOPLE})
        self.assertEqual(len(self.app._card_slots), 2)
        self.assertEqual(storage.count_matches(self.app.db_path, "222"), 2)

    def _who_values(self):
        return list(self.app._who_combos["recent"]["values"])

    def test_right_click_filters_hero_and_reset_clears(self):
        self.app.rows = [self._row("影魔"), self._row("火枪")]
        self.app.heroes_list = ["影魔", "火枪"]
        self.app._filter_hero_from_menu("recent", "影魔")
        self.assertEqual(self.app.hero_selected["recent"], "影魔")
        self.assertEqual(len(self.app.tree.get_children()), 1)
        self.app.who_selected["recent"] = "Sniper"
        self.app._day_filter = "2026-11"
        self.app._reset_query()
        self.assertEqual(self.app.hero_selected["recent"], "全部英雄")
        self.assertEqual(self.app.who_selected["recent"], "自己")
        self.assertEqual(self.app._day_filter, identity.ALL_DATES)

    @staticmethod
    def _row(hero):
        return {"time": "2026-11-01 20:00:00", "difficulty": "N8", "hero": hero,
                "awaken": False, "disconnected": False, "win": True,
                "durationText": "20:00", "durationSec": 1200, "battlePoints": 100,
                "kills": 1, "deaths": 2, "assists": 3, "who": "自己"}

    def test_property_window_lays_out_all_properties_in_one_table(self):
        """属性窗口按原表结构平铺：26 行一张表，深色配色，末尾带合计行。"""
        self.app._show_property_window()
        win = self.app._property_window
        self.assertEqual(len(win.property_rows), len(properties.PROPERTY_ROWS))
        self.assertEqual(sum(r["band"] == "yellow" for r in win.property_rows), 10)
        self.assertEqual(sum(r["band"] == "pink" for r in win.property_rows), 15)
        self.assertEqual(sum(r["band"] == "orange" for r in win.property_rows), 1)
        texts = []
        for child in win.content.winfo_children():
            for sub in child.winfo_children():
                if isinstance(sub, A.tk.Label):
                    texts.append(sub.cget("text"))
                else:
                    for lbl in sub.winfo_children():
                        if isinstance(lbl, A.tk.Label):
                            texts.append(lbl.cget("text"))
        self.assertIn("自己（自己）", texts)
        self.assertIn("属性名称", texts)
        self.assertIn("合计：", texts)

    def test_property_window_columns_align_across_rows(self):
        """表头/数据/合计行共用同一栅格：同一列在所有行上 x 坐标必须一致。

        回归：曾把每行做成独立 Frame 各自 columnconfigure，表头「猪猪（自己）」
        比数据列的「8」宽，把表头那列撑大，整张表逐列错位（R071）。
        """
        self.app._show_property_window()
        win = self.app._property_window
        win.update_idletasks()
        rows = [win.property_rows[0]["values"][0].master.master,
                win.property_rows[-1]["values"][0].master.master,
                win.total_cells[0].master.master]
        # 所有单元格 Frame 都是 content 的直接子控件 ⇒ 同一个栅格里的不同 row
        for parent in rows:
            self.assertIs(parent, win.content,
                          "每行不应再套独立 Frame，否则列宽各自计算会错位")
        # 成员列进同一个 uniform 组且等宽
        for c in range(1, 1 + len(self.app.identities)):
            info = win.content.columnconfigure(c)
            self.assertEqual(info.get("uniform"), "person", f"第 {c} 列应在 uniform 组内")

    def test_property_window_width_covers_longest_name(self):
        """窗口宽度按内容真实需求校正：最右列（含「Sniper」等长名）不能被切掉。"""
        self.app._show_property_window()
        win = self.app._property_window
        win.update_idletasks()
        self.assertGreaterEqual(win.content.winfo_width(),
                               win.content.winfo_reqwidth(),
                               "内容宽度不足以容纳全部列，最右列会被截断")

    def test_property_window_uses_sheet_palette(self):
        """深色属性表：墨蓝底 + 黄/粉分带 + 满级深绿底，数字用亮色主色且无白底。"""
        from dota_stats import theme
        self.app._show_property_window()
        win = self.app._property_window
        first = win.property_rows[0]
        # 名称格底色落在黄带上（单元格 Frame 是格子，外层才是网格线）
        self.assertEqual(first["band"], "yellow")
        self.assertEqual(first["values"][0].master.cget("bg"), theme.SHEET_GRID)
        # 普通/未加点格用深墨蓝底（不能是白底），满级用深绿底
        self.assertEqual(win.property_rows[0]["values"][0].cget("bg"), theme.SHEET_CELL)
        self.assertEqual(win.cget("bg"), theme.BG)
        def lum(color):
            color = str(color).lstrip("#")
            r, g, b = (int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        self.assertLess(lum(theme.SHEET_CELL), 0.2, "属性格不能再用白底")
        self.assertLess(lum(theme.SHEET_BG), 0.2, "窗口底不能再用灰白底")
        # 所有普通单元格都不应是近白色
        for row in win.property_rows:
            for cell in row["values"]:
                if cell.cget("bg") == theme.SHEET_CELL:
                    self.assertLess(lum(cell.cget("bg")), 0.2)
        uid = self.app.identities[0]["uid"]
        storage.save_snapshot(self.app.db_path, uid, "info", json.dumps(
            {"properties": [{"name": "property_lifesteal", "level": 8}]}))
        win._reload()
        cell = [r["values"][0] for r in win.property_rows
                if r["key"] == "property_lifesteal"][0]
        self.assertEqual(cell.cget("bg"), theme.SHEET_FULL_BG)
        self.assertEqual(cell.cget("fg"), theme.PERSON_COLORS[0])

    def test_property_window_total_row_sums_levels(self):
        """合计行 = 各成员已加点数之和，按列着色。"""
        uid = self.app.identities[0]["uid"]
        storage.save_snapshot(self.app.db_path, uid, "info", json.dumps(
            {"properties": [{"name": "property_lifesteal", "level": 8},
                            {"name": "property_evasion_constant", "level": 3}]}))
        self.app._show_property_window()
        win = self.app._property_window
        self.assertEqual(win.total_cells[0].cget("text"), "11")

    def test_property_window_mousewheel_scrolls_own_canvas(self):
        self.app._show_property_window()
        win = self.app._property_window
        # 必须绑在 Toplevel 层：子部件上的滚轮事件由 bindtags 传到 Toplevel，
        # 只绑 Canvas 时鼠标停在属性 Label 上会被主窗口的 bind_all 吞掉。
        self.assertTrue(win.bind("<MouseWheel>"))
        with mock.patch.object(win.canvas, "yview_scroll") as scroll:
            event = type("Wheel", (), {"delta": -120})()
            self.assertEqual(win._on_mousewheel(event), "break")
            scroll.assert_called_once_with(3, "units")

    def test_property_window_centered_and_master_height(self):
        """加点窗口与主窗口等高、水平居中。"""
        root = self.root
        win = windows.PropertyWindow(root, self.app)
        try:
            with mock.patch.object(root, "winfo_width", return_value=1000), \
                    mock.patch.object(root, "winfo_height", return_value=700), \
                    mock.patch.object(root, "winfo_rootx", return_value=80), \
                    mock.patch.object(root, "winfo_rooty", return_value=50), \
                    mock.patch.object(win, "geometry") as set_geometry:
                win._place_on_master(384)
                # 形如 384x700+388+50：高度等于主窗口 700，y 与主窗口顶部一致
                set_geometry.assert_called_once_with("384x700+388+50")
        finally:
            win.destroy()

    def test_property_window_full_level_uses_unified_highlight(self):
        """满级 8 统一用深绿底（SHEET_FULL_BG），非满级不套用。"""
        from dota_stats import theme
        uid = self.app.identities[0]["uid"]
        full = "property_cooldown_percentage"
        storage.save_snapshot(self.app.db_path, uid, "info", json.dumps(
            {"properties": [{"name": full, "level": 8}]}))
        self.app._show_property_window()
        win = self.app._property_window
        full_cells = [r["values"][0] for r in win.property_rows if r["key"] == full]
        for cell in full_cells:
            self.assertEqual(cell.cget("text"), "8")
            self.assertEqual(cell.cget("bg"), theme.SHEET_FULL_BG)
            self.assertEqual(cell.cget("fg"), theme.PERSON_COLORS[0])
        low = [r["values"][0] for r in win.property_rows
               if r["key"] == "property_movespeed_bonus_constant"][0]
        self.assertNotEqual(low.cget("bg"), theme.SHEET_FULL_BG)


if __name__ == "__main__":
    unittest.main()
