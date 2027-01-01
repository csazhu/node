"""近期战绩三态排序 + 无感知自动刷新的 GUI 行为测试（隐藏窗口，离线）。"""

import inspect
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
from dota_stats import identity  # noqa: E402

CFG = {
    "userId": "129175832",
    "refreshToken": "RT",
    "tzOffset": 8,
    "gameDayStartHour": 8,
    "taskPoints": 300,
    "autoRefreshIntervalMs": 30,
}
HEROES = {"nevermore": "影魔"}


def _luminance(color):
    """相对亮度：用来验证「深色底 + 浅色字」，不写死具体色值。"""
    color = str(color).lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))

    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


PROFILE = {
    "rank": 12,
    "seasonLevel": 71,
    "seasonNeed": 7100,
    "memberLevel": 20,
    "memberNeed": 1950,
    "matchCount": 100,
    "winCount": 55,
    "memberPointTotal": 28100,
    "memberCurrPoint": 550,
    "memberNextPoint": 2500,
    "seasonPointTotal": 251711,
    "seasonCurrPoint": 3211,
    "seasonNextPoint": 10311,
}


def make_row(hero="甲", bp=100, level=50, gold=1000, sec=1200, difficulty="N3",
             kills=1, deaths=2, assists=3):
    return {
        "time": "2026-11-11 10:00:00",
        "difficulty": difficulty,
        "hero": hero,
        "awaken": False,
        "disconnected": False,
        "win": True,
        "durationText": A.fmt_duration(sec),
        "durationSec": sec,
        "battlePoints": bp,
        "level": level,
        "kills": kills,
        "deaths": deaths,
        "assists": assists,
        "lastHits": 10,
        "gold": gold,
        "heroDamage": 500,
        "damageTaken": 300,
        "towerKills": 1,
    }


def make_data(rows, warnings=None):
    return {
        "profile": dict(PROFILE),
        "days": [],
        "rows": rows,
        "avgDurationSec": 1500,
        "warnings": list(warnings or []),
        "updatedAt": "2026-11-11 11:00:00",
    }


