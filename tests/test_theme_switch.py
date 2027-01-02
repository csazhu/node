"""主题切换：黑灰 / 白板即时换肤、SQLite 持久化与已开窗口迁移回归（离线）。"""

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
from dota_stats import theme  # noqa: E402
from dota_stats.config import PREF_THEME  # noqa: E402
from dota_stats.windows import PropertyWindow, TaskWindow  # noqa: E402

CFG = {"userId": "111", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}


class TestThemeSwitch(unittest.TestCase):
    def setUp(self):
        theme.set_theme("dark")
        self.tmp = tempfile.mkdtemp(prefix="dota-theme-")
        self.db = os.path.join(self.tmp, "ui.db")
        self.cfg = dict(CFG, dbPath=self.db)
        self.roots = []
        self.apps = []

    def tearDown(self):
        for app in self.apps:
            try:
                if not app._closed:
                    app._on_close()
            except Exception:
                pass
        for root in self.roots:
            try:
                root.destroy()
            except Exception:
                pass
        theme.set_theme("dark")
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_app(self):
        root = A.tk.Tk()
        root.withdraw()
        self.roots.append(root)
        with mock.patch.object(A, "load_json", side_effect=lambda n: dict(self.cfg)
                               if n == "config.json" else {}):
            app = A.App(root)
        self.apps.append(app)
        return root, app

    def test_light_palette_is_a_real_light_theme(self):
        dark, light = theme.DARK_THEME, theme.LIGHT_THEME

        def lum(hex_color):
            h = hex_color.lstrip("#")
            r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
            r, g, b = (x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
                       for x in (r, g, b))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        def contrast(a, b):
            la, lb = lum(a), lum(b)
            hi, lo = max(la, lb), min(la, lb)
            return (hi + 0.05) / (lo + 0.05)

        self.assertLess(lum(dark["BG"]), 0.2)
        self.assertGreater(lum(light["BG"]), 0.8)
        self.assertLess(lum(light["TEXT"]), 0.25)
        self.assertNotEqual(dark["ACCENT"], light["ACCENT"])
        # 保留原黑灰主题 token 不变
        self.assertEqual(dark["BG"], "#16161e")
        self.assertEqual(dark["PANEL"], "#1a1b26")
        self.assertEqual(dark["ACCENT"], "#e0af68")
        # 白板主题：正文/次要/三级文字在各级浅色表面上都要满足 WCAG AA
        for surface in ("BG", "PANEL", "PANEL_SOFT", "SELF_ROW_BG"):
            self.assertGreaterEqual(contrast(light["TEXT"], light[surface]), 4.5, surface)
        for fg in ("MUTED", "FAINT"):
            for surface in ("BG", "PANEL", "PANEL_SOFT"):
                self.assertGreaterEqual(contrast(light[fg], light[surface]), 4.5,
                                        f"{fg} on {surface}")
        for fg in ("ACCENT", "SUCCESS", "FULL", "DANGER", "WARN"):
            self.assertGreaterEqual(contrast(light[fg], light["PANEL"]), 4.5, fg)
        # 未签到等待办提醒在白板里用琥珀警告色，不能跟着主按钮变蓝
        self.assertNotEqual(light["WARN"], light["ACCENT"])
        self.assertEqual(dark["WARN"], dark["ACCENT"])
        # 四大区域外框必须比内部 1px 细线更深更明显，且两套主题各自独立
        self.assertNotEqual(dark["BORDER_STRONG"], dark["LINE"])
        self.assertNotEqual(light["BORDER_STRONG"], light["LINE"])
        self.assertNotEqual(light["BORDER_STRONG"], light["BG"])
        self.assertNotEqual(light["BORDER_STRONG"], light["PANEL"])

    def test_toggle_recolors_widgets_windows_and_persists(self):
        root, app = self._make_app()
        self.assertEqual(app._theme_name, "dark")
        self.assertEqual(str(root.cget("bg")), theme.DARK_THEME["BG"])
        self.assertEqual(app.btn_theme.cget("text"), "主题：黑灰")

        # 打开任务窗口和属性窗口，切换后必须一起换肤
        task_win = TaskWindow(root, app, app.uid, auto_load=False, today="2027-01-02")
        task_win.withdraw()
        prop = PropertyWindow(root, app)
        prop.withdraw()
        app._property_window = prop
        self.assertEqual(str(task_win.cget("bg")), theme.DARK_THEME["BG"])
        self.assertEqual(str(prop.cget("bg")), theme.DARK_THEME["BG"])

        app._toggle_theme()
        light = theme.LIGHT_THEME
        style = A.ttk.Style()
        self.assertEqual(app._theme_name, "light")
        self.assertEqual(storage.get_meta(app.db_path, PREF_THEME), "light")
        self.assertEqual(str(root.cget("bg")), light["BG"])
        self.assertEqual(str(app.cards_frame.cget("bg")), light["PANEL"])
        # 四个大区外框：顶栏/概览/左列/右列全部切到白板强边框色，粗细为 2px
        self.assertEqual(app.cards_frame.cget("highlightthickness"), 2)
        self.assertEqual(str(app.cards_frame.cget("highlightbackground")),
                         light["BORDER_STRONG"])
        for frame in (app.top_outer, app.left_border, app.right_border):
            self.assertEqual(str(frame.cget("bg")), light["BORDER_STRONG"])
        self.assertEqual(app.btn_theme.cget("text"), "主题：白板")
        self.assertEqual(str(style.lookup("SoftResult.TLabel", "background")), light["PANEL"])
        self.assertEqual(str(style.lookup("SoftResult.TLabel", "foreground")), light["TEXT"])
        self.assertEqual(str(style.lookup("CardWarn.TLabel", "foreground")), light["WARN"])
        self.assertEqual(str(style.lookup("Treeview", "background")), light["PANEL"])
        self.assertEqual(str(app.tree.tag_configure("odd", "background")), light["PANEL"])
        self.assertEqual(str(app.tree.tag_configure("self_odd", "background")),
                         light["SELF_ROW_BG"])
        self.assertEqual(str(task_win.cget("bg")), light["BG"])
        self.assertEqual(str(prop.cget("bg")), light["BG"])
        self.assertEqual(str(prop.property_rows[0]["values"][0].cget("bg")), light["SHEET_CELL"])

        # 模拟重启：同一数据库再开 App，自动沿用白板主题
        app._on_close()
        root2, app2 = self._make_app()
        self.assertEqual(app2._theme_name, "light")
        self.assertEqual(str(root2.cget("bg")), light["BG"])
        self.assertEqual(app2.btn_theme.cget("text"), "主题：白板")

        # 再切回黑灰并确认落盘
        app2._toggle_theme()
        self.assertEqual(app2._theme_name, "dark")
        self.assertEqual(storage.get_meta(app2.db_path, PREF_THEME), "dark")
        self.assertEqual(str(root2.cget("bg")), theme.DARK_THEME["BG"])
        self.assertEqual(app2.btn_theme.cget("text"), "主题：黑灰")

    def test_default_theme_is_dark_without_saved_pref(self):
        root, app = self._make_app()
        self.assertEqual(app._theme_name, "dark")
        self.assertFalse(storage.get_meta(app.db_path, PREF_THEME))


if __name__ == "__main__":
    unittest.main()
