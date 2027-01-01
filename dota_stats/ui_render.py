"""App Mixin：概览卡、会员/勇士表、每日/每月统计与战绩表渲染、排序过滤。"""

import math
import tkinter as tk
from tkinter import ttk
from datetime import datetime, timedelta
from .domain import MEMBER_BASE, MEMBER_STEP, SORT_KEYS, WARRIOR_BASE, WARRIOR_STEP, daily_task_progress, fmt_duration, fmt_gap, level_cum, level_from_exp, member_checkin_text
from .identity import ALL_DATES, ALL_PEOPLE
from .ui_build import ALL_DIFF, DIFF_LEVELS, PARTY_ALL, RECENT_ALL_DIFF
from .theme import ACCENT, ACCENT_SOFT, BG, BTN_HOVER, DANGER, FONT_NUM, FONT_UI, LINE, MUTED, PANEL, PANEL_SOFT, S2, SELF_ROW_BG, SELF_ROW_BG_ALT, TEXT


class UIRenderMixin:

    def _toggle_member(self):
        self.member_open = not self.member_open
        if self.member_open:
            self.mem_body.pack(fill="x", pady=(S2, 0), after=self.mem_summary)
            self.mem_toggle.config(text="会员等级预测（未来 100 级）  ▲")
        else:
            self.mem_body.pack_forget()
            self.mem_toggle.config(text="会员等级预测（未来 100 级）  ▼")
        self.left_canvas.configure(scrollregion=self.left_canvas.bbox("all"))

    @staticmethod
    def _num(widget, default=None):
        try:
            return float(widget.get().strip())
        except (ValueError, AttributeError, tk.TclError):
            return default

    def _render_member_table(self):
        """按每天固定会员经验，推算未来 100 级的达成日期与所需天数；竖向排列，三列带表头"""
        signature = (
            self.profile.get("memberPointTotal"),
            self._num(self.mem_daily),
            datetime.now().date(),
        )
        if signature == self._mem_signature:
            return  # 自动刷新数据没变就不重建，避免闪烁与滚动跳动
        self._mem_signature = signature
        view = self.mem_canvas.yview()
        for c in self.mem_list.winfo_children():
            c.destroy()
        total = self.profile.get("memberPointTotal") or 0
        cur = level_from_exp(total, MEMBER_STEP, MEMBER_BASE)
        daily = self._num(self.mem_daily)
        if not total or daily is None or daily <= 0:
            self.mem_summary.config(text="当前会员经验未知，或「每日经验」需填写大于 0 的数字")
            return

        today = datetime.now().date()
        items = []  # (lv, date, days)
        for i in range(1, 101):
            lv = cur + i
            need = level_cum(lv, MEMBER_STEP, MEMBER_BASE) - total
            days = max(0, math.ceil(need / daily))
            items.append((lv, (today + timedelta(days=days)).strftime("%Y-%m-%d"), days))

        for idx, (lv, d, days) in enumerate(items):
            bg = PANEL if idx % 2 == 0 else PANEL_SOFT
            row = tk.Frame(self.mem_list, bg=bg)
            row.pack(fill="x")
            vals = (f"{lv} 级", d, f"{days} 天")
            for i, ((_text, w), val) in enumerate(zip(self.mem_cols_def, vals)):
                row.columnconfigure(i, minsize=w, weight=1)
                # 等级列用强调色突出，达成日期常规字，所需天数弱化
                fg = ACCENT if i == 0 else (TEXT if i == 1 else MUTED)
                lbl = tk.Label(
                    row, text=val, bg=bg, fg=fg,
                    font=(FONT_NUM, 12), anchor="center", pady=4,
                )
                lbl.grid(row=0, column=i, sticky="ew")
                self._make_selectable(lbl)
            tk.Frame(self.mem_list, bg=LINE, height=1).pack(fill="x")

        self.mem_canvas.yview_moveto(view[0])
        self.mem_summary.config(
            text=(
                f"当前 {cur} 级 · 总经验 {total:,} · 本级 "
                f"{self.profile.get('memberCurrPoint', 0):,}/{self.profile.get('memberNextPoint', 0):,}"
                f" · 按每天 {daily:g} 经验\n"
                f"{cur + 1}~{cur + 100} 级（最近一级 {items[0][1]} · 约 {items[0][2]} 天；仅计每日签到，可在上方修改）"
            )
        )
        self.left_canvas.configure(scrollregion=self.left_canvas.bbox("all"))

    def _on_self_toggle(self, keep_manual=False):
        """勾选「是自己」→ 起始等级置灰并用自己当前总积分起算；取消 → 置空可填。
        升到等级默认 = 起始等级 +10，方便直接看到预测结果。"""
        own = level_from_exp(self.profile.get("seasonPointTotal") or 0, WARRIOR_STEP, WARRIOR_BASE)
        self.war_start.configure(state="normal")
        if self.self_var.get():
            self.war_start.delete(0, "end")
            self.war_start.insert(0, str(own))
            self.war_start.configure(state="disabled")
            # 升到等级仅在用户尚未填写时给默认（起始+10），
            # 避免自动刷新每轮覆盖用户已改的值
            if not self.war_target.get().strip():
                self.war_target.delete(0, "end")
                self.war_target.insert(0, str(own + 10))
        elif not keep_manual:
            # 显式取消勾选：清空两个等级框，由用户手动填写
            self.war_start.delete(0, "end")
            self.war_target.delete(0, "end")
        elif not self.war_target.get().strip():
            # 未勾选但保留手动值：升到等级为空时按「起始等级 +10」给默认
            start = self._num(self.war_start)
            if start is not None:
                self.war_target.delete(0, "end")
                self.war_target.insert(0, str(int(start) + 10))
        self._render_warrior()

    def _render_warrior(self):
        p = self.profile
        total = p.get("seasonPointTotal") or 0
        own = level_from_exp(total, WARRIOR_STEP, WARRIOR_BASE)
        self.war_info.config(
            text=(
                f"自己勇士：{own} 级 · 总积分 {total:,} · 本级 "
                f"{p.get('seasonCurrPoint', 0):,}/{p.get('seasonNextPoint', 0):,}"
                f" · 近期场均 {fmt_duration(self.avg_duration)}"
            )
        )

        if self.self_var.get():
            start_level, start_exp = own, total
        else:
            start_level = self._num(self.war_start)
            start_exp = level_cum(int(start_level), WARRIOR_STEP, WARRIOR_BASE) if start_level else None
        target = self._num(self.war_target)
        avg = self._num(self.war_avg)
        gpd = self._num(self.war_games)

        if start_exp is None or target is None or avg is None or gpd is None or avg <= 0 or gpd <= 0:
            self.war_res1.config(text="请填写有效的起始等级 / 升至等级 / 积分 / 每天把数")
            self.war_res2.config(text="")
            self.war_hint.config(text="")
            return

        target = int(target)
        need = level_cum(target, WARRIOR_STEP, WARRIOR_BASE) - start_exp
        if need <= 0:
            self.war_res1.config(text=f"升至等级需高于起始等级（当前按 {start_level:g} 级起算）")
            self.war_res2.config(text="")
            self.war_hint.config(text="")
            return

        games_pure = math.ceil(need / avg)
        hours_pure = games_pure * self.avg_duration / 3600 if self.avg_duration else 0
        daily_pts = gpd * avg + self.task_points
        days = math.ceil(need / daily_pts)
        games_real = max(0, math.ceil((need - days * self.task_points) / avg))
        hours_real = games_real * self.avg_duration / 3600 if self.avg_duration else 0

        self.war_res1.config(
            text=(
                f"需要 {games_pure:,} 局 · 约 {hours_pure:,.1f} 小时"
                f"（纯靠对局，场均 {fmt_duration(self.avg_duration)}）"
            )
        )
        self.war_res2.config(
            text=(
                f"需要 {days:,} 天 · 约 {days / 30.4:.1f} 个月"
                f"（每天 {gpd:g} 把 × {avg:g} + 任务 {self.task_points} = {daily_pts:,.0f} 积分）"
            )
        )
        self.war_hint.config(
            text=(
                f"{start_level:g} 级 → {target} 级 共需 {need:,} 积分；"
                f"计入每天 {self.task_points} 任务奖励后，实际约 {games_real:,} 局 / {hours_real:,.1f} 小时"
                f"（「是自己」时按当前总积分 {total:,} 起算）"
            )
        )

    def _style_tree(self, tree, big=False):
        """配置表格样式。big=True 使用更大字体"""
        style = ttk.Style()
        name = "BigTreeview" if big else "Treeview"
        head = "BigTreeview.Heading" if big else "Treeview.Heading"
        font = (FONT_UI, 11) if big else (FONT_UI, 10)
        rowh = 34 if big else 28

        style.configure(
            name,
            background=PANEL,
            fieldbackground=PANEL,
            foreground=TEXT,
            rowheight=rowh,
            borderwidth=0,
            relief="flat",
            font=font,
        )
        style.configure(
            head,
            background=PANEL_SOFT,
            foreground=MUTED,
            relief="flat",
            borderwidth=0,
            padding=(4, 6),
            font=(FONT_UI, 9, "bold"),
        )
        # 表头悬停用深色高亮 + 强调色文字；选中行蓝底配深色字，避免
        # clam 默认的白字蓝底（#ffffff / #4a6984）对比不足。
        style.map(head, background=[("active", BTN_HOVER)],
                  foreground=[("active", ACCENT)])
        style.map(name, background=[("selected", ACCENT)],
                  foreground=[("selected", BG)])
        if tree is not None:
            tree.tag_configure("odd", background=PANEL, foreground=TEXT)
            tree.tag_configure("even", background=PANEL_SOFT, foreground=TEXT)
            # 自己账号行：整行高亮蓝底（两档斑马纹），字体颜色不变（R077）
            tree.tag_configure("self_odd", background=SELF_ROW_BG, foreground=TEXT)
            tree.tag_configure("self_even", background=SELF_ROW_BG_ALT, foreground=TEXT)

    # ---------- 区块渲染：每日统计（仅近期战绩接口成功才重建） ----------
    def _render_stats_rows(self, frame, cols_def, rows, canvas):
        """每日 / 每月统计共用：斑马纹 + 1px 细线，固定 10 行高度内滚动。

        内容与上次完全一致时不重建：这几张表是纯 tk 控件拼的，重建必须
        destroy 全部子控件再 pack，视觉上会整表闪一下（用户报的「前三条闪」）。
        比对键含日期/玩家/场次/积分/耗时/效率六列显示值，任何真实变化都会重建。
        """
        display = []
        for d in rows:
            eff = f"{d['eff']:.2f}" if d["eff"] >= 0 else "-"
            display.append((d["date"], d.get("who", self.self_name), str(d["count"]),
                            f"{d['points']:,}", d["time"], eff))
        # 缓存在 frame 自身属性上：用 id(frame) 当键会踩到「对象销毁后 id 被复用」，
        # 重建后可能读到上一张表的旧缓存，导致该重绘时判成没变。
        if getattr(frame, "_shown_rows", None) == display:
            return  # 内容未变：不 destroy、不重建
        frame._shown_rows = display

        for c in frame.winfo_children():
            c.destroy()
        for idx, (d, cells) in enumerate(zip(rows, display)):
            is_self = d.get("who", self.self_name) == self.self_name
            if is_self:
                bg = SELF_ROW_BG if idx % 2 == 0 else SELF_ROW_BG_ALT
            else:
                bg = PANEL if idx % 2 == 0 else PANEL_SOFT
            row = tk.Frame(frame, bg=bg)
            row.pack(fill="x")
            for i, ((text, w), val) in enumerate(zip(cols_def, cells)):
                row.columnconfigure(i, minsize=w)
                if text == "效率":
                    fg = DANGER if d["eff"] < 0 else ACCENT  # 只用一种强调色标出关键指标
                else:
                    fg = MUTED if i == 0 else TEXT
                lbl = tk.Label(
                    row, text=str(val), bg=bg, fg=fg,
                    font=(FONT_NUM, 14), anchor="center", pady=6,
                )
                lbl.grid(row=0, column=i, sticky="ew")
                self._make_selectable(lbl)
            tk.Frame(frame, bg=LINE, height=1).pack(fill="x")
        frame.update_idletasks()
        self._sync_stats_scrollregion(canvas)

    def _sync_stats_scrollregion(self, canvas):
        """统计表滚动区域至少覆盖可视高度，杜绝内容不足一屏时滚出空白。

        canvas 固定 10 行可视高度，但 bbox("all") 只到内容实际高度（如 2 行
        仅 72px）。若直接把它当 scrollregion，Tk 会把可滚动范围扩展到一屏，
        多出来的部分全是空白；用户往上拉滚动条就会看到数据贴底、上方空白。
        内容不足一屏时把 scrollregion 撑满可视高度并复位到顶部；内容超过
        一屏则保留正常滚动，且重建后不打断用户当前的阅读位置。
        """
        bbox = canvas.bbox("all")
        if not bbox:
            return
        x0, y0, x1, y1 = bbox
        # canvas 用 pack(fill="x") 不压缩高度，配置高度即真实可视高度；
        # 用配置值而非 winfo_height() 可避开窗口未映射时的 1px 失真。
        visible_h = int(float(canvas.cget("height")))
        canvas.configure(scrollregion=(x0, y0, x1, max(y1, y0 + visible_h)))
        if (y1 - y0) <= visible_h:
            canvas.yview_moveto(0)

    # ---------- 区块渲染：每日 / 每月统计（含表头筛选 + 表头排序） ----------
    # 表头列名 → 行字典排序键；日期/月份已是 YYYY-MM-DD / YYYY-MM 文本，字典序即时间序；
    # 总耗时用数值 sec（秒），避免按 "2时3分" 这样的展示串字典序排序出错
    _STATS_SORT_KEYS = {
        "日期": "date", "月份": "date", "玩家": "who",
        "场次": "count", "积分": "points", "总耗时": "sec", "效率": "eff",
    }

    def _apply_stats_sort(self, kind, rows):
        """按当前排序状态排序；state=0 或不排则返回原顺序（保持库的 DESC 自然序）。"""
        col = self.day_sort_col if kind == "day" else self.month_sort_col
        state = self.day_sort_state if kind == "day" else self.month_sort_state
        if not col or not state:
            return rows
        key = self._STATS_SORT_KEYS.get(col)
        if key is None:
            return rows
        return sorted(rows, key=lambda d: d.get(key, ""), reverse=(state == 2))

    def _on_stats_sort(self, kind, col):
        """每日/每月统计表头三态循环：第一下从大到小（降序 ▼）→ 从小到大（升序 ▲）→ 恢复原始顺序；换列同样从降序开始。"""
        if getattr(self, "_closed", False):
            return
        col_attr = f"{kind}_sort_col"
        state_attr = f"{kind}_sort_state"
        cur_col = getattr(self, col_attr)
        cur_state = getattr(self, state_attr)
        if cur_col == col:
            # 降序(2) → 升序(1) → 无(0) → 降序(2) 循环（三态）
            cur_state = (cur_state - 1) % 3
        else:
            cur_col, cur_state = col, 2  # 第一下 / 换列：从大到小（降序）
        if cur_state == 0:
            cur_col = None
        setattr(self, col_attr, cur_col)
        setattr(self, state_attr, cur_state)
        self._update_stats_headings(kind)
        if kind == "day":
            self._render_days()
        else:
            self._render_months()

    def _update_stats_headings(self, kind):
        """每日/每月统计表头排序标记 + 提示条（与近期战绩同款三态）。"""
        labels = getattr(self, f"{kind}_head_labels", {})
        col = getattr(self, f"{kind}_sort_col")
        state = getattr(self, f"{kind}_sort_state")
        for name, lbl in labels.items():
            mark = ""
            if name == col and state:
                mark = " ▲" if state == 1 else " ▼"
            try:
                lbl.config(text=name + mark)
            except tk.TclError:
                pass
        hint = getattr(self, f"{kind}_sort_hint", None)
        if hint is not None:
            if col and state:
                arrow = "▲" if state == 1 else "▼"
                hint.configure(text=f"排序：{col} {arrow}", style="SortActive.TLabel")
            else:
                hint.configure(text="点击可排序", style="Chip.TLabel")

    # ---------- 「谁」筛选（统计 / 战绩共用） ----------
    def _who_filtered(self, rows, key):
        who = self.who_selected.get(key, self.self_name)
        if who in ("", ALL_PEOPLE):
            return list(rows)
        return [r for r in rows if r.get("who", self.self_name) == who]

    def _on_who_changed(self, key):
        """玩家筛选变更：值与当前生效值相同则不重绘（避免重复选择时闪一下）。"""
        if getattr(self, "_closed", False):
            return
        var = self._who_vars.get(key)
        new_who = var.get() if var is not None else self.self_name
        if self.who_selected.get(key) == new_who:
            return
        self.who_selected[key] = new_who
        if key == "stats_day":
            self._render_days()
        elif key == "stats_month":
            self._render_months()
        elif key == "recent":
            self.apply_filter()
        else:
            self._render_best()

    def _update_who_options(self):
        """导入新成员后刷新四个「谁」下拉，失效的选择回落到自己。"""
        values = (ALL_PEOPLE,) + tuple(p["name"] for p in self.identities)
        for key, var in self._who_vars.items():
            who = self.who_selected.get(key, self.self_name)
            if who not in values:
                who = self.self_name if self.self_name in values else ALL_PEOPLE
            self.who_selected[key] = who
            var.set(who)
            combo = getattr(self, "_who_combos", {}).get(key)
            if combo is not None:
                combo["values"] = values

    def _filtered_days(self):
        f = getattr(self, "_day_filter", ALL_DATES)
        rows = self.days if not f or f == ALL_DATES else [
            d for d in self.days if d["date"].startswith(f)
        ]
        return self._who_filtered(rows, "stats_day")

    def _filtered_months(self):
        f = getattr(self, "_month_filter", ALL_DATES)
        rows = self.months if not f or f == ALL_DATES else [
            m for m in self.months if m["date"].startswith(f)
        ]
        return self._who_filtered(rows, "stats_month")

    def _update_stats_filter_candidates(self, kind, prefixes):
        """刷新筛选下拉候选：每日取年月、每月取年，去重排序后回填（不动当前输入）。"""
        cands = sorted(set(prefixes))
        setattr(self, f"_{kind}_filter_cands", cands)
        combo = getattr(self, f"{kind}_filter_combo", None)
        if combo is None:
            return
        cur = combo.get().strip() or ALL_DATES
        if not cur or cur == ALL_DATES:
            combo["values"] = [ALL_DATES] + cands
        else:
            combo["values"] = [ALL_DATES] + [c for c in cands if c.startswith(cur)]

    def _render_days(self):
        self._update_stats_filter_candidates("day", [d["date"][:7] for d in self.days])
        rows = self._apply_stats_sort("day", self._filtered_days())
        self._render_stats_rows(
            self.day_rows_frame, self.day_cols_def, rows, self.day_canvas
        )
        self._update_stats_headings("day")

    def _render_months(self):
        self._update_stats_filter_candidates("month", [m["date"][:4] for m in self.months])
        rows = self._apply_stats_sort("month", self._filtered_months())
        self._render_stats_rows(
            self.month_rows_frame, self.month_cols_def, rows, self.month_canvas
        )
        self._update_stats_headings("month")

    def _on_stats_filter_changed(self, kind):
        """从下拉点选或回车确认后应用筛选：更新生效值并重渲染对应统计表。

        值与上一轮相同则不重绘：重复选同一个日期前缀时重建整表只会让人看到
        表格闪一下（无感知刷新 R010）。
        """
        if getattr(self, "_closed", False):
            return
        combo = getattr(self, f"{kind}_filter_combo", None)
        text = combo.get().strip() if combo is not None else ALL_DATES
        text = text or ALL_DATES
        if getattr(self, f"_{kind}_filter") == text:
            return
        setattr(self, f"_{kind}_filter", text)
        if kind == "day":
            self._render_days()
        else:
            self._render_months()

    def _on_stats_filter_typing(self, kind):
        """打字阶段即时应用前缀筛选，并按输入收窄候选下拉（不抢输入、不影响表格滚动）。"""
        self._on_stats_filter_changed(kind)
        combo = getattr(self, f"{kind}_filter_combo", None)
        if combo is None:
            return
        text = combo.get().strip()
        all_cands = getattr(self, f"_{kind}_filter_cands", [])
        if not text or text == ALL_DATES:
            combo["values"] = [ALL_DATES] + all_cands
        else:
            combo["values"] = [ALL_DATES] + [c for c in all_cands if c.startswith(text)]

    # ---------- 区块渲染：概览卡片（排行榜/赛季/会员/总场次） ----------
    def _render_cards(self, force=False):
        """多人概览矩阵：每人一行，六个关键值同屏可见，数据未变不重绘。

        副行：成员格显示个人等级（勇士 + 会员），排名格显示周年庆签到积分；
        今日未签到补一句黄字提醒，已签到则显示「今日 N 分」（今日翻的是道具时
        显示道具名），颜色换成绿色。勇士等级主行右侧上下两行显示
        「今日获得 xx / 昨日获得 xx」。
        """
        sig = tuple(
            (uid, p.get("rank"), p.get("seasonLevel"), p.get("seasonNeed"),
             p.get("memberLevel"), p.get("memberNeed"), p.get("memberExpire"),
             p.get("memberClaimedToday"), p.get("memberTodayPoint"),
             p.get("memberCheckinPending"),
             p.get("totalLevel"), p.get("pendingPoint"),
             p.get("checkinPoints"), p.get("checkinToday"), p.get("checkinTodayText"),
             p.get("checkinFull"),
             p.get("matchCount"), p.get("winCount"),
             self.today_points.get(uid), self.yesterday_points.get(uid),
             self.today_tasks.get(uid), self.yesterday_tasks.get(uid))
            for uid, p in self.profiles.items()
        )
        if not force and sig == self._card_signature:
            return
        self._card_signature = sig
        EMPTY = " "
        for i, person in enumerate(self.identities):
            if i >= len(self._card_slots):
                break
            p = self.profiles.get(person["uid"], {})
            cells = self._card_slots[i]
            # 0 成员 + 个人等级（勇士 + 会员）+ 主行右侧未加点黄字提示
            cells[0][0].config(text=person["name"] + ("（自己）" if person["is_self"] else ""))
            total = p.get("totalLevel")
            cells[0][1].config(text=f"等级 {total}" if total is not None else EMPTY)
            cells[0][2].config(text=p.get("pendingPoint") or EMPTY)
            # 1 排名 + 周年庆签到积分（未签到黄字提醒 / 已签到显示今日所获）
            cells[1][0].config(text=f"{p.get('rank', '-')} 名")
            pts = p.get("checkinPoints")
            if pts is None:
                cells[1][1].config(text=EMPTY)
                cells[1][2].config(text="", style="CardWarn.TLabel")
            else:
                cells[1][1].config(text=f"签到积分 {pts:,}")
                if p.get("checkinToday") is False:
                    # 本期已翻满 28 天：不是待办，改灰字「签到已满」不抢眼
                    if p.get("checkinFull"):
                        cells[1][2].config(text="签到已满", style="CardIdle.TLabel")
                    else:
                        cells[1][2].config(text="今日未签到", style="CardWarn.TLabel")
                else:
                    today = p.get("checkinTodayText")
                    cells[1][2].config(
                        text=f"今日 {today}" if today else "",
                        style="CardDone.TLabel",
                    )
            # 2 勇士等级 + 距下一级（缺口数值单独放大强调）+ 右侧上下两行获得积分
            uid = person["uid"]
            today_pts = self.today_points.get(uid)
            yesterday_pts = self.yesterday_points.get(uid)
            today_text = (
                f"今日获得 {today_pts:,}" if today_pts is not None else EMPTY
            )
            yesterday_text = (
                f"昨日获得 {yesterday_pts:,}" if yesterday_pts is not None else EMPTY
            )
            # 每日任务次数：今日已做完灰字，未做完「还差 x 次」红色放大；昨日只灰字报次数
            today_cnt = self.today_tasks.get(uid)
            yday_cnt = self.yesterday_tasks.get(uid)
            if today_cnt is None:
                task_text, task_style, remain_text, remain_style = (
                    EMPTY, "CardSub.TLabel", EMPTY, "CardAlert.TLabel")
            else:
                n, remain, done = daily_task_progress(today_cnt)
                task_text = f"任务 {n} 次"
                if done:
                    task_style = "CardIdle.TLabel"
                    remain_text = "还差 0 次"
                    remain_style = "CardIdle.TLabel"
                else:
                    task_style = "CardSub.TLabel"
                    remain_text = f"还差 {remain} 次"
                    remain_style = "CardAlert.TLabel"
            if yday_cnt is None:
                yday_task_text = EMPTY
            else:
                yday_task_text = f"任务 {int(yday_cnt)} 次"
            if p.get("seasonLevel") is not None:
                # 等级后带成员名：方便只截这一小格也能看出是谁的等级
                cells[2][0].config(
                    text=f"{p['seasonLevel']} 级 ({person['name']})")
                need = p.get("seasonNeed")
                if need is None:
                    cells[2][1].config(text=EMPTY)
                    cells[2][2].config(text="")
                else:
                    cells[2][1].config(text=f"距 {p['seasonLevel'] + 1} 级还差")
                    # 4 位以上不写千分位逗号，大字号下数字更紧凑（domain.fmt_gap）
                    cells[2][2].config(text=fmt_gap(need))
            else:
                cells[2][0].config(text="— 级")
                cells[2][1].config(text=EMPTY)
                cells[2][2].config(text="")
            cells[2][3].config(text=today_text)
            cells[2][4].config(text=task_text, style=task_style)
            cells[2][5].config(text=remain_text, style=remain_style)
            cells[2][6].config(text=yesterday_text)
            cells[2][7].config(text=yday_task_text)
            # 3 会员等级 + 距下一级（同款放大）+ 主行右侧「有效期至 YYYY-MM-DD」
            expire = p.get("memberExpire")
            expire_text = (
                "会员未开通" if expire == ""
                else (f"有效期至 {expire}" if expire else EMPTY)
            )
            if p.get("memberLevel") is not None:
                cells[3][0].config(text=f"{p['memberLevel']} 级")
                need = p.get("memberNeed")
                if need is None:
                    cells[3][1].config(text=EMPTY)
                    cells[3][2].config(text="")
                else:
                    cells[3][1].config(text=f"距 {p['memberLevel'] + 1} 级还差")
                    cells[3][2].config(text=fmt_gap(need))
                cells[3][3].config(text=expire_text)
                # 会员每日积分：已领显示绿色「今日100分」，有效会员未领提示黄字「会员未签到」
                if p.get("memberClaimedToday"):
                    member_reward = member_checkin_text(p.get("memberTodayPoint"))
                    cells[3][4].config(
                        text=member_reward or EMPTY,
                        style="CardDone.TLabel",
                    )
                elif p.get("memberCheckinPending"):
                    cells[3][4].config(text="会员未签到", style="CardWarn.TLabel")
                else:
                    cells[3][4].config(text=EMPTY, style="CardDone.TLabel")
            else:
                cells[3][0].config(text="— 级")
                cells[3][1].config(text=EMPTY)
                cells[3][2].config(text="")
                cells[3][3].config(text=expire_text)
                cells[3][4].config(text=EMPTY, style="CardDone.TLabel")
            # 4 总场次 / 5 胜率
            count = p.get("matchCount")
            cells[4][0].config(text=f"{count:,}" if count else "—")
            cells[4][1].config(text=EMPTY)
            if count and p.get("winCount") is not None:
                cells[5][0].config(text=f"{p['winCount'] / count * 100:.1f}%")
            else:
                cells[5][0].config(text="—")
            cells[5][1].config(text=EMPTY)

    def render(self, data):
        """整页渲染入口（测试 / 兜底 / 手动全量刷新用）。

        内部逐接口复用 _on_data_* / _apply_recent_data 的独立比对+更新逻辑，
        与并行刷新路径行为一致：某接口失败则保留上一轮已成功的该区块内容。
        """
        self.lbl_updated.config(text=f"更新于 {data['updatedAt']}")
        # 接口失败保持静默：不写入状态栏、状态灯不转红；失败接口按 failed 集合
        # 跳过对应区块，保留上一轮已成功的旧内容（详见 R034）。

        # 逐接口独立比对、独立更新：失败接口跳过该区块，保留上一轮已成功内容
        failed = set(data.get("failed", []))
        p = data["profile"]
        if "排行榜" not in failed:
            self._on_data_ranking(p)
        if "会员/赛季资料" not in failed:
            self._on_data_info(p)
        if "近期战绩" not in failed:
            self._apply_recent_data(
                data["rows"], data["days"], data.get("avgDurationSec") or 0
            )

        # 勇士目标等级仅在为空时自动预填一次（依赖会员/赛季经验）
        if not self.war_target.get().strip():
            self.war_target.insert(
                0,
                str(level_from_exp(
                    self.profile.get("seasonPointTotal") or 0, WARRIOR_STEP, WARRIOR_BASE) + 10),
            )
        self.left_canvas.configure(scrollregion=self.left_canvas.bbox("all"))

    def _update_headings(self):
        """表头排序标记：当前排序列显示方向箭头 ▲/▼（醒目且随点击切换），
        并在表头提示条同步高亮当前排序；未排序时提示可点击排序。"""
        for col, text in self.tree_headers.items():
            mark = ""
            if col == self.sort_col and self.sort_state:
                mark = " ▲" if self.sort_state == 1 else " ▼"
            self.tree.heading(col, text=text + mark)
        # 表头提示条：随排序状态变化，醒目高亮当前排序；未排序时仅作可点击提示
        if self.sort_col and self.sort_state:
            arrow = "▲" if self.sort_state == 1 else "▼"
            self.lbl_sort_hint.configure(
                text=f"排序：{self.tree_headers[self.sort_col]} {arrow}",
                style="SortActive.TLabel",
            )
        else:
            self.lbl_sort_hint.configure(text="点击可排序", style="Chip.TLabel")

    def _on_sort(self, col):
        """点击表头三态循环：升序 → 降序 → 恢复原始顺序；换列从升序开始。"""
        if self.sort_col == col:
            self.sort_state = (self.sort_state + 1) % 3
        else:
            self.sort_col, self.sort_state = col, 1
        if self.sort_state == 0:
            self.sort_col = None
        self._update_headings()
        self.apply_filter()

    # ================= 通用表格填充（近期 / 最佳 共用） =================
    @staticmethod
    def _row_display_values(r, rank=0):
        """展示 10 列：时间 / 排名 / 玩家 / 难度 / 组队 / 英雄 / 时长 / 勇士积分 / 杀/死/助 / 效率。

        rank 是「当前排序下」的行号（1 起）：排序一变就重新编号，所以编号在
        填充时算，不能存进行数据里（存了就跟着行跑、排序后不会重排）。
        效率 = 扣掉每日任务奖励后的勇士积分 / 小时（无则显示 '-'）。
        组队列按助攻反推（域层 is_party，口径见 R073）。
        """
        hero = r["hero"] + ("  [觉醒]" if r["awaken"] else "") + ("  [掉线]" if r["disconnected"] else "")
        eff = r.get("eff")
        if eff is None:
            sec = int(r.get("durationSec") or 0)
            eff = (r.get("battlePoints", 0) - r.get("taskBonus", 0)) / (sec / 3600) if sec else None
        eff_text = f"{round(eff)}" if eff is not None else "-"
        return (
            r["time"], str(rank), r.get("who", ""), r["difficulty"],
            "组队" if r.get("party") else "单人", hero,
            r["durationText"],
            f"+{r['battlePoints']}",
            f"{r['kills']}/{r['deaths']}/{r['assists']}",
            eff_text,
        )

    def _fill_tree(self, tree, rows, sort_col, sort_state):
        """清空并按排序键（若有）重排后填充；保存 iid→row 供右键筛选。

        排名列在排序之后按顺序编号（1、2、3…），任何一次重新排序 / 重新筛选
        都会从 1 重新开始，与用户在表头点的排序保持一致。

        内容完全一致时直接返回、不动控件：这是无感知刷新的底线（R010），否则
        每次点「重置查询」或重复选同一个筛选值，表格都会 destroy 再重建，
        视觉上就是闪一下。比对用最终要显示的单元格值（含排名与排序标记），
        所以只改排序方向、只换热筛选等任何真实变化都不会被误判成「没变」。
        """
        if sort_col and sort_state and sort_col in SORT_KEYS:
            rows = sorted(rows, key=SORT_KEYS[sort_col], reverse=sort_state == 2)
        display = [self._row_display_values(r, rank=i + 1) for i, r in enumerate(rows)]
        key = "best" if tree is getattr(self, "best_tree", None) else "recent"
        if self._tree_shown.get(key) == display:
            return  # 内容未变：不删除、不重建，界面一动不动
        self._tree_shown[key] = display
        view = tree.yview()
        tree.delete(*tree.get_children())
        self._tree_rows[key] = {}
        for r, values in zip(rows, display):
            idx = len(self._tree_rows[key])
            is_self = (r.get("who") == self.self_name
                       or (r.get("uid") is not None and r.get("uid") == getattr(self, "uid", None)))
            pref = "self_" if is_self else ""
            iid = tree.insert(
                "", "end", values=values,
                tags=(f"{pref}{'even' if idx % 2 else 'odd'}",),
            )
            self._tree_rows[key][iid] = r
        if view and view != (0.0, 1.0) and tree.get_children():
            tree.yview_moveto(view[0])

    # ---------- 右键「筛选此英雄」与重置 ----------
    def _show_tree_menu(self, event, key):
        tree = self.best_tree if key == "best" else self.tree
        iid = tree.identify_row(event.y)
        row = self._tree_rows.get(key, {}).get(iid)
        if row is None:
            return
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=TEXT,
                       activebackground=ACCENT_SOFT, activeforeground=ACCENT,
                       bd=0, font=(FONT_UI, 10))
        menu.add_command(label=f"筛选此英雄：{row['hero']}",
                         command=lambda h=row["hero"], k=key: self._filter_hero_from_menu(k, h))
        menu.add_command(label="重置查询", command=self._reset_query)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _filter_hero_from_menu(self, key, hero):
        var, combo, hint, rerender = (
            (self.best_hero_filter_var, self.best_hero_filter, self.lbl_best_hero_hint, self._render_best)
            if key == "best" else
            (self.hero_filter_var, self.hero_filter, self.lbl_hero_hint, self.apply_filter)
        )
        self.hero_selected[key] = hero
        self._hero_set_text(combo, var, hero)
        combo["values"] = [self.ALL_HEROES] + list(self.heroes_list)
        self._update_hero_hint(key, hint)
        rerender()

    def _reset_query(self):
        """一键清空英雄 / 成员 / 日期 / 难度筛选，恢复默认值。

        必须「先判断是否真的变了、再决定重绘」：无感知刷新（R010）要求界面在
        没有实际变化时一动不动。这里以前无条件重建四个区块，于是点「重置查询」
        时哪怕筛选值本来就是默认值，每日统计的整表也会被 destroy 再重建，
        视觉上就是前几行「闪一下」。
        """
        changed = {"hero": False, "who": False, "date": False, "best_diff": False,
                   "rec_party": False, "party": False}
        for key, var, combo, hint, _ in self._hero_pairs():
            if self.hero_selected.get(key) != self.ALL_HEROES:
                changed["hero"] = True
            self.hero_selected[key] = self.ALL_HEROES
            self._hero_set_text(combo, var, self.ALL_HEROES)
            combo["values"] = [self.ALL_HEROES] + list(self.heroes_list)
            self._update_hero_hint(key, hint)
        for key in ("stats_day", "stats_month", "recent", "best"):
            if self.who_selected.get(key) != self.self_name:
                changed["who"] = True
            self.who_selected[key] = self.self_name
            var = self._who_vars.get(key)
            if var is not None:
                var.set(self.self_name)
        if self._day_filter != ALL_DATES or self._month_filter != ALL_DATES:
            changed["date"] = True
        self._day_filter = ALL_DATES
        self._month_filter = ALL_DATES
        self.day_filter_var.set(ALL_DATES)
        self.month_filter_var.set(ALL_DATES)
        # 近期战绩的难度筛选一并复位；最佳战绩有自己默认 N8 的口径，不改也不重绘
        rec_diff = getattr(self, "rec_diff_var", None)
        if rec_diff is not None:
            if rec_diff.get() != RECENT_ALL_DIFF:
                changed["best_diff"] = True
            rec_diff.set(RECENT_ALL_DIFF)
        # 组队筛选两个 tab 都复位到「全部场次」（默认值，不影响最佳战绩的 N8 口径）
        for attr, chg in (("rec_party_var", "rec_party"), ("best_party_var", "party")):
            var = getattr(self, attr, None)
            if var is None:
                continue
            if var.get() != PARTY_ALL:
                changed[chg] = True
            var.set(PARTY_ALL)
        if changed["date"] or changed["who"]:
            self._render_days()
            self._render_months()
        if changed["who"] or changed["hero"] or changed["best_diff"] or changed["rec_party"]:
            self.apply_filter()
        if changed["who"] or changed["hero"] or changed["party"]:
            self._render_best()

    # ================= 英雄两阶段筛选（近期 / 最佳 共用） =================
    # 语义：输入框里的文本只是「搜索下拉候选用的关键字」，真正生效的筛选值
    # 只来自用户从下拉里选中的那一项，存在 self.hero_selected["recent"/"best"]。
    # 因此打字阶段不动表格，排序 / 难度切换 / 自动刷新也不会被半输入的词误筛。
    ALL_HEROES = "全部英雄"

    def _hero_options(self, typed):
        """按输入文本收窄下拉候选；首项恒为「全部英雄」以便随时清除筛选。"""
        q = (typed or "").strip().lower()
        if q and q != self.ALL_HEROES.lower():
            return [self.ALL_HEROES] + [h for h in self.heroes_list if q in h.lower()]
        return [self.ALL_HEROES] + list(self.heroes_list)

    def _hero_pairs(self):
        """两个 tab 的 (key, var, combobox, 提示标签, 重渲染回调)。"""
        return (
            ("recent", self.hero_filter_var, self.hero_filter,
             self.lbl_hero_hint, self.apply_filter),
            ("best", self.best_hero_filter_var, self.best_hero_filter,
             self.lbl_best_hero_hint, self._render_best),
        )

    def _update_hero_hint(self, key, hint):
        """提示条显示当前真正生效的英雄；仅打字阶段保持不变。"""
        sel = self.hero_selected.get(key, self.ALL_HEROES)
        if sel == self.ALL_HEROES:
            hint.configure(text="全部英雄", style="Chip.TLabel")
        else:
            hint.configure(text=f"筛选：{sel}", style="SortActive.TLabel")

    def _hero_combo(self, key):
        return self.hero_filter if key == "recent" else self.best_hero_filter

    def _hero_set_text(self, combo, var, value):
        """程序内部写输入框：抑制 trace，避免被误判为用户输入而收窄候选/弹下拉。"""
        guard = getattr(self, "_hero_trace_guard", False)
        self._hero_trace_guard = True
        try:
            combo.set(value)
            var.set(value)
        finally:
            self._hero_trace_guard = guard

    def _on_hero_var_changed(self, key, *_):
        """文本变化 → 收窄候选。中文输入法合成结束不派发 <KeyRelease>，
        只有 textvariable 的 write trace 能可靠捕获；粘贴 / 键盘同样覆盖。
        只改候选，绝不碰生效值与表格。
        """
        if getattr(self, "_hero_trace_guard", False):
            return
        combo = self._hero_combo(key)
        try:
            combo["values"] = self._hero_options(self._hero_var(key).get())
        except tk.TclError:
            return
        self._schedule_hero_popdown(key, combo)

    def _on_recent_hero_var_changed(self, *_):
        self._on_hero_var_changed("recent")

    def _on_best_hero_var_changed(self, *_):
        self._on_hero_var_changed("best")

    def _post_hero_popdown(self, combo):
        """展开下拉但绝不改编辑框文本：ttk 的 <Down> 会用候选项覆盖文本，
        中文输入法刚提交的字正是这样被冲成「全部英雄」的。
        """
        try:
            if combo.winfo_ismapped() and not getattr(self, "_closed", False):
                combo.tk.call("ttk::combobox::Post", str(combo))
        except tk.TclError:
            pass

    def _schedule_hero_popdown(self, key, combo):
        """输入停止 450ms 且文本是英雄名/前缀才展开下拉：不抢在中文输入法
        拼音组字的候选窗口前面，也把连续打字的多次 trace 合并成一次。
        """
        jobs = self._hero_popdown_jobs
        old = jobs.get(key)
        if old:
            try:
                combo.after_cancel(old)
            except tk.TclError:
                pass

        def post():
            jobs[key] = None
            try:
                text = combo.get().strip()
            except tk.TclError:
                return
            if not text or text == self.ALL_HEROES:
                return
            if not any(text.lower() in h.lower() for h in self.heroes_list):
                return
            self._post_hero_popdown(combo)

        try:
            jobs[key] = combo.after(450, post)
        except tk.TclError:
            jobs[key] = None

    def _refresh_hero_options(self):
        """数据变化时刷新全量英雄、同步两个下拉候选。
        已选英雄消失则回落「全部英雄」；仍在输入的中文前缀保留，不把字冲掉。
        """
        self.heroes_list = sorted({r["hero"] for r in self.rows})
        full = [self.ALL_HEROES] + list(self.heroes_list)
        for key, var, combo, hint, _ in self._hero_pairs():
            sel = self.hero_selected.get(key, self.ALL_HEROES)
            if sel != self.ALL_HEROES and sel not in self.heroes_list:
                sel = self.ALL_HEROES
                self.hero_selected[key] = sel
            cur = combo.get().strip()
            keeps_typing = bool(cur) and cur != sel and any(
                cur.lower() in h.lower() for h in self.heroes_list
            )
            if keeps_typing:
                combo["values"] = self._hero_options(cur)
            else:
                self._hero_set_text(combo, var, sel)
                combo["values"] = full
            self._update_hero_hint(key, hint)

    def _on_hero_typing(self, combo, event=None):
        """按键兜底：只同步候选；展开下拉由 trace 统一延迟调度。

        绝不再 event_generate("<Down>")：ttk 的 Down 会用候选项覆盖编辑框文本。
        """
        try:
            combo["values"] = self._hero_options(combo.get())
        except tk.TclError:
            pass

    def _on_recent_hero_typing(self, event=None):
        self._on_hero_typing(self.hero_filter, event)

    def _on_best_hero_typing(self, event=None):
        self._on_hero_typing(self.best_hero_filter, event)

    def _on_hero_selected(self, key, var, combo, hint, rerender, event=None):
        """从下拉点选 → 该英雄成为生效筛选：还原完整候选、更新提示、重渲染。"""
        chosen = combo.get().strip() or self.ALL_HEROES
        self._hero_set_text(combo, var, chosen)
        self.hero_selected[key] = chosen
        # 选中即收起延迟展开任务，别在 300ms 后又把下拉弹出来
        job = self._hero_popdown_jobs.get(key)
        if job:
            try:
                combo.after_cancel(job)
            except tk.TclError:
                pass
            self._hero_popdown_jobs[key] = None
        combo["values"] = [self.ALL_HEROES] + list(self.heroes_list)
        self._update_hero_hint(key, hint)
        rerender()

    def _on_recent_hero_selected(self, event=None):
        self._on_hero_selected("recent", self.hero_filter_var, self.hero_filter,
                               self.lbl_hero_hint, self.apply_filter, event)

    def _on_best_hero_selected(self, event=None):
        self._on_hero_selected("best", self.best_hero_filter_var, self.best_hero_filter,
                               self.lbl_best_hero_hint, self._render_best, event)

    def _hero_confirm(self, key, combo, hint, rerender, event=None):
        """回车确认：把输入解析成「已选中」的英雄，是两阶段的第二条生效路径。

        优先级：空 / 全部英雄 → 清除筛选；精确匹配 → 该英雄；唯一子串匹配 →
        自动补全并生效；多个匹配 → 不改表、保留下拉等用户点选；无匹配 → 复位
        成上一次已生效值。这样打「影」回车即可选中唯一的「影魔」。
        """
        typed = combo.get().strip()
        if not typed or typed == self.ALL_HEROES:
            chosen = self.ALL_HEROES
        elif typed in self.heroes_list:
            chosen = typed
        else:
            q = typed.lower()
            matches = [h for h in self.heroes_list if q in h.lower()]
            if len(matches) == 1:
                chosen = matches[0]
            elif matches:
                return  # 多个候选：交给下拉点选，不擅自选错英雄
            else:
                return  # 无匹配：保留用户输入的文字，绝不改写输入框
        self._hero_set_text(combo, self._hero_var(key), chosen)
        self._on_hero_selected(key, self._hero_var(key), combo, hint, rerender, event)

    def _hero_var(self, key):
        return self.hero_filter_var if key == "recent" else self.best_hero_filter_var

    def _on_recent_hero_confirm(self, event=None):
        self._hero_confirm("recent", self.hero_filter, self.lbl_hero_hint,
                           self.apply_filter, event)

    def _on_best_hero_confirm(self, event=None):
        self._hero_confirm("best", self.best_hero_filter, self.lbl_best_hero_hint,
                           self._render_best, event)

    # <Return> 走延迟确认：中文输入法常用回车把候选词上屏，按键瞬间编辑框里
    # 还是空的，立即解析会把「上屏」误判成「清空」，把框写回「全部英雄」。
    def _on_hero_return(self, key, combo, hint, rerender, event=None):
        try:
            before = combo.get()
        except tk.TclError:
            return
        try:
            combo.after(120, lambda: self._hero_return_deferred(
                key, combo, hint, rerender, before))
        except tk.TclError:
            self._hero_return_deferred(key, combo, hint, rerender, before)

    def _hero_return_deferred(self, key, combo, hint, rerender, before):
        """延迟回调：文本在回车之后才变化（IME 上屏）或为空时一律不确认。"""
        if getattr(self, "_closed", False):
            return
        try:
            after = combo.get()
        except tk.TclError:
            return
        if not after.strip() or after != before:
            return  # 不动输入框、不动筛选，候选已由 trace 收窄
        self._hero_confirm(key, combo, hint, rerender)

    def _on_recent_hero_return(self, event=None):
        self._on_hero_return("recent", self.hero_filter, self.lbl_hero_hint,
                             self.apply_filter, event)

    def _on_best_hero_return(self, event=None):
        self._on_hero_return("best", self.best_hero_filter, self.lbl_best_hero_hint,
                             self._render_best, event)

    def _hero_blur(self, key, combo, event=None):
        """失焦：延迟复位，避免抢在 <<ComboboxSelected>> 之前把刚点中的值清掉。"""
        try:
            combo.after(150, lambda k=key, c=combo: self._hero_blur_deferred(k, c))
        except tk.TclError:
            self._hero_blur_deferred(key, combo)

    def _hero_blur_deferred(self, key, combo):
        """失焦后清掉未完成选中的半截搜索词，恢复成已生效值。"""
        if getattr(self, "_closed", False):
            return
        try:
            cur = combo.get().strip()
        except tk.TclError:
            return
        sel = self.hero_selected.get(key, self.ALL_HEROES)
        if cur == sel:
            return
        # 中文输入法打到一半的前缀（「兽」是「兽王」的子串）保留，别冲掉刚打的字
        if any(cur.lower() in h.lower() for h in self.heroes_list):
            return
        self._hero_set_text(combo, self._hero_var(key), sel)
        combo["values"] = [self.ALL_HEROES] + list(self.heroes_list)

    def _on_recent_hero_blur(self, event=None):
        self._hero_blur("recent", self.hero_filter, event)

    def _on_best_hero_blur(self, event=None):
        self._hero_blur("best", self.best_hero_filter, event)

    def _allowed_difficulties(self, var, strict_all=False):
        """难度下拉的值 → 允许的难度集合；选「全部(N6-N8)」时返回 None 表示不过滤。

        两页共用一个选项文案，但「全部」的语义按用途区分：
        - 近期战绩（默认参数）：全部 = 真·全部，N1~N5 与「自定义」的对局照常显示。
          它是流水明细，用 N6-N8 卡一道会把低难度对局静默吃掉，用户会以为丢数据。
        - 最佳战绩（strict_all=True）：全部 = N6/N7/N8 三档，因为它本来就是
          「每个难度各取用时最短一条」，低难度不在取数范围内。
        """
        value = var.get() if var is not None else ALL_DIFF
        if value == ALL_DIFF:
            return set(DIFF_LEVELS) if strict_all else None
        return {value}

    def _allowed_party(self, var):
        """组队下拉的值 → True/False 过滤条件；「全部场次」返回 None 表示不过滤。

        口径来自 domain.is_party（助攻 > 0 即组队），接口不返回房间人数，
        只能用行为分倍率的判定反推，详见 R073。
        """
        value = var.get() if var is not None else PARTY_ALL
        if value == "组队":
            return True
        if value == "单人":
            return False
        return None

    def apply_filter(self):
        """近期战绩：按「已选中」的英雄、成员、难度与组队筛选 + 三态排序。"""
        q = self.hero_selected.get("recent", self.ALL_HEROES)
        rows = self._who_filtered(self.rows, "recent")
        if q and q != self.ALL_HEROES:
            ql = q.lower()
            rows = [r for r in rows if ql in r["hero"].lower()]
        allowed = self._allowed_difficulties(getattr(self, "rec_diff_var", None))
        if allowed is not None:
            rows = [r for r in rows if r.get("difficulty") in allowed]
        party = self._allowed_party(getattr(self, "rec_party_var", None))
        if party is not None:
            rows = [r for r in rows if bool(r.get("party")) is party]
        self._fill_tree(self.tree, rows, self.sort_col, self.sort_state)
        self._update_headings()

    # ================= 最佳战绩：每英雄 × 每难度取用时最短一条 =================
    def _render_best(self):
        """全量数据（self.rows）里，每个英雄在 n6/n7/n8 各取用时最短（durationSec 最小）的一条。

        难度筛选（默认 N8）决定展示哪一难度；「全部(N6-N8)」则每个英雄列三行。
        觉醒 / 非觉醒是同一英雄（hero 字段已不含觉醒），按 hero 聚合即可。
        """
        allowed = self._allowed_difficulties(self.best_diff_var, strict_all=True)
        # 与近期战绩同款两阶段筛选：只认「已选中」的英雄，忽略正在输入的搜索词
        hero = self.hero_selected.get("best", self.ALL_HEROES)
        hero_q = hero.lower() if hero != self.ALL_HEROES else ""
        party = self._allowed_party(getattr(self, "best_party_var", None))
        best = {}
        for r in self._who_filtered(self.rows, "best"):
            d = r["difficulty"]
            if d not in allowed:
                continue
            if hero_q and hero_q not in r["hero"].lower():
                continue
            if party is not None and bool(r.get("party")) is not party:
                continue
            # 不同成员各自的「最佳」互不覆盖
            key = (r.get("uid", self.uid), r["hero"], d)
            cur = best.get(key)
            if cur is None or r["durationSec"] < cur["durationSec"]:
                best[key] = r
        rows = sorted(best.values(), key=lambda r: (r.get("who", ""), r["hero"], r["difficulty"]))
        self._fill_tree(self.best_tree, rows, self.best_sort_col, self.best_sort_state)
        self._update_best_headings()

    def _update_best_headings(self):
        """最佳战绩表头排序标记 + 提示条同步（与近期战绩同款三态逻辑）。"""
        for col, text in self.best_tree_headers.items():
            mark = ""
            if col == self.best_sort_col and self.best_sort_state:
                mark = " ▲" if self.best_sort_state == 1 else " ▼"
            self.best_tree.heading(col, text=text + mark)
        if self.best_sort_col and self.best_sort_state:
            arrow = "▲" if self.best_sort_state == 1 else "▼"
            self.lbl_best_sort_hint.configure(
                text=f"排序：{self.best_tree_headers[self.best_sort_col]} {arrow}",
                style="SortActive.TLabel",
            )
        else:
            self.lbl_best_sort_hint.configure(text="点击可排序", style="Chip.TLabel")

    def _on_best_sort(self, col):
        """最佳战绩表头三态循环排序。"""
        if self.best_sort_col == col:
            self.best_sort_state = (self.best_sort_state + 1) % 3
        else:
            self.best_sort_col, self.best_sort_state = col, 1
        if self.best_sort_state == 0:
            self.best_sort_col = None
        self._update_best_headings()
        self._render_best()