class TestGuiBehaviour(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmpdir = tempfile.mkdtemp(prefix="dota-ui-test-")
        cfg = dict(CFG, dbPath=os.path.join(self.tmpdir, "ui.db"))
        with mock.patch.object(
            A, "load_json", side_effect=lambda name: dict(cfg) if name == "config.json" else HEROES
        ):
            self.app = A.App(self.root)
        # 每个接口独立线程取数：mock 掉三个 fetch 方法，避免测试里真联网
        self.app.fetcher.fetch_ranking = lambda: {"rank": 12}
        self.app.fetcher.fetch_info = lambda: dict(PROFILE)
        self.app.fetcher.fetch_recent = lambda: {"matches": []}
        self.app.fetcher.collect = lambda: make_data([])  # 兼容直接调用 collect 的测试

    def tearDown(self):
        self.app._on_close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def col_values(self, name, tree=None):
        """按列名取整列显示值：列顺序变动（如新增排名列）不用改测试。"""
        tree = tree if tree is not None else self.app.tree
        idx = list(tree["columns"]).index(name)
        return [tree.item(i, "values")[idx] for i in tree.get_children()]

    def bp_values(self):
        return self.col_values("bp")

    def kda_values(self):
        return self.col_values("kda")

    def stats_row_values(self, frame):
        """读取统计表（每日/每月）渲染出的每行各列显示文字，按列号排序。"""
        rows = []
        for w in frame.winfo_children():
            if not (isinstance(w, A.tk.Frame)
                    and any(isinstance(c, A.tk.Label) for c in w.winfo_children())):
                continue
            labels = sorted(
                [c for c in w.winfo_children() if isinstance(c, A.tk.Label)],
                key=lambda c: c.grid_info().get("column", 0),
            )
            rows.append([lbl.cget("text") for lbl in labels])
        return rows

    # ---------- 深色主题悬停对比度 ----------
    def test_clam_button_states_are_dark_bg_light_fg(self):
        style = A.ttk.Style()
        for name in ("TButton", "Update.TButton"):
            mapping = style.map(name)
            bg = dict(mapping.get("background", []))
            fg = dict(mapping.get("foreground", []))
            for state in ("active", "pressed"):
                self.assertIn(state, bg, f"{name} 缺 {state} 背景映射，会用 clam 近白底")
                self.assertIn(state, fg, f"{name} 缺 {state} 前景映射，会白底白字")
                self.assertLess(_luminance(bg[state]), 0.2, f"{name} {state} 底必须是深色")
                self.assertGreater(_luminance(fg[state]), 0.5, f"{name} {state} 字必须是浅色")
        self.assertNotEqual(
            dict(style.map("TButton").get("background", [])).get("active"), "#eeebe7",
            "回归：clam 默认 active 背景 #eeebe7 就是近白色",
        )

    def test_ttk_borders_do_not_inherit_clam_light_colors(self):
        """clam 默认浅色边框（白线）在 normal/active/disabled/readonly 下都不能漏出来。"""
        style = A.ttk.Style()
        light = {"#eeebe7", "#cfcdc8", "#dcdad5", "#9e9a91", "#bab5ab"}
        styles = (
            "TNotebook", "TNotebook.Tab", "TCombobox", "TEntry",
            "Dark.Vertical.TScrollbar", "Dark.Horizontal.TScrollbar",
            "Treeview", "Treeview.Heading", "BigTreeview", "BigTreeview.Heading",
        )
        states = ((), ("active",), ("disabled",), ("pressed",), ("focus",), ("readonly",), ("selected",))
        border_opts = ("bordercolor", "lightcolor", "darkcolor")
        for name in styles:
            for state in states:
                opts = border_opts + (("background", "troughcolor") if "Scrollbar" in name else ())
                for opt in opts:
                    value = str(style.lookup(name, opt, state)).lower()
                    if not value:
                        continue
                    self.assertNotIn(value, light, f"{name} {opt} {state} 仍继承 clam 浅色 {value}")
                    if value == A.ACCENT.lower() and state == ("focus",):
                        continue  # 聚焦时的琥珀强调描边是设计内的唯一高亮色
                    if value.startswith("#") and len(value) == 7:
                        self.assertLess(_luminance(value), 0.35,
                                        f"{name} {opt} {state} 边框应为深色，实际 {value}")

    def test_tree_heading_and_selection_keep_contrast(self):
        style = A.ttk.Style()
        head = style.map("Treeview.Heading")
        self.assertIn("active", dict(head.get("foreground", [])), "表头悬停也要指定前景")
        self.assertLess(_luminance(dict(head["background"])["active"]), 0.2)
        self.assertGreater(_luminance(dict(head["foreground"])["active"]), 0.3)
        sel = dict(style.map("Treeview").get("foreground", []))
        self.assertEqual(str(sel.get("selected")), A.BG,
                         "蓝底选中行配深色字，不用 clam 默认白字")

    # ---------- 标题提示与三态排序 ----------
    def test_recent_section_hint_is_click_to_sort(self):
        self.assertEqual(str(self.app.lbl_sort_hint.cget("text")), "点击可排序")
        self.assertNotIn("最近", str(self.app.lbl_sort_hint.cget("text")))
        self.app.render(make_data([make_row("甲"), make_row("乙")]))
        self.assertEqual(str(self.app.lbl_sort_hint.cget("text")), "点击可排序",
                         "提示固定，不再随战绩行数变成 (最近 N 场)")

    def test_tri_state_asc_desc_restore(self):
        self.app.rows = [make_row("甲", 300), make_row("乙", 100), make_row("丙", 200)]
        self.app.apply_filter()
        self.assertEqual(self.bp_values(), ["+300", "+100", "+200"], "初始为接口原始顺序")

        self.app._on_sort("bp")
        self.assertEqual(self.bp_values(), ["+100", "+200", "+300"])
        self.assertIn("▲", self.app.tree.heading("bp", "text"))

        self.app._on_sort("bp")
        self.assertEqual(self.bp_values(), ["+300", "+200", "+100"])
        self.assertIn("▼", self.app.tree.heading("bp", "text"))

        self.app._on_sort("bp")
        self.assertEqual(self.bp_values(), ["+300", "+100", "+200"], "第三次点击恢复原始顺序")
        self.assertEqual(self.app.tree.heading("bp", "text"), "勇士积分")
        self.assertIsNone(self.app.sort_col)
        self.assertEqual(self.app.sort_state, 0)

        self.app._on_sort("bp")
        self.assertEqual(self.app.sort_state, 1, "恢复后再点重新从升序开始")

    def test_switch_column_restarts_ascending(self):
        self.app.rows = [make_row(sec=900), make_row(sec=2000), make_row(sec=10000)]
        self.app._on_sort("bp")
        self.app._on_sort("bp")
        self.assertEqual(self.app.sort_state, 2)
        self.app._on_sort("duration")
        self.assertEqual(self.app.sort_col, "duration")
        self.assertEqual(self.app.sort_state, 1)
        self.assertEqual(self.app.tree.heading("bp", "text"), "勇士积分")
        self.assertIn("▲", self.app.tree.heading("duration", "text"))

    def test_numeric_sort_not_display_string(self):
        """金币列已移除，改用时长的原始秒数排序，不按展示串字典序。"""
        self.app.rows = [make_row(sec=900), make_row(sec=10000), make_row(sec=2000)]
        self.app._on_sort("duration")
        values = self.col_values("duration")
        self.assertEqual(values, [A.fmt_duration(900), A.fmt_duration(2000), A.fmt_duration(10000)])

    def test_duration_and_difficulty_keys(self):
        self.assertEqual(A.SORT_KEYS["duration"](make_row(sec=90)), 90)
        self.assertEqual(A.SORT_KEYS["difficulty"]({"difficulty": "N3"}), (0, 3))
        self.assertEqual(A.SORT_KEYS["difficulty"]({"difficulty": "自定义"}), (1, 0))
        self.assertGreater(
            A.SORT_KEYS["kda"]({"kills": 10, "deaths": 1, "assists": 0}),
            A.SORT_KEYS["kda"]({"kills": 2, "deaths": 5, "assists": 1}),
        )

    def test_sort_combined_with_search(self):
        self.app.rows = [make_row("影魔", 300), make_row("影魔", 100), make_row("其他", 200)]
        self.app.hero_filter_var.set("影魔")
        self.app._on_recent_hero_selected()
        self.app._on_sort("bp")
        self.assertEqual(self.bp_values(), ["+100", "+300"])

    def test_sort_survives_auto_refresh(self):
        rows = [make_row("甲", 300), make_row("乙", 100), make_row("丙", 200)]
        self.app.render(make_data(rows))
        self.app._on_sort("bp")
        self.assertEqual(self.bp_values(), ["+100", "+200", "+300"])
        ids_before = list(self.app.tree.get_children())

        self.app.render(make_data(rows))  # 模拟 5 秒后的自动刷新，数据未变
        self.assertEqual(self.bp_values(), ["+100", "+200", "+300"])
        self.assertEqual(list(self.app.tree.get_children()), ids_before, "数据未变不应重建表格行")

    # ---------- 无感知刷新 ----------
    def test_no_wait_cursor_anywhere(self):
        src = (
            inspect.getsource(A.App._begin_fetch)
            + inspect.getsource(A.App._finish)
            + inspect.getsource(A.App.render)
        )
        self.assertNotIn('cursor="watch"', src, "自动刷新不得把鼠标改成等待形状")
        self.assertNotIn("cursor=", src)

        cursor_before = self.root.cget("cursor")
        self.app._finish(make_data([]), None)  # 首轮
        self.app.lbl_status.config(text="用户提示保留")
        self.app._begin_fetch()
        self.assertEqual(self.root.cget("cursor"), cursor_before)
        self.assertEqual(self.app.lbl_status.cget("text"), "用户提示保留",
                         "自动刷新不应显示加载文字或清掉用户提示")

    # ---------- 变更比对：一致则不写入 ----------
    def test_render_skipped_when_data_unchanged(self):
        d = make_data([])
        self.app._finish(d, None)  # 首轮：写入并建立基线
        with mock.patch.object(self.app, "render") as render:
            self.app._finish(d, None)  # 相同数据：应跳过重绘（不写入界面）
            render.assert_not_called()

    def test_render_runs_when_data_changed(self):
        self.app._finish(make_data([]), None)
        with mock.patch.object(self.app, "render") as render:
            self.app._finish(make_data([make_row(bp=999)]), None)  # 战绩变了
            render.assert_called_once()

    def _days_payload(self, count):
        d = make_data([])
        d["days"] = [{"date": "11-12", "count": count, "points": 300,
                      "time": "1:00:00", "eff": 5.0}]
        return d

    def test_daily_stats_not_rebuilt_when_unchanged(self):
        d = self._days_payload(3)
        self.app.render(d)  # 首次：_days_rendered=False -> 必须重建建基线
        with mock.patch.object(self.app, "_render_days") as rd:
            self.app.render(d)  # 每日统计聚合结果没变 -> 跳过重绘
            rd.assert_not_called()

    def test_daily_stats_rebuilt_when_changed(self):
        self.app.render(self._days_payload(3))
        with mock.patch.object(self.app, "_render_days") as rd:
            self.app.render(self._days_payload(4))  # 聚合结果变了 -> 必须重绘
            rd.assert_called_once()

    def test_daily_stats_renders_all_columns_per_row(self):
        """回归：每行必须生成全部 5 列标签，不能因缩进错误只生成效率单列。"""
        data = make_data([])
        data["days"] = [
            {"date": "11-12", "count": 3, "points": 900, "time": "2时3分", "eff": 480.23},
            {"date": "11-11", "count": 2, "points": 600, "time": "1时30分", "eff": 411.21},
        ]
        self.app.render(data)
        rows = [w for w in self.app.day_rows_frame.winfo_children()
                if isinstance(w, A.tk.Frame)
                and any(isinstance(c, A.tk.Label) for c in w.winfo_children())]
        self.assertEqual(len(rows), 2, "应有 2 行每日统计")
        for row in rows:
            labels = [w for w in row.winfo_children() if isinstance(w, A.tk.Label)]
            self.assertEqual(
                len(labels), len(self.app.day_cols_def),
                f"每行应生成 {len(self.app.day_cols_def)} 个单元格，实际 {len(labels)}",
            )
            # 首列（日期）与末列（效率）都应有实际文字，不能空白
            self.assertTrue(labels[0].cget("text"), "日期列不应空白")
            self.assertTrue(labels[-1].cget("text"), "效率列不应空白")

    def test_stats_scrollregion_covers_visible_height_when_content_short(self):
        """回归：每月统计只有 2 行时，向上拉滚动条不能滚出大片空白（R058）。"""
        canvas = self.app.month_canvas
        visible = int(float(canvas.cget("height")))
        self.app.months = [
            {"date": "2026-11", "count": 100, "points": 14982, "time": "23时34分", "eff": 482.92},
            {"date": "2026-10", "count": 130, "points": 18610, "time": "33时45分", "eff": 435.86},
        ]
        self.app._render_months()
        bbox = canvas.bbox("all")
        self.assertLess(bbox[3] - bbox[1], visible, "用例数据本身不足一屏")
        sr = [float(v) for v in str(canvas.cget("scrollregion")).split()]
        self.assertGreaterEqual(sr[3] - sr[1], visible,
                                "scrollregion 必须撑满可视高度，否则可滚出空白")
        canvas.yview_moveto(0.0)
        self.assertAlmostEqual(canvas.yview()[0], 0.0, msg="不足一屏时复位到顶部")

    def test_stats_scrollregion_still_scrolls_when_content_tall(self):
        """内容超过一屏时仍按内容高度保留正常滚动，不打断用户阅读位置。"""
        canvas = self.app.day_canvas
        visible = int(float(canvas.cget("height")))
        self.app.days = [
            {"date": f"11-{i:02d}", "count": 3, "points": 900,
             "time": "2时3分", "eff": 480.23}
            for i in range(1, 26)
        ]
        self.app._render_days()
        sr = [float(v) for v in str(canvas.cget("scrollregion")).split()]
        self.assertGreater(sr[3] - sr[1], visible, "超过一屏时按内容高度保持可滚动")
        canvas.yview_moveto(1.0)
        self.assertGreater(canvas.yview()[0], 0.0)

    def test_daily_stats_filter_by_month_prefix(self):
        """每日统计表头筛选：按年月前缀过滤行，候选为去重后的年月。"""
        self.app.days = [
            {"date": "2026-11-04", "count": 3, "points": 900, "time": "2时3分", "eff": 480.23},
            {"date": "2026-10-20", "count": 2, "points": 600, "time": "1时30分", "eff": 411.21},
            {"date": "2026-11-09", "count": 1, "points": 300, "time": "1时0分", "eff": 200.0},
        ]
        self.app._day_filter = "2026-11"
        self.app._render_days()
        rows = [w for w in self.app.day_rows_frame.winfo_children()
                if isinstance(w, A.tk.Frame)
                and any(isinstance(c, A.tk.Label) for c in w.winfo_children())]
        self.assertEqual(len(rows), 2, "只显示 2026-11 的两个游戏日")
        self.assertIn("2026-11", list(self.app.day_filter_combo["values"]))
        self.assertIn("2026-10", list(self.app.day_filter_combo["values"]))

    def test_daily_stats_filter_all_shows_everything(self):
        """筛选回到「全部」时展示全部历史行。"""
        self.app.days = [
            {"date": "2026-11-04", "count": 3, "points": 900, "time": "2时3分", "eff": 480.23},
            {"date": "2026-10-20", "count": 2, "points": 600, "time": "1时30分", "eff": 411.21},
        ]
        self.app._day_filter = "2026-10"
        self.app._render_days()
        rows = [w for w in self.app.day_rows_frame.winfo_children()
                if isinstance(w, A.tk.Frame)
                and any(isinstance(c, A.tk.Label) for c in w.winfo_children())]
        self.assertEqual(len(rows), 1, "仅 2026-10 一行")
        self.app._day_filter = "全部"
        self.app._render_days()
        row_frames = [w for w in self.app.day_rows_frame.winfo_children()
                      if isinstance(w, A.tk.Frame)
                      and any(isinstance(c, A.tk.Label) for c in w.winfo_children())]
        self.assertEqual(len(row_frames), 2, "回到全部应恢复两行")

    def test_daily_stats_header_sort_three_state(self):
        """每日统计表头点击三态循环：第一下从大到小（降序）→ 从小到大（升序）→ 恢复原始（DESC 日期）顺序。"""
        self.app.days = [
            {"date": "2026-11-04", "count": 3, "points": 900, "time": "2时3分", "eff": 480.23, "sec": 7380},
            {"date": "2026-10-20", "count": 1, "points": 300, "time": "1时0分", "eff": 200.0, "sec": 3600},
            {"date": "2026-11-09", "count": 2, "points": 600, "time": "1时30分", "eff": 411.21, "sec": 5400},
        ]
        self.app._render_days()
        self.assertEqual([r[2] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["3", "1", "2"], "初始为 DESC 日期原始顺序")

        self.app._on_stats_sort("day", "场次")  # 第一下从大到小（降序）
        self.assertEqual([r[2] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["3", "2", "1"], "降序：场次 3,2,1")
        self.assertEqual(str(self.app.day_head_labels["场次"].cget("text")), "场次 ▼", "降序列头带 ▼")
        self.assertEqual(str(self.app.day_sort_hint.cget("text")), "排序：场次 ▼", "提示条高亮当前排序")

        self.app._on_stats_sort("day", "场次")  # 再点：从小到大（升序）
        self.assertEqual([r[2] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["1", "2", "3"], "升序：场次 1,2,3")
        self.assertEqual(str(self.app.day_head_labels["场次"].cget("text")), "场次 ▲", "升序列头带 ▲")

        self.app._on_stats_sort("day", "场次")  # 恢复原始
        self.assertIsNone(self.app.day_sort_col)
        self.assertEqual(self.app.day_sort_state, 0)
        self.assertEqual([r[2] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["3", "1", "2"], "恢复原始 DESC 日期顺序")
        self.assertEqual(str(self.app.day_sort_hint.cget("text")), "点击可排序", "提示条复原")

    def test_daily_stats_sort_by_duration_uses_numeric_seconds(self):
        """总耗时按数值秒排序，不按 '2时3分' 这类展示串的字典序；第一下从大到小。"""
        self.app.days = [
            {"date": "2026-11-04", "count": 3, "points": 900, "time": "2时3分", "eff": 480.23, "sec": 7380},
            {"date": "2026-10-20", "count": 1, "points": 300, "time": "1时0分", "eff": 200.0, "sec": 3600},
            {"date": "2026-11-09", "count": 2, "points": 600, "time": "1时30分", "eff": 411.21, "sec": 5400},
        ]
        self.app._on_stats_sort("day", "总耗时")  # 第一下从大到小：7380>5400>3600
        self.assertEqual([r[4] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["2时3分", "1时30分", "1时0分"], "降序按秒数：2时3分>1时30分>1时0分")
        self.app._on_stats_sort("day", "总耗时")  # 再点：从小到大
        self.assertEqual([r[4] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["1时0分", "1时30分", "2时3分"], "升序")

    def test_monthly_stats_header_sort_by_points(self):
        """每月统计按积分排序，且第一下/换列从大到小（降序）开始。"""
        self.app.months = [
            {"date": "2026-11", "count": 100, "points": 14982, "time": "23时34分", "eff": 482.92, "sec": 84600},
            {"date": "2026-09", "count": 130, "points": 18610, "time": "33时45分", "eff": 435.86, "sec": 121500},
            {"date": "2026-10", "count": 80, "points": 9000, "time": "15时0分", "eff": 400.0, "sec": 54000},
        ]
        self.app._on_stats_sort("month", "积分")  # 第一下从大到小：18610>14982>9000
        self.assertEqual([r[3] for r in self.stats_row_values(self.app.month_rows_frame)],
                         ["18,610", "14,982", "9,000"], "降序：积分 18610>14982>9000")
        self.app._on_stats_sort("month", "场次")  # 换列同样从大到小：130>100>80
        self.assertEqual([r[2] for r in self.stats_row_values(self.app.month_rows_frame)],
                         ["130", "100", "80"], "换列默认降序")
        self.assertEqual(str(self.app.month_head_labels["场次"].cget("text")), "场次 ▼")
        self.assertEqual(str(self.app.month_head_labels["积分"].cget("text")), "积分", "旧排序列箭头清除")

    def test_daily_stats_sort_persists_across_filter_change(self):
        """排序状态与表头筛选协同：过滤后仍在已排序结果上生效（第一下从大到小）。"""
        self.app.days = [
            {"date": "2026-11-04", "count": 3, "points": 900, "time": "2时3分", "eff": 480.23, "sec": 7380},
            {"date": "2026-10-20", "count": 1, "points": 300, "time": "1时0分", "eff": 200.0, "sec": 3600},
            {"date": "2026-11-09", "count": 2, "points": 600, "time": "1时30分", "eff": 411.21, "sec": 5400},
        ]
        self.app._on_stats_sort("day", "场次")  # 第一下从大到小: 3(11-04),2(11-09),1(10-20)
        self.app._day_filter = "2026-11"
        self.app._render_days()  # 模拟筛选变化触发的重渲染
        rows = self.stats_row_values(self.app.day_rows_frame)
        self.assertEqual([r[0] for r in rows], ["2026-11-04", "2026-11-09"], "11月内按场次降序")
        self.assertEqual([r[2] for r in rows], ["3", "2"], "协同：筛选+排序")

    def test_stats_sort_first_click_is_descending(self):
        """每日/每月统计点第一下表头 → 从大到小（降序 ▼），与近期/最佳战绩相反。"""
        self.app.days = [
            {"date": "2026-11-04", "count": 3, "points": 900, "time": "2时3分", "eff": 480.23, "sec": 7380},
            {"date": "2026-10-20", "count": 1, "points": 300, "time": "1时0分", "eff": 200.0, "sec": 3600},
            {"date": "2026-11-09", "count": 2, "points": 600, "time": "1时30分", "eff": 411.21, "sec": 5400},
        ]
        self.app._on_stats_sort("day", "积分")  # 第一下从大到小：900>600>300
        self.assertEqual([r[3] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["900", "600", "300"], "降序：900>600>300")
        self.assertEqual(str(self.app.day_head_labels["积分"].cget("text")), "积分 ▼")
        self.app._on_stats_sort("day", "积分")  # 再点：从小到大
        self.assertEqual([r[3] for r in self.stats_row_values(self.app.day_rows_frame)],
                         ["300", "600", "900"], "升序：300<600<900")

    def test_version_badge_not_rewritten_when_unchanged(self):
        info = {"version": A.APP_VERSION, "downloadUrl": "u", "releasePage": "p"}
        self.app._on_update_version(info, None)  # 首次写入
        with mock.patch.object(self.app, "_set_version_badge") as setter:
            self.app._on_update_version(info, None)  # 相同结果且非检查中
            setter.assert_not_called()

    def test_version_badge_rewritten_on_change(self):
        self.app._on_update_version({"version": A.APP_VERSION}, None)  # 已是最新
        with mock.patch.object(self.app, "_set_version_badge") as setter:
            self.app._on_update_version({"version": "9.9.9"}, None)  # 出现新版本
            setter.assert_called_once()

    def test_first_load_shows_and_clears_loading_feedback(self):
        # 刷新按钮已移除：仅首轮加载显示「正在加载数据...」，渲染完成后清空；
        # 之后自动刷新无感知、不再显示加载文字（详见 R010 / R039）。
        self.app._begin_fetch()
        self.assertEqual(self.app.lbl_status.cget("text"), "正在加载数据...")
        self.app._finish(make_data([]), None)
        self.assertEqual(self.app.lbl_status.cget("text"), "")

    def test_interface_failure_not_shown_in_status(self):
        # 接口失败保持静默（R034）：状态栏不出现「部分接口失败」等失败提示
        self.app._finish(make_data([], warnings=["/stats/recent 请求失败（TimeoutError）"]), None)
        self.assertNotIn("部分接口失败", self.app.lbl_status.cget("text"))
        self.assertNotIn("失败", self.app.lbl_status.cget("text"))
        # 成功刷新后状态栏仍为空，不残留失败提示
        self.app._finish(make_data([]), None)
        self.assertEqual(self.app.lbl_status.cget("text"), "")

    def test_sort_hint_highlights_active_sort(self):
        # 排序中：提示条切换为强调色并标明当前排序列与方向（醒目、随点击变化）
        self.app.rows = [make_row("甲", 300), make_row("乙", 100)]
        self.app._on_sort("bp")
        self.assertIn("排序：", str(self.app.lbl_sort_hint.cget("text")))
        self.assertIn("▲", str(self.app.lbl_sort_hint.cget("text")))
        self.assertEqual(str(self.app.lbl_sort_hint.cget("style")), "SortActive.TLabel")
        # 恢复原始顺序后回到中性「点击可排序」提示
        self.app._on_sort("bp")
        self.app._on_sort("bp")
        self.assertEqual(str(self.app.lbl_sort_hint.cget("text")), "点击可排序")
        self.assertEqual(str(self.app.lbl_sort_hint.cget("style")), "Chip.TLabel")

    def test_recent_sort_first_click_is_ascending(self):
        """近期战绩点第一下表头 → 从小到大（升序 ▲）。"""
        self.app.rows = [make_row("甲", bp=300), make_row("乙", bp=100)]
        self.app._on_sort("bp")
        bps = self.col_values("bp")
        self.assertEqual(bps, ["+100", "+300"], "第一下升序：100 在前、300 在后")
        self.assertEqual(str(self.app.lbl_sort_hint.cget("text")), "排序：勇士积分 ▲")

    def test_short_columns_are_equal_and_not_stretched(self):
        """排名 / 玩家 / 难度三列等宽且不随窗口拉伸：内容都短，宽度留给长列。"""
        from dota_stats.ui_build import SHORT_COL_WIDTH, SHORT_COLS
        for tree in (self.app.tree, self.app.best_tree):
            widths = {col: tree.column(col, "width") for col in SHORT_COLS}
            self.assertEqual(set(widths.values()), {SHORT_COL_WIDTH},
                             f"三列宽度应完全一致：{widths}")
            for col in SHORT_COLS:
                self.assertEqual(tree.column(col, "stretch"), 0,
                                 f"{col} 必须关掉 stretch，否则会被 Treeview 撑宽")
            # 长内容列照常拉伸，把省下来的宽度吃满
            for col in ("time", "hero", "bp", "kda"):
                self.assertEqual(tree.column(col, "stretch"), 1, col)

    def test_recent_difficulty_filter(self):
        """近期战绩新增难度筛选：默认全部，选中某难度只显示该难度。"""
        from dota_stats.ui_build import RECENT_ALL_DIFF
        self.app.rows = [make_row("影魔", bp=100, difficulty="N8"),
                         make_row("幻刺", bp=200, difficulty="N7"),
                         make_row("火枪", bp=300, difficulty="N8")]
        self.app.rec_diff_var.set(RECENT_ALL_DIFF)
        self.app.apply_filter()
        self.assertEqual(len(self.app.tree.get_children()), 3, "默认全部难度")
        self.app.rec_diff_var.set("N8")
        self.app.apply_filter()
        self.assertEqual(self.col_values("difficulty"), ["N8", "N8"])
        self.app.rec_diff_var.set("N7")
        self.app.apply_filter()
        self.assertEqual(self.col_values("hero"), ["幻刺"])
        # 排名随筛选结果重新从 1 编号
        self.assertEqual(self.col_values("rank"), ["1"])

    def test_difficulty_filter_reset_by_reset_query(self):
        """「重置查询」把近期难度复位到全部，不影响最佳战绩自己的 N8 默认。"""
        from dota_stats.ui_build import RECENT_ALL_DIFF
        self.app.rec_diff_var.set("N6")
        self.app._reset_query()
        self.assertEqual(self.app.rec_diff_var.get(), RECENT_ALL_DIFF)
        self.assertEqual(self.app.best_diff_var.get(), "N8", "最佳战绩默认难度不被重置")

    def test_filter_bars_have_no_text_labels(self):
        """筛选条不再带「英雄」「难度」文字标签，下拉选项本身自解释。"""
        for bar in (self.app.hero_filter.master, self.app.best_diff.master):
            texts = [w.cget("text") for w in bar.winfo_children()
                     if isinstance(w, A.tk.Label)]
            self.assertNotIn("英雄", texts)
            self.assertNotIn("难度", texts)

    def test_both_tabs_share_same_filter_widgets(self):
        """两个页签的筛选控件完全统一：玩家、难度、英雄下拉各一，选项与宽度一致。"""
        from dota_stats.ui_build import ALL_DIFF, DIFF_CHOICES
        pairs = (
            (("recent", "best"), "values", self.app.rec_diff, self.app.best_diff),
        )
        for _keys, attr, rec, best in pairs:
            self.assertEqual(rec[attr], best[attr], "难度下拉选项完全一致")
            self.assertEqual(rec[attr], DIFF_CHOICES)
            self.assertEqual(rec.cget("width"), best.cget("width"), "难度下拉宽度一致")
            self.assertEqual(ALL_DIFF, rec[attr][-1], "全部难度必须是最后一项")
        self.assertEqual(self.app.hero_filter["values"], self.app.best_hero_filter["values"])
        self.assertEqual(self.app.hero_filter.cget("width"),
                         self.app.best_hero_filter.cget("width"))
        for key in ("recent", "best"):
            values = list(self.app._who_combos[key]["values"])
            self.assertIn(identity.ALL_PEOPLE, values)
            self.assertEqual(values[0], identity.ALL_PEOPLE)

    def test_filter_bar_has_exactly_one_of_each_control(self):
        """每个筛选条只有一套控件：两个页签各 1 个重置按钮 + 4 个下拉，不能重复。"""
        for bar, diff in ((self.app.hero_filter.master, self.app.rec_diff),
                          (self.app.best_hero_filter.master, self.app.best_diff)):
            children = bar.winfo_children()
            buttons = [w for w in children if isinstance(w, A.ttk.Button)]
            combos = [w for w in children if isinstance(w, A.ttk.Combobox)]
            self.assertEqual(len(buttons), 1, "只能有一个「重置查询」按钮")
            self.assertEqual(len(combos), 4, "应为玩家 / 难度 / 英雄 / 组队四个下拉，不能多也不能少")
            self.assertIn(diff, combos)

    def test_filter_bar_visual_order(self):
        """筛选条视觉顺序：重置查询在最左，组队场次是最右的下拉。

        用控件实际 x 坐标判定，不靠 pack 调用顺序猜——side="right" 下 pack 顺序
        与视觉顺序相反，写错了看不出来。未选中的 Notebook 页签子控件不会映射、
        winfo_x 恒为 0，所以每测一页都要先切过去。
        """
        def ordered(bar, diff, party):
            bar.update_idletasks()
            self.root.update()
            items = []
            for w in bar.winfo_children():
                if isinstance(w, A.ttk.Button):
                    items.append((w.winfo_x(), "reset"))
                elif isinstance(w, A.ttk.Combobox):
                    if w is diff:
                        items.append((w.winfo_x(), "diff"))
                    elif w is party:
                        items.append((w.winfo_x(), "party"))
                    elif w in (self.app.hero_filter, self.app.best_hero_filter):
                        items.append((w.winfo_x(), "hero"))
                    else:
                        items.append((w.winfo_x(), "who"))
            items.sort()
            return [name for _x, name in items]

        for index, diff, party in ((0, self.app.rec_diff, self.app.rec_party),
                                   (1, self.app.best_diff, self.app.best_party)):
            self.app.rec_nb.select(index)
            self.root.update()
            self.assertEqual(ordered(diff.master, diff, party),
                             ["reset", "hero", "who", "diff", "party"],
                             f"第 {index} 页顺序应为 重置查询|英雄|玩家|难度|组队")

    def test_party_filter_defaults_to_all(self):
        """组队筛选默认「全部场次」，两个 tab 一致，且选项含组队 / 单人。"""
        from dota_stats.ui_build import PARTY_ALL, PARTY_CHOICES
        for var, combo in ((self.app.rec_party_var, self.app.rec_party),
                           (self.app.best_party_var, self.app.best_party)):
            self.assertEqual(var.get(), PARTY_ALL)
            self.assertEqual(tuple(combo["values"]), PARTY_CHOICES)
            self.assertIn("组队", PARTY_CHOICES)
            self.assertIn("单人", PARTY_CHOICES)

    def test_party_column_and_filter_on_recent(self):
        """近期战绩：组队列在难度之后，选「组队 / 单人」只留对应场次。"""
        rows = [make_row("甲"), make_row("乙"), make_row("丙")]
        for r, party in zip(rows, (True, False, True)):
            r["party"] = party
        self.app.rows = rows
        self.app.rec_party_var.set("全部场次")
        self.app.apply_filter()
        self.assertEqual(len(self.app.tree.get_children()), 3, "默认全部场次不过滤")

        cols = list(self.app.tree["columns"])
        self.assertEqual(cols[cols.index("difficulty") + 1], "party", "组队列紧跟难度列")
        self.assertEqual(self.app.tree.heading("party", "text"), "组队")
        idx = cols.index("party")
        vals = [self.app.tree.item(i, "values")[idx] for i in self.app.tree.get_children()]
        self.assertEqual(vals, ["组队", "单人", "组队"])

        self.app.rec_party_var.set("组队")
        self.app.apply_filter()
        self.assertEqual(len(self.app.tree.get_children()), 2, "只留组队场次")
        self.app.rec_party_var.set("单人")
        self.app.apply_filter()
        self.assertEqual(len(self.app.tree.get_children()), 1, "只留单人对局")

    def test_party_filter_on_best_and_reset_query(self):
        """最佳战绩同样按组队筛选；重置查询把两个 tab 都复位到全部场次。"""
        crew = make_row("甲", sec=900, difficulty="N8")
        crew["party"] = True
        solo = make_row("甲", sec=600, difficulty="N8")
        solo["party"] = False
        self.app.rows = [crew, solo]
        self.app.best_party_var.set("组队")
        self.app._render_best()
        self.assertEqual(len(self.app.best_tree.get_children()), 1, "组队只留组队那条")

        self.app.rec_party_var.set("单人")
        self.app._reset_query()
        self.assertEqual(self.app.rec_party_var.get(), "全部场次")
        self.assertEqual(self.app.best_party_var.get(), "全部场次")
        self.assertEqual(len(self.app.best_tree.get_children()), 1,
                         "复位后该英雄仍只取用时最短的一条（单人 600s）")
        bidx = list(self.app.best_tree["columns"]).index("party")
        self.assertEqual(self.app.best_tree.item(
            self.app.best_tree.get_children()[0], "values")[bidx], "单人")

    def test_party_column_sorts_by_flag(self):
        """组队列表头可三态排序，按真实标记排序（不是字符串）。"""
        rows = [make_row("甲"), make_row("乙"), make_row("丙")]
        for r, party in zip(rows, (False, True, False)):
            r["party"] = party
        self.app.rows = rows
        self.app.rec_party_var.set("全部场次")
        self.app.apply_filter()
        self.app._on_sort("party")
        idx = list(self.app.tree["columns"]).index("party")
        vals = [self.app.tree.item(i, "values")[idx] for i in self.app.tree.get_children()]
        self.assertEqual(vals, ["单人", "单人", "组队"], "升序：单人(0) 在前")

    def test_all_people_label_is_all_players(self):
        """玩家筛选的「全部」文案是「全部玩家」，不是裸「全部」。"""
        self.assertEqual(identity.ALL_PEOPLE, "全部玩家")
        for key in ("recent", "best", "stats_day", "stats_month"):
            values = list(self.app._who_combos[key]["values"])
            self.assertNotIn("全部", values)
            self.assertIn("全部玩家", values)

    def test_recent_all_difficulty_keeps_low_difficulty_rows(self):
        """近期战绩选「全部(N6-N8)」时不能只留 N6~N8：它是流水明细，N1~N5 也得显示。"""
        from dota_stats.ui_build import ALL_DIFF
        self.app.rows = [make_row("影魔", difficulty="N8"),
                         make_row("幻刺", difficulty="N3"),
                         make_row("火枪", difficulty="自定义")]
        self.app.rec_diff_var.set(ALL_DIFF)
        self.app.apply_filter()
        self.assertEqual(len(self.app.tree.get_children()), 3,
                         "全部难度 = 真·全部，不能把低难度对局静默吃掉")

    def test_best_all_difficulty_limits_to_n6_n8(self):
        """最佳战绩选「全部(N6-N8)」只取 N6/N7/N8 三档（它本就是按这三档取最短）。"""
        from dota_stats.ui_build import ALL_DIFF
        self.app.rows = [make_row("影魔", difficulty="N8", sec=900),
                         make_row("影魔", difficulty="N7", sec=800),
                         make_row("影魔", difficulty="N3", sec=600)]
        self.app.best_diff_var.set(ALL_DIFF)
        self.app._render_best()
        self.assertEqual(sorted(self.col_values("difficulty", self.app.best_tree)),
                         ["N7", "N8"], "低难度不参与最佳战绩")

    def test_recent_rank_column_renumbers_after_sort(self):
        """近期战绩时间后面有排名列：从 1 连续编号，每次重排都从 1 重新开始。"""
        self.app.rows = [make_row("甲", bp=300), make_row("乙", bp=100),
                         make_row("丙", bp=200)]
        self.app.apply_filter()
        self.assertEqual(self.col_values("rank"), ["1", "2", "3"])
        # 按积分降序 → 排名仍从 1 开始，且与新的行序一致
        self.app._on_sort("bp")          # 升序
        self.app._on_sort("bp")          # 降序
        self.assertEqual(self.col_values("bp"), ["+300", "+200", "+100"])
        self.assertEqual(self.col_values("rank"), ["1", "2", "3"])
        # 恢复原始顺序也重新从 1 编号
        self.app._on_sort("bp")          # 回到原始
        self.assertEqual(self.col_values("rank"), ["1", "2", "3"])
        self.assertEqual(self.col_values("bp"), ["+300", "+100", "+200"])

    def test_best_rank_column_renumbers_after_sort(self):
        """最佳战绩排名列同样按当前排序从 1 编号。"""
        self.app.rows = [make_row("甲", sec=1800, difficulty="N8"),
                         make_row("乙", sec=600, difficulty="N8"),
                         make_row("丙", sec=1200, difficulty="N8")]
        self.app.best_diff_var.set("N8")
        self.app._render_best()
        self.assertEqual(self.col_values("rank", self.app.best_tree), ["1", "2", "3"])
        self.assertEqual(self.col_values("duration", self.app.best_tree),
                         ["10:00", "20:00", "30:00"])
        # 最佳战绩默认即时长升序，点一下表头直接进降序：时长倒过来，排名依旧 1、2、3
        self.app._on_best_sort("duration")
        self.assertEqual(self.col_values("duration", self.app.best_tree),
                         ["30:00", "20:00", "10:00"])
        self.assertEqual(self.col_values("rank", self.app.best_tree), ["1", "2", "3"])

    def test_rank_column_header_is_not_sortable(self):
        """排名是派生编号：表头不绑定排序，避免点了只把数字反排。"""
        for tree in (self.app.tree, self.app.best_tree):
            self.assertEqual(tree.heading("rank", "text"), "排名")
            self.assertFalse(tree["columns"][1] == "rank" and False)
            command = tree.heading("rank", "command")
            self.assertIn(command, ("", None, ()), "排名表头不应有排序命令")

    def test_best_sort_first_click_is_ascending(self):
        """最佳战绩点第一下表头 → 从小到大（升序 ▲）。"""
        self.app.rows = [make_row("甲", bp=300, difficulty="N8"),
                         make_row("乙", bp=100, difficulty="N8")]
        self.app._on_best_sort("bp")
        bps = self.col_values("bp", self.app.best_tree)
        self.assertEqual(bps, ["+100", "+300"], "第一下升序：100 在前、300 在后")
        self.assertEqual(str(self.app.lbl_best_sort_hint.cget("text")), "排序：勇士积分 ▲")

    def test_best_default_sorts_duration_ascending(self):
        """最佳战绩默认按时长由低到高（升序 ▲）排序，无需点表头。"""
        self.assertEqual(self.app.best_sort_col, "duration")
        self.assertEqual(self.app.best_sort_state, 1)
        rows = [
            make_row("甲", sec=1800, difficulty="N8"),  # 30:00
            make_row("乙", sec=600, difficulty="N8"),   # 10:00
            make_row("丙", sec=1200, difficulty="N8"),  # 20:00
        ]
        self.app.rows = rows
        self.app.best_diff_var.set("N8")
        self.app._render_best()
        durs = self.col_values("duration", self.app.best_tree)
        self.assertEqual(durs, ["10:00", "20:00", "30:00"], "默认时长升序：短在前、长在后")
        self.assertEqual(str(self.app.lbl_best_sort_hint.cget("text")), "排序：时长 ▲")
        self.assertIn("▲", self.app.best_tree.heading("duration", "text"))

    def test_card_season_level_shows_member_name(self):
        """概览卡勇士等级带成员名：「78 级 (猪猪)」，方便只截这一小格看出是谁。"""
        self.app._on_data_info({"seasonLevel": 78, "memberLevel": 22,
                                "seasonNextLevelPoint": 7800,
                                "seasonCurrrentLevelPoint": 1158})
        cells = self.app._card_slots[0]
        self.assertEqual(cells[2][0].cget("text"),
                         f"78 级 ({self.app.identities[0]['name']})",
                         "勇士等级后应带成员名")
        self.assertEqual(cells[3][0].cget("text"), "22 级",
                         "会员等级保持原样，只有勇士等级带名字")

    def test_scroll_position_restored_after_rebuild(self):
        """内容真的变化、必须重建时，滚动位置仍要保留。"""
        self.app.rows = [make_row(bp=i) for i in range(30)]
        self.app.apply_filter()
        # 换一批数据触发真实重建
        self.app.rows = self.app.rows + [make_row(bp=99, hero="新增")]
        with mock.patch.object(self.app.tree, "yview", return_value=(0.4, 0.7)), mock.patch.object(
            self.app.tree, "yview_moveto"
        ) as moveto:
            self.app.apply_filter()
            moveto.assert_called_once_with(0.4)

    def test_unchanged_content_does_not_rebuild_trees(self):
        """内容未变时完全不重建战绩表 / 统计表：不 flash（R010 无感知刷新底线）。

        用户报过点「重置查询」时左边每日统计前三条会闪一下，根因就是无条件下
        destroy + 重建。这里直接盯 delete/insert 调用次数。
        """
        self.app.rows = [make_row(bp=i) for i in range(5)]
        self.app.apply_filter()
        self.app._render_best()
        self.app._render_days()
        before_days = [str(c) for c in self.app.day_rows_frame.winfo_children()]
        for tree in (self.app.tree, self.app.best_tree):
            with mock.patch.object(tree, "delete") as delete, \
                    mock.patch.object(tree, "insert") as insert:
                self.app._reset_query()
                delete.assert_not_called()
                insert.assert_not_called()
        self.assertEqual([str(c) for c in self.app.day_rows_frame.winfo_children()],
                         before_days, "每日统计的行控件必须原样保留，不能重建")

    def test_member_table_not_rebuilt_when_unchanged(self):
        self.app.render(make_data([]))
        ids_before = [str(c) for c in self.app.mem_list.winfo_children()]
        self.assertTrue(ids_before)
        self.app.render(make_data([]))
        self.assertEqual([str(c) for c in self.app.mem_list.winfo_children()], ids_before)

    # ---------- 手动刷新按钮 / 自动刷新开关 / 刷新中特效 ----------
    def test_refresh_button_present_and_auto_unchecked_by_default(self):
        self.assertTrue(self.app.btn_refresh.winfo_exists())
        self.assertEqual(str(self.app.btn_refresh.cget("text")), "刷新")
        self.assertEqual(self.app.auto_var.get(), 0, "自动刷新默认不勾")
        self.assertFalse(self.app.ctrl.enabled)
        self.assertEqual(str(self.app.auto_chk.cget("text")), "自动刷新")
        self.assertEqual(int(self.app.btn_refresh.cget("width")), 10,
                         "按钮宽度固定，切换刷新中文字时顶栏不跳动")

    def test_toggle_auto_refresh_enables_and_disables_timer(self):
        self.assertIsNone(self.app.ctrl._timer)
        self.app.auto_var.set(1)
        self.app._on_auto_toggle()
        self.assertTrue(self.app.ctrl.enabled)
        self.assertIsNotNone(self.app.ctrl._timer, "勾上应立刻排一轮")
        self.app.auto_var.set(0)
        self.app._on_auto_toggle()
        self.assertFalse(self.app.ctrl.enabled)
        self.assertIsNone(self.app.ctrl._timer, "取消勾选应撤掉待触发定时器")

    def test_manual_refresh_spins_and_blocks_repeat_clicks(self):
        self.app.refresh()
        self.assertTrue(self.app._manual_busy)
        self.assertTrue(self.app._spin_active)
        self.assertIn("刷新中", str(self.app.btn_refresh.cget("text")))
        seq = self.app._fetch_seq
        self.app.refresh()  # 这组线程未结束，重复点击无效
        self.assertEqual(self.app._fetch_seq, seq, "不得再起一组线程")
        self.app._finish_round()  # 模拟这组三个接口全部收齐
        self.assertFalse(self.app._manual_busy)
        self.assertFalse(self.app._spin_active)
        self.assertEqual(str(self.app.btn_refresh.cget("text")), "刷新")

    def test_auto_round_has_no_spin_effect(self):
        self.app._begin_fetch(manual=False)
        self.assertFalse(self.app._spin_active, "自动轮保持无感知，不显示刷新中特效")
        self.assertEqual(str(self.app.btn_refresh.cget("text")), "刷新")
        self.app._finish_round()

    def test_default_unchecked_does_not_schedule_next_round(self):
        self.app._begin_fetch(manual=False)
        self.app._finish_round()
        self.assertIsNone(self.app.ctrl._timer, "默认不勾：取完一轮就停，不轮询")

    def test_manual_refresh_preempts_in_flight_round(self):
        self.app._begin_fetch(manual=False)
        old_seq = self.app._fetch_seq
        old_cancel = self.app._round_cancel
        self.app.refresh()  # 立刻起新组，不等 5 秒定时器
        self.assertGreater(self.app._fetch_seq, old_seq)
        self.assertTrue(old_cancel.is_set(), "旧组应被取消，线程快速退出")
        self.assertTrue(self.app._manual_busy)
        # 旧组迟到的结果按 seq 丢弃，不得计入当前组
        for t in list(self.app._round_threads):
            t.join(timeout=1)
        while not self.app._results.empty():
            self.app._results.get_nowait()
        self.app._results.put(("ranking", {"rank": 999}, None, "排行榜", old_seq))
        self.app._poll_results(self.app._fetch_seq)
        self.assertEqual(self.app._round["done"], 0)
        self.assertNotEqual(self.app.profile["rank"], 999)

    def test_failed_interface_keeps_old_content(self):
        """逐接口独立更新：某接口失败时不覆盖上一轮已成功的区块内容。"""
        ok = make_data([make_row("甲", 300)])
        self.app.render(ok)  # 成功一轮：填满排行榜/赛季/会员/总场次
        old_season = self.app.profile["seasonLevel"]
        old_member = self.app.profile["memberLevel"]
        old_match = self.app.profile["matchCount"]
        self.assertEqual(len(self.app._card_slots), len(self.app.identities),
                         "成功时每人一行概览齐全")

        # 模拟「会员/赛季资料」接口失败：数据解析为空，并标记 failed
        bad = make_data([make_row("甲", 300)],
                        warnings=["会员/赛季资料 请求失败（TimeoutError）"])
        bad["failed"] = ["会员/赛季资料"]
        bad["profile"] = {k: None for k in PROFILE}
        bad["profile"]["rank"] = 12  # 排行榜接口未失败，新数据有效
        self.app.render(bad)

        # 失败接口的字段必须保留上一轮旧内容，不更新
        self.assertEqual(self.app.profile["seasonLevel"], old_season)
        self.assertEqual(self.app.profile["memberLevel"], old_member)
        self.assertEqual(self.app.profile["matchCount"], old_match)
        self.assertEqual(len(self.app._card_slots), len(self.app.identities),
                         "失败接口不删概览行，旧内容保留")
        # 未失败的排行榜接口正常刷新
        self.assertEqual(self.app.profile["rank"], 12)

    def test_all_interfaces_failed_keeps_everything(self):
        """三个接口全失败时，所有区块保持上一轮旧内容，不闪烁清空。"""
        ok = make_data([make_row("甲", 300)])
        self.app.render(ok)
        before = dict(self.app.profile)
        before_rows = list(self.app.rows)

        all_bad = make_data([make_row("甲", 300)], warnings=["a", "b", "c"])
        all_bad["failed"] = ["排行榜", "会员/赛季资料", "近期战绩"]
        all_bad["profile"] = {k: None for k in PROFILE}
        all_bad["profile"]["rank"] = "-"
        all_bad["rows"] = []
        all_bad["days"] = []
        self.app.render(all_bad)

        self.assertEqual(self.app.profile, before, "全失败时 profile 不变")
        self.assertEqual(self.app.rows, before_rows, "全失败时战绩表不变")


    def test_hero_filter_dropdown_lists_and_filters(self):
        rows = [make_row("影魔", bp=1), make_row("幻刺", bp=2), make_row("影魔", bp=3)]
        self.app.rows = rows
        self.app._refresh_hero_options()
        self.assertIn("全部英雄", self.app.hero_filter["values"])
        self.assertIn("影魔", self.app.hero_filter["values"])
        self.assertIn("幻刺", self.app.hero_filter["values"])
        self.app.hero_filter_var.set("影魔")
        self.app._on_recent_hero_selected()
        self.assertEqual(len(self.app.tree.get_children()), 2, "只显示筛选的英雄")

    def test_best_records_keeps_shortest_per_hero_difficulty(self):
        rows = [
            make_row("影魔", bp=100, sec=600, difficulty="N8"),   # 最短 → 应保留
            make_row("影魔", bp=300, sec=1200, difficulty="N8"),  # 积分更高但更久 → 丢弃
            make_row("影魔", bp=200, sec=900, difficulty="N7"),
            make_row("幻刺", bp=50, sec=300, difficulty="N8"),
        ]
        self.app.rows = rows
        self.app.best_diff_var.set("N8")
        self.app._render_best()
        vals = self.app.best_tree.get_children()
        self.assertEqual(len(vals), 2, "N8 下每个英雄保留最短一条")
        bp = [self.app.best_tree.item(i, "values")[list(self.app.best_tree["columns"]).index("bp")] for i in vals]
        self.assertIn("+100", bp, "影魔 N8 取最短(600s) 而非积分最高的 300")
        self.assertIn("+50", bp, "幻刺 N8 取 50")
        self.app.best_diff_var.set("全部(N6-N8)")
        self.app._render_best()
        self.assertEqual(len(self.app.best_tree.get_children()), 3,
                         "全部难度：影魔列两行(N8/N7) + 幻刺一行")

    def test_hero_awaken_and_non_awaken_are_same_hero(self):
        # 觉醒 / 非觉醒英雄名相同，下拉与筛选应视为同一英雄
        r1 = make_row("影魔", bp=100); r1["awaken"] = True
        r2 = make_row("影魔", bp=200); r2["awaken"] = False
        self.app.rows = [r1, r2]
        self.app._refresh_hero_options()
        heroes = [h for h in self.app.hero_filter["values"] if h != "全部英雄"]
        self.assertEqual(heroes, ["影魔"], "觉醒与非觉醒只算一个英雄")
        self.app.hero_filter_var.set("影魔")
        self.app._on_recent_hero_selected()
        self.assertEqual(len(self.app.tree.get_children()), 2)

    def test_typing_only_narrows_dropdown_not_table(self):
        """两阶段核心：打字只收窄下拉候选，不筛表；从下拉选中后才生效。"""
        rows = [make_row("影魔", bp=1), make_row("幻刺", bp=2), make_row("影魔", bp=3)]
        self.app.rows = rows
        self.app._refresh_hero_options()
        self.app.apply_filter()  # 先渲染全量作为基线
        self.assertEqual(len(self.app.tree.get_children()), 3)
        self.app.hero_filter_var.set("影")
        self.app._on_recent_hero_typing()
        self.assertEqual(list(self.app.hero_filter["values"]), ["全部英雄", "影魔"],
                         "下拉候选被搜索词收窄")
        self.assertEqual(len(self.app.tree.get_children()), 3,
                         "打字阶段表格仍是全量，未被搜索词筛选")
        self.app.hero_filter_var.set("影魔")
        self.app._on_recent_hero_selected()
        self.assertEqual(len(self.app.tree.get_children()), 2, "选中后才筛表")
        self.assertEqual(str(self.app.lbl_hero_hint.cget("text")), "筛选：影魔")

    def test_half_typed_search_does_not_break_sort(self):
        """半输入状态下排序仍按上一次已选中的英雄，不被搜索词误筛。"""
        rows = [make_row("影魔", bp=1), make_row("幻刺", bp=2), make_row("影魔", bp=3)]
        self.app.rows = rows
        self.app.hero_filter_var.set("影魔")
        self.app._on_recent_hero_selected()
        self.app.hero_filter_var.set("幻")   # 只打字、不选中
        self.app._on_recent_hero_typing()
        self.app._on_sort("bp")
        self.assertEqual(len(self.app.tree.get_children()), 2, "仍按已选中的影魔")
        self.assertEqual(self.app.hero_selected["recent"], "影魔")

    def test_best_tab_has_own_two_stage_hero_search(self):
        """最佳战绩也有独立的两阶段英雄搜索框，且与近期战绩互不影响。"""
        rows = [
            make_row("影魔", bp=100, sec=600, difficulty="N8"),
            make_row("幻刺", bp=50, sec=300, difficulty="N8"),
        ]
        self.app.rows = rows
        self.app._refresh_hero_options()
        self.assertIn("影魔", self.app.best_hero_filter["values"])
        self.app.best_hero_filter_var.set("幻")
        self.app._on_best_hero_typing()
        self.assertEqual(list(self.app.best_hero_filter["values"]), ["全部英雄", "幻刺"])
        self.app.best_diff_var.set("N8")
        self.app._render_best()
        self.assertEqual(len(self.app.best_tree.get_children()), 2, "打字不筛表")
        self.app.best_hero_filter_var.set("幻刺")
        self.app._on_best_hero_selected()
        self.assertEqual(len(self.app.best_tree.get_children()), 1, "选中后只剩幻刺")
        self.assertEqual(str(self.app.lbl_best_hero_hint.cget("text")), "筛选：幻刺")
        self.assertEqual(self.app.hero_selected["recent"], "全部英雄", "两个 tab 筛选独立")

    def test_select_all_heroes_clears_filter(self):
        """从下拉选中「全部英雄」可清除已生效的筛选。"""
        rows = [make_row("影魔", bp=1), make_row("幻刺", bp=2)]
        self.app.rows = rows
        self.app.hero_filter_var.set("影魔")
        self.app._on_recent_hero_selected()
        self.assertEqual(len(self.app.tree.get_children()), 1)
        self.app.hero_filter_var.set("全部英雄")
        self.app._on_recent_hero_selected()
        self.assertEqual(len(self.app.tree.get_children()), 2)
        self.assertEqual(str(self.app.lbl_hero_hint.cget("text")), "全部英雄")

    def _hero_filter_fixture(self, rows=None):
        rows = rows or [make_row("影魔", bp=1), make_row("幻刺", bp=2), make_row("影魔", bp=3)]
        self.app.rows = rows
        self.app._refresh_hero_options()
        self.app.apply_filter()
        return self.app.hero_filter

    def test_return_binding_exists_on_both_tabs(self):
        """回归：两个搜索框都必须绑定 <Return> 且指向确认处理函数，否则回车毫无反应。

        隐藏窗口下 Tk 不派发按键事件，故用绑定脚本断言接线，逻辑由下面的
        _on_*_hero_confirm 用例覆盖（真实按键另由可见窗口端到端验证）。
        """
        for combo, name in (
            (self.app.hero_filter, "_on_recent_hero_return"),
            (self.app.best_hero_filter, "_on_best_hero_return"),
        ):
            script = str(combo.bind("<Return>"))
            self.assertTrue(script.strip(), "<Return> 必须绑定")
            self.assertIn(name, script, "回车必须接到延迟确认处理函数")

    def test_hero_var_traces_cover_ime_input(self):
        """中文输入法不派发 <KeyRelease>，候选收窄必须挂在 textvariable 上。"""
        for var in (self.app.hero_filter_var, self.app.best_hero_filter_var):
            self.assertTrue(var.trace_info(), "两个搜索框都必须安装 write trace")

    def test_ime_input_narrows_candidates_without_keyrelease(self):
        """输入法逐字提交汉字（无任何按键事件）也要收窄下拉，且不动表格。"""
        combo = self._hero_filter_fixture(
            [make_row("兽王", bp=1), make_row("全能骑士", bp=2), make_row("影魔", bp=3)]
        )
        combo.delete(0, "end")
        for ch in "兽王":
            combo.insert("end", ch)  # 模拟 IME 合成结束提交汉字
        self.assertEqual(list(combo["values"]), ["全部英雄", "兽王"])
        self.assertEqual(combo.get(), "兽王", "输入框内容不能被改写")
        self.assertEqual(len(self.app.tree.get_children()), 3, "打字阶段表格不动")
        self.assertEqual(self.app.hero_selected["recent"], "全部英雄")

    def test_best_tab_ime_input_narrows_candidates(self):
        """最佳战绩的搜索框同样覆盖输入法输入。"""
        self.app.rows = [make_row("兽王", bp=1, sec=600), make_row("影魔", bp=2, sec=900)]
        self.app._refresh_hero_options()
        combo = self.app.best_hero_filter
        combo.delete(0, "end")
        combo.insert(0, "兽")
        self.assertEqual(list(combo["values"]), ["全部英雄", "兽王"])

    def test_ime_composition_return_does_not_reset_input(self):
        """输入法组字期按回车上屏：按键瞬间为空、之后汉字才落进来，不得确认。"""
        combo = self._hero_filter_fixture()
        combo.set("影魔")
        self.app._on_recent_hero_confirm()
        self.assertEqual(self.app.hero_selected["recent"], "影魔")
        combo.delete(0, "end")  # 组字期：编辑框里还没有汉字
        self.app._hero_return_deferred("recent", combo, self.app.lbl_hero_hint,
                                       self.app.apply_filter, "")
        combo.insert(0, "兽王")  # 回车之后 IME 才把汉字提交进编辑框
        self.app._hero_return_deferred("recent", combo, self.app.lbl_hero_hint,
                                       self.app.apply_filter, "")
        self.assertEqual(combo.get(), "兽王", "刚上屏的中文不能被写回「全部英雄」")
        self.assertEqual(self.app.hero_selected["recent"], "影魔", "筛选不能被误清")

    def test_return_after_plain_typing_confirms(self):
        """普通打字后回车（前后文本一致）仍然正常生效。"""
        combo = self._hero_filter_fixture()
        combo.set("影魔")
        self.app._hero_return_deferred("recent", combo, self.app.lbl_hero_hint,
                                       self.app.apply_filter, "影魔")
        self.assertEqual(self.app.hero_selected["recent"], "影魔")
        self.assertEqual(len(self.app.tree.get_children()), 2)

    def test_return_with_empty_text_is_ignored(self):
        """空文本回车不清除筛选：清掉筛选只能从下拉选「全部英雄」。"""
        combo = self._hero_filter_fixture()
        combo.set("影魔")
        self.app._on_recent_hero_confirm()
        combo.delete(0, "end")
        self.app._hero_return_deferred("recent", combo, self.app.lbl_hero_hint,
                                       self.app.apply_filter, "")
        self.assertEqual(self.app.hero_selected["recent"], "影魔")
        self.assertEqual(combo.get(), "")

    def test_enter_confirms_typed_hero(self):
        """回车确认路径：输入精确英雄名 → 生效筛选并高亮提示。"""
        combo = self._hero_filter_fixture()
        combo.set("影魔")
        self.app._on_recent_hero_confirm()
        self.assertEqual(self.app.hero_selected["recent"], "影魔")
        self.assertEqual(len(self.app.tree.get_children()), 2)
        self.assertEqual(str(self.app.lbl_hero_hint.cget("text")), "筛选：影魔")

    def test_enter_autocompletes_unique_match(self):
        """打「幻」回车自动补全为唯一候选「幻刺」并生效。"""
        combo = self._hero_filter_fixture()
        combo.set("幻")
        self.app._on_recent_hero_confirm()
        self.assertEqual(combo.get(), "幻刺")
        self.assertEqual(self.app.hero_selected["recent"], "幻刺")
        self.assertEqual(len(self.app.tree.get_children()), 1)
        self.assertEqual(str(self.app.lbl_hero_hint.cget("text")), "筛选：幻刺")

    def test_enter_empty_clears_filter(self):
        combo = self._hero_filter_fixture()
        combo.set("影魔")
        self.app._on_recent_hero_confirm()
        combo.set("")
        self.app._on_recent_hero_confirm()
        self.assertEqual(self.app.hero_selected["recent"], "全部英雄")
        self.assertEqual(len(self.app.tree.get_children()), 3)

    def test_enter_multiple_matches_waits_for_dropdown(self):
        """多个候选时回车不擅自选，保留下拉让用户点选。"""
        combo = self._hero_filter_fixture(
            [make_row("影魔", bp=1), make_row("影刺", bp=2), make_row("幻刺", bp=3)]
        )
        combo.set("影")
        self.app._on_recent_hero_confirm()
        self.assertEqual(self.app.hero_selected["recent"], "全部英雄")
        self.assertEqual(len(self.app.tree.get_children()), 3)

    def test_enter_no_match_keeps_typed_text(self):
        combo = self._hero_filter_fixture()
        combo.set("影魔")
        self.app._on_recent_hero_confirm()
        combo.set("不存在的英雄")
        self.app._on_recent_hero_confirm()
        self.assertEqual(combo.get(), "不存在的英雄", "无匹配时保留输入，不冲掉中文")
        self.assertEqual(self.app.hero_selected["recent"], "影魔", "生效值不变")
        self.assertEqual(len(self.app.tree.get_children()), 2)

    def test_blur_clears_meaningless_search(self):
        """失焦时清掉无意义的半截搜索词，避免框里留误导文本。"""
        combo = self._hero_filter_fixture()
        combo.set("zzz")
        self.app._hero_blur_deferred("recent", combo)
        self.assertEqual(combo.get(), "全部英雄")
        self.assertEqual(self.app.hero_selected["recent"], "全部英雄")

    def test_blur_keeps_chinese_prefix(self):
        """输入法打到一半的前缀（「影」是「影魔」的子串）失焦时不能被冲掉。"""
        combo = self._hero_filter_fixture()
        combo.set("影")
        self.app._hero_blur_deferred("recent", combo)
        self.assertEqual(combo.get(), "影")
        self.assertEqual(list(combo["values"]), ["全部英雄", "影魔"])

    def test_best_tab_enter_confirms_hero(self):
        """最佳战绩的回车确认同样生效，且不影响近期战绩。"""
        rows = [
            make_row("影魔", bp=100, sec=600, difficulty="N8"),
            make_row("幻刺", bp=50, sec=300, difficulty="N8"),
        ]
        self.app.rows = rows
        self.app._refresh_hero_options()
        self.app.best_diff_var.set("N8")
        self.app._render_best()
        self.app.best_hero_filter.set("幻")
        self.app._on_best_hero_confirm()
        self.assertEqual(self.app.hero_selected["best"], "幻刺")
        self.assertEqual(len(self.app.best_tree.get_children()), 1)
        self.assertEqual(self.app.hero_selected["recent"], "全部英雄")


class TestAutoRefreshPersistence(unittest.TestCase):
    """自动刷新开关跨重启：用同一个本地库反复重建 App 模拟关掉 exe 再打开。"""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="dota-pref-test-")
        self.db_path = os.path.join(self.tmpdir, "pref.db")
        self.root = None
        self.app = None
        self.cfg = dict(CFG, dbPath=self.db_path)
        self._new_app()

    def _new_app(self, **overrides):
        """销毁旧实例后用同一个 dbPath 重新构造（等价于重新打开 exe）。"""
        if self.app is not None:
            self.app._on_close()
            self.app = None
        elif self.root is not None:
            self.root.destroy()
        self.root = A.tk.Tk()
        self.root.withdraw()
        cfg = dict(self.cfg, **overrides)
        with mock.patch.object(
            A, "load_json",
            side_effect=lambda name: dict(cfg) if name == "config.json" else HEROES,
        ):
            self.app = A.App(self.root)
        self.app.fetcher.fetch_ranking = lambda: {"rank": 12}
        self.app.fetcher.fetch_info = lambda: dict(PROFILE)
        self.app.fetcher.fetch_recent = lambda: {"matches": []}

    def tearDown(self):
        if self.app is not None:
            self.app._on_close()
        elif self.root is not None:
            self.root.destroy()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def saved(self):
        return A.storage.get_meta(self.db_path, A.PREF_AUTO_REFRESH, None)

    def test_no_saved_pref_uses_config_default(self):
        self.assertEqual(self.app.auto_var.get(), 0)
        self.assertFalse(self.app.ctrl.enabled)
        self.assertIsNone(self.saved(), "从未点过开关不应写库，避免锁死 config 默认值")
        self._new_app(autoRefresh=1)
        self.assertEqual(self.app.auto_var.get(), 1, "没存过时 config.autoRefresh=1 仍是默认")
        self.assertTrue(self.app.ctrl.enabled)

    def test_checkbox_click_persists_on_state_across_restart(self):
        self.app.auto_chk.invoke()  # 真实点一下小勾：切变量 + 触发 command
        self.assertEqual(self.app.auto_var.get(), 1)
        self.assertTrue(self.app.ctrl.enabled)
        self.assertEqual(self.saved(), "1")
        self._new_app()
        self.assertEqual(self.app.auto_var.get(), 1, "重启后必须仍是开启")
        self.assertTrue(self.app.ctrl.enabled, "重启后继续自动刷新")

    def test_uncheck_overrides_config_default_after_restart(self):
        self.app.auto_chk.invoke()   # 先开
        self.app.auto_chk.invoke()   # 再关
        self.assertEqual(self.saved(), "0")
        self._new_app(autoRefresh=1)
        self.assertEqual(self.app.auto_var.get(), 0, "用户关过就以用户选择为准")
        self.assertFalse(self.app.ctrl.enabled)
        self.assertIsNone(self.app.ctrl._timer, "关闭态不得排自动轮定时器")

    def test_last_choice_wins_after_multiple_toggles(self):
        for _ in range(3):
            self.app.auto_chk.invoke()
        self.assertEqual(self.app.auto_var.get(), 1)
        self._new_app()
        self.assertEqual(self.app.auto_var.get(), 1)
        self.app.auto_chk.invoke()
        self._new_app()
        self.assertEqual(self.app.auto_var.get(), 0, "最后一次选择生效")

    def test_write_failure_does_not_break_toggle(self):
        with mock.patch.object(A.storage, "set_meta", side_effect=OSError("disk full")):
            self.app.auto_chk.invoke()
        self.assertTrue(self.app.ctrl.enabled, "写库失败不能影响本次开关是否生效")
        self._new_app()
        self.assertEqual(self.app.auto_var.get(), 0, "没能落盘时回落到 config 默认值")


class TestEfficiencyColumn(unittest.TestCase):
    """近期 / 最佳战绩末尾「效率」列：扣掉每日任务奖励后每小时的勇士积分。"""

    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmpdir = tempfile.mkdtemp(prefix="dota-ui-eff-")
        cfg = dict(CFG, dbPath=os.path.join(self.tmpdir, "ui.db"))
        with mock.patch.object(
            A, "load_json", side_effect=lambda name: dict(cfg) if name == "config.json" else HEROES
        ):
            self.app = A.App(self.root)
        self.app.fetcher.fetch_recent = lambda: {"matches": []}

    def tearDown(self):
        self.app._on_close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_efficiency_is_last_column_with_correct_values(self):
        rows = [
            make_row("甲", bp=160, sec=600, difficulty="N8"),
            make_row("乙", bp=120, sec=1800, difficulty="N8"),
        ]
        rows[0]["eff"] = A.match_efficiency(160, 100, 600)   # 360
        rows[1]["eff"] = A.match_efficiency(120, 100, 1800)  # 40
        self.app.rows = rows
        self.app.apply_filter()
        tree = self.app.tree
        self.assertEqual(list(tree["columns"])[-1], "eff")
        self.assertEqual(tree.heading("eff", "text"), "效率")
        idx = list(tree["columns"]).index("eff")
        vals = [tree.item(i, "values")[idx] for i in tree.get_children()]
        self.assertEqual(vals, ["360", "40"])
        # 最佳战绩表同样带效率列
        self.app._render_best()
        bidx = list(self.app.best_tree["columns"]).index("eff")
        bvals = [self.app.best_tree.item(i, "values")[bidx]
                 for i in self.app.best_tree.get_children()]
        self.assertEqual(bvals, ["360", "40"])

    def test_efficiency_sort_by_raw_value(self):
        self.app.rows = []
        for bp, sec, eff in ((150, 1800, 100), (700, 600, 600), (300, 1200, 300)):
            r = make_row("甲", bp=bp, sec=sec, difficulty="N8")
            r["eff"] = eff
            self.app.rows.append(r)
        self.app.apply_filter()
        self.app._on_sort("eff")
        idx = list(self.app.tree["columns"]).index("eff")
        now = [self.app.tree.item(i, "values")[idx] for i in self.app.tree.get_children()]
        self.assertEqual(now, ["100", "300", "600"])
        self.assertIn("效率 ▲", str(self.app.lbl_sort_hint.cget("text")))

    def test_efficiency_survives_auto_refresh_without_rebuild(self):
        r = make_row("甲", bp=160, sec=600, difficulty="N8")
        r["eff"] = A.match_efficiency(160, 100, 600)
        self.app.rows = [r]
        self.app.apply_filter()
        ids = list(self.app.tree.get_children())
        self.app.apply_filter()  # 数据未变
        self.assertEqual(list(self.app.tree.get_children()), ids, "效率列不变不应重建行")

    def test_missing_eff_shows_dash(self):
        r = make_row("甲", bp=100, sec=0, difficulty="N8")
        r["eff"] = None
        self.app.rows = [r]
        self.app.apply_filter()
        idx = list(self.app.tree["columns"]).index("eff")
        self.assertEqual(self.app.tree.item(self.app.tree.get_children()[0], "values")[idx], "-")


if __name__ == "__main__":
    unittest.main()
