"""App Mixin：主窗口骨架、顶栏、表格与版本徽章的构建。"""

import tkinter as tk
from tkinter import ttk
import storage
from .config import PREF_THEME
from . import theme as _theme
from .identity import ALL_DATES, ALL_PEOPLE
from .theme import ACCENT, ACCENT_HOVER, ACCENT_SOFT, BG, BORDER_STRONG, BTN_HOVER, BTN_PRESSED, DANGER, FAINT, FONT_NUM, FONT_UI, FULL, LINE, MUTED, PANEL, PANEL_SOFT, S1, S2, S3, S4, S5, SUCCESS, TEXT, WARN, _divider


# 战绩表里「排名 / 玩家 / 难度 / 组队」四列统一宽度：内容都短（1~2 位数字、2~4 字
# 名字、N6~N8、单人/组队）。64px 的算法：表头 9 号 bold「排名」24px + 表头 padding
# 8px + 排序箭头 ▲ 约 10px ≈ 42px；数据 10 号 4 字名「归海碧空」52px + 内边距 8px = 60px。
SHORT_COL_WIDTH = 64
# 这几列关掉 stretch：Treeview 默认把多余宽度按比例摊给所有列，不关的话
# 上面设的 64px 会被撑到 80+，「窄一些」就落不了地；其余长内容列照常拉伸。
SHORT_COLS = ("rank", "who", "difficulty", "party")
# 四大区域（上1 顶栏 / 上2 概览 / 左列 / 右列）外框统一 2px 实线：
# 用独立 BORDER_STRONG token，比 1px 内部分隔线 LINE 更深更明显，且两套主题随切随换。
OUTER_BORDER_W = 2

# 战绩表筛选口径：近期与最佳共用同一套选项与文案，只是默认值不同。
# 「全部难度」放最后一项：前三个是具体难度，选完再回到全部更顺手。
ALL_DIFF = "全部(N6-N8)"
DIFF_CHOICES = ("N8", "N7", "N6", ALL_DIFF)
DIFF_LEVELS = ("N6", "N7", "N8")
# 近期战绩是流水明细：默认看全部难度，否则容易误以为少了战绩
RECENT_ALL_DIFF = ALL_DIFF

# 组队筛选：接口不返回房间人数，用助攻反推（domain.is_party，口径见 R073）
PARTY_ALL = "全部场次"
PARTY_CHOICES = ("组队", "单人", PARTY_ALL)


class UIBuildMixin:

    def _apply_ttk_styles(self):
        """按当前主题 token 配置全部 ttk 样式；切换主题时重复调用即可即时换肤。"""
        style = ttk.Style()
        style.theme_use("clam")
        # 表面：三层亮度建立层级，越靠上越亮；区块之间只用 1px 细线分隔
        style.configure("Dark.TFrame", background=BG)
        style.configure("Card.TFrame", background=PANEL, relief="flat")
        style.configure("Soft.TFrame", background=PANEL)
        style.configure("Day.TFrame", background=PANEL_SOFT)
        # 排版：标题 / 正文 / 辅助 三级，指标数值单独一级，不用大图标堆砌
        style.configure("TLabel", background=BG, foreground=TEXT, font=(FONT_UI, 10))
        style.configure("Head.TLabel", background=BG, foreground=TEXT, font=(FONT_UI, 16, "bold"))
        style.configure("Subhead.TLabel", background=BG, foreground=TEXT, font=(FONT_UI, 12, "bold"))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(FONT_UI, 9))
        style.configure("Faint.TLabel", background=BG, foreground=FAINT, font=(FONT_UI, 9))
        style.configure("Error.TLabel", background=BG, foreground=DANGER, font=(FONT_UI, 9))
        # 刷新成功小字：低饱和绿，与失败红成对，同样只用小字不抢主按钮
        style.configure("Success.TLabel", background=BG, foreground=SUCCESS, font=(FONT_UI, 9))
        style.configure("Chip.TLabel", background=PANEL_SOFT, foreground=MUTED,
                        font=(FONT_UI, 9), padding=(7, 3))
        # 排序提示：未排序=中性灰提示；排序中=强调色高亮，随点击切换、醒目
        style.configure("SortActive.TLabel", background=ACCENT_SOFT, foreground=ACCENT,
                        font=(FONT_UI, 9, "bold"), padding=(7, 3))
        style.configure("CardLabel.TLabel", background=PANEL, foreground=MUTED, font=(FONT_UI, 9))
        style.configure("CardValue.TLabel", background=PANEL, foreground=TEXT, font=(FONT_UI, 24, "bold"))
        style.configure("CardSub.TLabel", background=PANEL, foreground=MUTED, font=(FONT_UI, 9))
        # 概览卡「距下一级还差」后的缺口数值：整卡最强的数字焦点。
        # 字号从 14 提到 18、颜色用满级金黄 FULL（比 ACCENT 更亮、更适合深色小字），
        # 与旁边 9 号灰字形成 2 倍级差，扫一眼就能抓到还差多少。
        style.configure("CardSubNum.TLabel", background=PANEL, foreground=FULL,
                        font=(FONT_NUM, 18, "bold"))
        # 未签到提醒：琥珀色加粗小字，比副行灰字醒目但不用报错红（不是故障）；
        # 深色沿用原琥珀 ACCENT，浅色用独立 WARN，避免警告跟着主按钮变蓝。
        style.configure("CardWarn.TLabel", background=PANEL, foreground=WARN,
                        font=(FONT_UI, 9, "bold"))
        # 今日已签到：同字号绿色，与「今日未签到」黄字成对，一眼区分完成/待办
        style.configure("CardDone.TLabel", background=PANEL, foreground=SUCCESS,
                        font=(FONT_UI, 9, "bold"))
        # 签到已满（本期 28 天翻完）：灰字不抢眼，不再当成待办
        style.configure("CardIdle.TLabel", background=PANEL, foreground=FAINT,
                        font=(FONT_UI, 9))
        # 每日任务未做完的任务次数：红色加粗放大一号，比灰字醒目；做完切回 CardSub 同款灰字
        style.configure("CardAlert.TLabel", background=PANEL, foreground=DANGER,
                        font=(FONT_UI, 11, "bold"))
        style.configure("Section.TLabel", background=BG, foreground=MUTED, font=(FONT_UI, 10, "bold"))
        style.configure("DayHead.TLabel", background=PANEL_SOFT, foreground=MUTED, font=(FONT_UI, 9, "bold"))
        style.configure("DayCell.TLabel", background=PANEL, foreground=TEXT, font=(FONT_NUM, 11))
        style.configure("DayCellNeg.TLabel", background=PANEL, foreground=DANGER, font=(FONT_NUM, 11))
        style.configure("TEntry", fieldbackground=PANEL_SOFT, foreground=TEXT,
                        insertbackground=ACCENT, borderwidth=1, padding=(6, 4),
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        style.configure("Update.TButton", padding=(12, 5))
        style.configure(
            "Update.Horizontal.TProgressbar", background=ACCENT, troughcolor=PANEL_SOFT,
            bordercolor=PANEL_SOFT, lightcolor=ACCENT, darkcolor=ACCENT,
        )
        # 按钮层级：Filled(Primary) > Ghost > Text；次要操作一律不加实心底
        style.configure("TButton", background=PANEL_SOFT, foreground=TEXT,
                        borderwidth=0, padding=(14, 6), font=(FONT_UI, 10))
        style.configure("Primary.TButton", background=ACCENT, foreground=BG,
                        borderwidth=0, padding=(18, 7), font=(FONT_UI, 10, "bold"))
        style.configure("Ghost.TButton", background=BG, foreground=MUTED,
                        borderwidth=1, relief="solid", bordercolor=LINE,
                        padding=(12, 6), font=(FONT_UI, 10))
        # clam 默认把 TButton 的 active 背景映射成近白色 #eeebe7，而界面文字是
        # 浅色 TEXT；只 configure 改不掉状态映射，悬停就会白底白字。这里把
        # active / pressed / disabled 的背景与前景成对覆盖，保证任何状态都可读。
        btn_bg = [("disabled", PANEL_SOFT), ("pressed", BTN_PRESSED), ("active", BTN_HOVER)]
        btn_fg = [("disabled", FAINT), ("pressed", TEXT), ("active", TEXT)]
        for btn_style in ("TButton", "Update.TButton", "Ghost.TButton"):
            style.map(
                btn_style,
                background=btn_bg,
                foreground=btn_fg,
                bordercolor=[("active", LINE)],
                lightcolor=[("active", BTN_HOVER), ("pressed", BTN_PRESSED)],
                darkcolor=[("active", BTN_HOVER), ("pressed", BTN_PRESSED)],
            )
        style.map(
            "Primary.TButton",
            background=[("disabled", PANEL_SOFT), ("pressed", BTN_PRESSED), ("active", ACCENT_HOVER)],
            foreground=[("disabled", FAINT), ("pressed", BG), ("active", BG)],
        )
        # 左侧两个面板与卡片同底色，避免「卡片套卡片」的廉价层次
        style.configure("Soft.TLabel", background=PANEL, foreground=TEXT, font=(FONT_UI, 10))
        style.configure("SoftMuted.TLabel", background=PANEL, foreground=MUTED, font=(FONT_UI, 9))
        style.configure("SoftHead.TLabel", background=PANEL, foreground=TEXT, font=(FONT_UI, 11, "bold"))
        style.configure("SoftValue.TLabel", background=PANEL, foreground=ACCENT, font=(FONT_UI, 11, "bold"))
        style.configure("SoftResult.TLabel", background=PANEL, foreground=TEXT, font=(FONT_UI, 11, "bold"))
        for orient in ("Vertical", "Horizontal"):
            style.configure(
                f"Dark.{orient}.TScrollbar", background=LINE, troughcolor=BG,
                bordercolor=BG, lightcolor=LINE, darkcolor=LINE,
                arrowcolor=MUTED, relief="flat", arrowsize=8,
            )
            # clam 的 TScrollbar 在 active/disabled 下继承近白 #eeebe7/#dcdad5，
            # 即使 configure 改了 background 也会被状态映射盖回去。
            style.map(
                f"Dark.{orient}.TScrollbar",
                background=[("disabled", LINE), ("pressed", BTN_HOVER), ("active", BTN_HOVER)],
                lightcolor=[("disabled", LINE), ("pressed", LINE), ("active", LINE)],
                darkcolor=[("disabled", LINE), ("pressed", LINE), ("active", LINE)],
                arrowcolor=[("disabled", FAINT), ("active", TEXT)],
            )
        style.map(
            "TEntry",
            fieldbackground=[("disabled", PANEL), ("readonly", PANEL)],
            foreground=[("disabled", FAINT)],
            bordercolor=[("focus", ACCENT), ("hover", LINE)],
            lightcolor=[("focus", ACCENT), ("hover", LINE), ("disabled", PANEL_SOFT)],
            darkcolor=[("focus", ACCENT), ("hover", LINE), ("disabled", PANEL_SOFT)],
        )
        # 下拉框：深色面 + 浅色字；只读态（难度筛选）同样浅字，避免白底白字
        style.configure(
            "TCombobox", fieldbackground=PANEL_SOFT, background=PANEL_SOFT,
            foreground=TEXT, arrowcolor=MUTED, borderwidth=1, padding=(6, 4),
            bordercolor=LINE, lightcolor=PANEL_SOFT, darkcolor=PANEL_SOFT,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("focus", PANEL_SOFT), ("readonly", PANEL_SOFT)],
            foreground=[("readonly", TEXT), ("disabled", FAINT)],
            bordercolor=[("focus", ACCENT), ("hover", LINE)],
            lightcolor=[("focus", PANEL_SOFT), ("readonly", PANEL_SOFT), ("disabled", PANEL_SOFT)],
            darkcolor=[("focus", PANEL_SOFT), ("readonly", PANEL_SOFT), ("disabled", PANEL_SOFT)],
        )

        # 每日 / 每月统计 tab：clam 的 Notebooks 默认浅底且 tab 边框用浅灰
        # #cfcdc8（深色界面里像一条白线），选中/悬停与边框色必须成对覆盖（R025）。
        style.configure(
            "TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 0),
            bordercolor=BG, lightcolor=BG, darkcolor=BG,
        )
        style.configure(
            "TNotebook.Tab", background=PANEL_SOFT, foreground=MUTED,
            padding=(S4, S2), borderwidth=0, relief="flat",
            bordercolor=PANEL_SOFT, lightcolor=PANEL_SOFT, darkcolor=PANEL_SOFT,
            font=(FONT_UI, 10),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", PANEL), ("active", BTN_HOVER), ("disabled", PANEL_SOFT)],
            foreground=[("selected", ACCENT), ("active", TEXT), ("disabled", FAINT)],
            bordercolor=[("selected", PANEL), ("active", PANEL), ("disabled", PANEL_SOFT)],
            lightcolor=[("selected", PANEL), ("active", PANEL), ("disabled", PANEL_SOFT)],
            darkcolor=[("selected", PANEL), ("active", PANEL), ("disabled", PANEL_SOFT)],
        )

        # 先配置好两种表格样式，再创建控件
        self._style_tree(None, big=False)
        self._style_tree(None, big=True)

    def _build_ui(self):
        self._apply_ttk_styles()

        # ---------- 应用头：左侧品牌与同步时间，右侧操作按主/次分层 ----------
        # 外框属于四大区域之一：2px BORDER_STRONG 实线包住整条顶栏
        self.top_outer = tk.Frame(
            self.root, bg=BORDER_STRONG, padx=OUTER_BORDER_W, pady=OUTER_BORDER_W
        )
        self.top_outer.pack(fill="x", padx=S5, pady=(S4, S3))
        top = ttk.Frame(self.top_outer, style="Dark.TFrame", padding=(S3, S2))
        top.pack(fill="x")
        tk.Frame(top, bg=ACCENT, width=3, height=38).pack(side="left", padx=(0, S3))
        brand = ttk.Frame(top, style="Dark.TFrame")
        brand.pack(side="left")
        ttk.Label(brand, text="10v10AI 数据面板", style="Head.TLabel").pack(anchor="w")
        meta = ttk.Frame(brand, style="Dark.TFrame")
        meta.pack(anchor="w", pady=(2, 0))
        self.lbl_updated = ttk.Label(meta, text="", style="Muted.TLabel")
        self.lbl_updated.pack(side="left")
        ttk.Label(meta, text="  ·  个人战绩实时同步", style="Faint.TLabel").pack(side="left")
        # 先 pack 的靠右：更新日志在最右上角，旁边是版本徽章（当前版本 +
        # 服务器最新版本常驻可见，有新版才亮红点，由用户手动点开更新）。
        self.btn_changelog = ttk.Button(
            top, text="更新日志", style="Ghost.TButton", command=self._show_changelog
        )
        self.btn_changelog.pack(side="right")
        # 主题切换：黑灰（原深色）/ 白板（浅色），即时换肤并落 SQLite，重启沿用
        self.btn_theme = ttk.Button(
            top, text=self._theme_button_text(), style="Ghost.TButton",
            width=11, command=self._toggle_theme,
        )
        self.btn_theme.pack(side="right", padx=(0, S2))
        # 版本检查失败时出现的「重试检查」按钮：固定在徽章右侧，平时隐藏不占位
        # （外层 frame 始终占位在一处，仅内部按钮显隐，避免顶栏跳动或 pack 重排错位）。
        self._version_check_frame = ttk.Frame(top, style="Dark.TFrame")
        self._version_check_frame.pack(side="right", padx=(0, S2))
        self.btn_version_check = ttk.Button(
            self._version_check_frame, text="重试检查", style="Ghost.TButton",
            command=self._on_manual_version_check,
        )
        self.btn_version_check.pack_forget()  # 默认隐藏，_set_version_badge 在失败时显示
        self._build_version_badge(top)
        # 「同步」入口：点开非模态窗口执行全量历史对局同步
        self.btn_sync = ttk.Button(
            top, text="同步", style="Ghost.TButton", command=self._show_sync_window
        )
        self.btn_sync.pack(side="right", padx=(0, S2))
        # 三人最新加点：非模态窗口，读取各成员 info 快照并排展示
        self.btn_properties = ttk.Button(
            top, text="加点对比", style="Ghost.TButton",
            command=self._show_property_window,
        )
        self.btn_properties.pack(side="right", padx=(0, S2))
        # 手动刷新按钮 + 自动刷新开关：按钮在上，小字勾选行在按钮左下方（左对齐），
        # 默认不勾（autoRefresh=0）；勾上才由 RefreshController 每 5 秒续跑一轮。
        # 按钮固定 width，避免「刷新」↔「◐ 刷新中」切换时顶栏宽度跳动（R026）。
        refresh_box = ttk.Frame(top, style="Dark.TFrame")
        refresh_box.pack(side="right", padx=(0, S4))
        self.btn_refresh = ttk.Button(
            refresh_box, text="刷新", style="Primary.TButton", width=10,
            command=self.refresh,
        )
        self.btn_refresh.pack(anchor="e")
        # 刷新结果小字：常驻占位（空串用空格保高度），手动刷新时依次显示
        # 「刷新中…」→「刷新完成 HH:MM」/「刷新失败」，3 秒后自动清空。
        # 固定 width + 右对齐，避免文字长短变化把顶栏撑宽（R026 同口径）。
        self.lbl_refresh_state = ttk.Label(
            refresh_box, text=" ", style="Muted.TLabel", width=18, anchor="e",
        )
        self.lbl_refresh_state.pack(anchor="e", pady=(S1, 0))
        auto_row = ttk.Frame(refresh_box, style="Dark.TFrame")
        auto_row.pack(anchor="w", pady=(S1, 0))
        self.auto_chk = tk.Checkbutton(
            auto_row,
            text="自动刷新",
            variable=self.auto_var,
            command=self._on_auto_toggle,
            bg=BG,
            fg=MUTED,
            selectcolor=ACCENT_SOFT,
            activebackground=BG,
            activeforeground=ACCENT,
            bd=0,
            highlightthickness=0,
            font=(FONT_UI, 9),
        )
        self.auto_chk.pack(side="left")
        # 自动签到开关：默认勾选（开启），取消后只记录签到状态、不再自动签到；
        # 勾选/取消即时写库，重启沿用上次选择。
        self.auto_checkin_chk = tk.Checkbutton(
            auto_row,
            text="自动签到",
            variable=self.auto_checkin_var,
            command=self._on_auto_checkin_toggle,
            bg=BG,
            fg=MUTED,
            selectcolor=ACCENT_SOFT,
            activebackground=BG,
            activeforeground=ACCENT,
            bd=0,
            highlightthickness=0,
            font=(FONT_UI, 9),
        )
        self.auto_checkin_chk.pack(side="left", padx=(S2, 0))
        _divider(self.root)  # 应用头与内容之间的通栏细线

        # 概览指标：多人横排矩阵（一人一行），排名 / 勇士 / 会员 / 总场次 / 胜率
        # 六个值同屏可见。骨架在启动时按身份数建好，数据到位只改文字不重建。
        self.cards_frame = tk.Frame(
            self.root, bg=PANEL,
            highlightbackground=BORDER_STRONG, highlightcolor=BORDER_STRONG,
            highlightthickness=OUTER_BORDER_W,
        )
        self.cards_frame.pack(fill="x", padx=S5, pady=(S3, S3))
        # 排名列放「签到积分」副行 + 未签到黄字提示，比其它列宽一些；
        # 会员等级列主行右侧带「有效期至 YYYY-MM-DD」，需要更宽。
        self.cards_widths = (130, 215, 205, 240, 120, 120)
        self.cards_headers = ("成员", "排名", "勇士等级", "会员等级", "总场次", "胜率")
        # 表头与所有数据行必须直接挂在 cards_frame 同一个 grid 上共享列宽，
        # 不能再套一层独立 head Frame——head 自己按 minsize 分列，一旦数据行
        # 内容把某列撑宽，表头与数据就会整体错位（R065）。
        for i, w in enumerate(self.cards_widths):
            self.cards_frame.columnconfigure(i, minsize=w, weight=1 if i in (2, 3) else 0)
        # 用 Label 内边距代替 grid 外边距，让 PANEL_SOFT 表头通栏无缝隙，
        # 文字左起点与数据格（grid padx=S3）保持一致。
        for i, text in enumerate(self.cards_headers):
            tk.Label(self.cards_frame, text=text, bg=PANEL_SOFT, fg=MUTED,
                     font=(FONT_UI, 9, "bold"), anchor="w",
                     padx=S3, pady=S1).grid(row=0, column=i, sticky="ew")
        self._build_overview_rows()

        # 状态栏先占底部，再让主体填满剩余空间，避免内容过高把状态栏挤出窗口
        status_bar = ttk.Frame(self.root, style="Dark.TFrame")
        status_bar.pack(side="bottom", fill="x", padx=S5, pady=(S2, S3))
        self.status_dot = tk.Label(status_bar, text="●", bg=BG, fg=FAINT, font=(FONT_UI, 8), bd=0)
        self.status_dot.pack(side="left", padx=(0, S2))
        self.lbl_status = ttk.Label(status_bar, text="正在加载...", style="Muted.TLabel")
        self.lbl_status.pack(side="left")

        # 主体：左（每日统计 / 会员表 / 勇士表）/ 右战绩
        body = ttk.Frame(self.root, style="Dark.TFrame")
        body.pack(fill="both", expand=True, padx=S5, pady=(0, S3))
        body.columnconfigure(0, minsize=540)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # 左列外框（四大区域之一）：包住统计区 + 会员预测 + 勇士计算整列
        self.left_border = tk.Frame(
            body, bg=BORDER_STRONG, padx=OUTER_BORDER_W, pady=OUTER_BORDER_W
        )
        self.left_border.grid(row=0, column=0, sticky="nsew")
        # 左列整体可滚动，新增面板不会把窗口撑爆
        left_outer = ttk.Frame(self.left_border, style="Dark.TFrame")
        left_outer.pack(fill="both", expand=True)
        self.left_canvas = tk.Canvas(left_outer, bg=BG, highlightthickness=0, width=524)
        left_sb = ttk.Scrollbar(
            left_outer, orient="vertical", command=self.left_canvas.yview, style="Dark.Vertical.TScrollbar"
        )
        self.left_canvas.configure(yscrollcommand=left_sb.set)
        left_sb.pack(side="right", fill="y", padx=(S2, 0))
        self.left_canvas.pack(side="left", fill="both", expand=True)
        left = ttk.Frame(self.left_canvas, style="Dark.TFrame")
        self._left_win = self.left_canvas.create_window((0, 0), window=left, anchor="nw")
        left.bind("<Configure>", lambda e: self.left_canvas.configure(scrollregion=self.left_canvas.bbox("all")))
        self.left_canvas.bind("<Configure>", lambda e: self.left_canvas.itemconfig(self._left_win, width=e.width))
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)

        # ---------- 统计区：每日 / 每月两个 tab，固定预留 10 行高度 + 内部滚动 ----------
        DAY_VISIBLE_ROWS = 10
        DAY_ROW_H = 34
        self.day_cols_def = (("日期", 104), ("玩家", 92), ("场次", 52), ("积分", 76), ("总耗时", 76), ("效率", 74))
        self.month_cols_def = (("月份", 104), ("玩家", 92), ("场次", 52), ("积分", 76), ("总耗时", 76), ("效率", 74))
        # 会员等级预测表：竖向排列（一列一项），表头固定三列
        self.mem_cols_def = (("等级", 80), ("达成日期", 150), ("所需天数", 120))
        self.stats_nb = ttk.Notebook(left)
        self.stats_nb.pack(fill="x", pady=(0, S2))
        day_tab = ttk.Frame(self.stats_nb, style="Dark.TFrame")
        month_tab = ttk.Frame(self.stats_nb, style="Dark.TFrame")
        self.stats_nb.add(day_tab, text="每日统计")
        self.stats_nb.add(month_tab, text="每月统计")

        day_head = ttk.Frame(day_tab, style="Dark.TFrame")
        day_head.pack(fill="x", pady=(0, S2))
        ttk.Label(day_head, text="按游戏日汇总 · 全部历史", style="Faint.TLabel").pack(side="left")
        # 提示条保留对象但不显示：用户要求去掉「点击可排序」字样，排序功能仍在表头
        self.day_sort_hint = ttk.Label(day_head, text="点击可排序", style="Chip.TLabel")
        # 谁的筛选（默认自己）
        self._build_who_filter(day_head, "stats_day")
        # 每日统计表头筛选：按日期前缀过滤（默认「全部」即展示全部历史）
        self.day_filter_combo = ttk.Combobox(
            day_head, textvariable=self.day_filter_var, state="normal", width=10,
            values=(ALL_DATES,),
        )
        self.day_filter_combo.pack(side="right")
        self.day_filter_combo.bind("<<ComboboxSelected>>", lambda e: self._on_stats_filter_changed("day"))
        self.day_filter_combo.bind("<KeyRelease>", lambda e: self._on_stats_filter_typing("day"))

        month_head = ttk.Frame(month_tab, style="Dark.TFrame")
        month_head.pack(fill="x", pady=(0, S2))
        ttk.Label(month_head, text="按自然月汇总 · 全部历史", style="Faint.TLabel").pack(side="left")
        # 提示条保留对象但不显示：排序仍可点表头
        self.month_sort_hint = ttk.Label(month_head, text="点击可排序", style="Chip.TLabel")
        self._build_who_filter(month_head, "stats_month")
        # 每月统计表头筛选：按月份/年前缀过滤（默认「全部」即展示全部历史）
        self.month_filter_combo = ttk.Combobox(
            month_head, textvariable=self.month_filter_var, state="normal", width=10,
            values=(ALL_DATES,),
        )
        self.month_filter_combo.pack(side="right")
        self.month_filter_combo.bind("<<ComboboxSelected>>", lambda e: self._on_stats_filter_changed("month"))
        self.month_filter_combo.bind("<KeyRelease>", lambda e: self._on_stats_filter_typing("month"))

        def build_stats_table(parent, cols_def, kind):
            wrap = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
            wrap.pack(fill="x")
            head_row = ttk.Frame(wrap, style="Day.TFrame")
            head_row.pack(fill="x")
            labels = {}
            for i, (text, w) in enumerate(cols_def):
                head_row.columnconfigure(i, minsize=w)
                lbl = tk.Label(
                    head_row, text=text, bg=PANEL_SOFT, fg=MUTED,
                    font=(FONT_UI, 11, "bold"), anchor="center", pady=6,
                    cursor="hand2",
                )
                lbl.grid(row=0, column=i, sticky="ew")
                # 表头点击三态循环排序（升序 → 降序 → 恢复原始顺序）；换列从升序开始
                lbl.bind("<Button-1>", lambda e, c=text: self._on_stats_sort(kind, c))
                labels[text] = lbl
            setattr(self, f"{kind}_head_labels", labels)
            _divider(wrap)
            # 固定 10 行可视高度：数据从 0 到 25 天都不改变区块高度，避免整页跳动
            canvas = tk.Canvas(
                wrap, bg=PANEL, highlightthickness=0,
                height=DAY_VISIBLE_ROWS * DAY_ROW_H,
            )
            sb = ttk.Scrollbar(
                wrap, orient="vertical", command=canvas.yview,
                style="Dark.Vertical.TScrollbar",
            )
            canvas.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            canvas.pack(side="left", fill="x", expand=True)
            rows_frame = tk.Frame(canvas, bg=PANEL)
            win_id = canvas.create_window((0, 0), window=rows_frame, anchor="nw")
            # scrollregion 必须至少覆盖可视高度：只有 2 行数据时若仍按 bbox 原样
            # 设置，Tk 会把滚动范围撑到一屏并允许滚出大片空白（R058）。
            rows_frame.bind(
                "<Configure>",
                lambda e, c=canvas: self._sync_stats_scrollregion(c),
            )
            canvas.bind(
                "<Configure>",
                lambda e, c=canvas, w=win_id: c.itemconfig(w, width=e.width),
            )
            return canvas, rows_frame

        self.day_canvas, self.day_rows_frame = build_stats_table(day_tab, self.day_cols_def, "day")
        self.month_canvas, self.month_rows_frame = build_stats_table(month_tab, self.month_cols_def, "month")

        # ---------- 会员表：未来 100 级达成日期（一行 2 个，可折叠下拉 + 内部滚动） ----------
        mem_outer = tk.Frame(left, bg=LINE, padx=1, pady=1)
        mem_outer.pack(fill="x", pady=(S3, 0))
        mem_box = ttk.Frame(mem_outer, style="Soft.TFrame", padding=(S4, S2))
        mem_box.pack(fill="x")
        mem_head = ttk.Frame(mem_box, style="Soft.TFrame")
        mem_head.pack(fill="x")
        tk.Frame(mem_head, bg=ACCENT, width=3, height=18).pack(side="left", padx=(0, S2))
        self.mem_toggle = tk.Button(
            mem_head,
            text="会员等级预测（未来 100 级）  ▲",
            command=self._toggle_member,
            bg=PANEL,
            fg=TEXT,
            activebackground=PANEL_SOFT,
            activeforeground=ACCENT,
            font=(FONT_UI, 11, "bold"),
            bd=0,
            relief="flat",
            anchor="w",
            cursor="hand2",
        )
        self.mem_toggle.pack(side="left")
        ttk.Label(mem_head, text="每日", style="SoftMuted.TLabel").pack(side="left", padx=(S3, S2))
        self.mem_daily = ttk.Entry(mem_head, width=6, justify="center")
        self.mem_daily.insert(0, "100")
        self.mem_daily.pack(side="left")
        self.mem_daily.bind("<KeyRelease>", lambda e: self._render_member_table())
        ttk.Label(mem_head, text="经验", style="SoftMuted.TLabel").pack(side="left", padx=(S1, 0))

        self.mem_summary = ttk.Label(mem_box, text="", style="SoftMuted.TLabel", wraplength=420)
        self.mem_summary.pack(anchor="w", pady=(S2, 0))

        self.mem_body = ttk.Frame(mem_box, style="Soft.TFrame")
        self.mem_body.pack(fill="x", pady=(S2, 0), after=self.mem_summary)
        # 会员等级预测表头（不随内容滚动，常驻可见）：等级 / 达成日期 / 所需天数
        mem_head_row = tk.Frame(self.mem_body, bg=PANEL_SOFT)
        mem_head_row.pack(fill="x")
        for i, (text, w) in enumerate(self.mem_cols_def):
            mem_head_row.columnconfigure(i, minsize=w, weight=1)
            tk.Label(
                mem_head_row, text=text, bg=PANEL_SOFT, fg=MUTED,
                font=(FONT_UI, 11, "bold"), anchor="center", pady=6,
            ).grid(row=0, column=i, sticky="ew")
        tk.Frame(self.mem_body, bg=LINE, height=1).pack(fill="x")
        # 竖向排列的内容区：固定约 7 行可视高度，其余内部滚动
        self.mem_canvas = tk.Canvas(self.mem_body, bg=PANEL, highlightthickness=0, height=168)
        mem_sb = ttk.Scrollbar(
            self.mem_body, orient="vertical", command=self.mem_canvas.yview, style="Dark.Vertical.TScrollbar"
        )
        self.mem_canvas.configure(yscrollcommand=mem_sb.set)
        mem_sb.pack(side="right", fill="y")
        self.mem_canvas.pack(side="left", fill="x", expand=True)
        self.mem_list = ttk.Frame(self.mem_canvas, style="Soft.TFrame")
        self._mem_win = self.mem_canvas.create_window((0, 0), window=self.mem_list, anchor="nw")
        self.mem_list.bind("<Configure>", lambda e: self.mem_canvas.configure(scrollregion=self.mem_canvas.bbox("all")))
        self.mem_canvas.bind("<Configure>", lambda e: self.mem_canvas.itemconfig(self._mem_win, width=e.width))

        # ---------- 勇士表：升级所需局数 / 小时 / 天数 ----------
        war_outer = tk.Frame(left, bg=LINE, padx=1, pady=1)
        war_outer.pack(fill="x", pady=(S2, 0))
        war_box = ttk.Frame(war_outer, style="Soft.TFrame", padding=(S4, S2))
        war_box.pack(fill="x")
        war_head = ttk.Frame(war_box, style="Soft.TFrame")
        war_head.pack(fill="x")
        tk.Frame(war_head, bg=ACCENT, width=3, height=18).pack(side="left", padx=(0, S2))
        ttk.Label(war_head, text="勇士等级计算（1000 起每级 +100）",
                  style="SoftHead.TLabel").pack(side="left")
        self.self_var = tk.IntVar(value=1)
        self.self_chk = tk.Checkbutton(
            war_head,
            text="是否是自己",
            variable=self.self_var,
            command=self._on_self_toggle,
            bg=PANEL,
            fg=TEXT,
            selectcolor=ACCENT_SOFT,
            activebackground=PANEL,
            activeforeground=ACCENT,
            bd=0,
            highlightthickness=0,
            font=(FONT_UI, 9),
        )
        self.self_chk.pack(side="right")
        self.war_info = ttk.Label(war_box, text="", style="SoftMuted.TLabel", wraplength=420)
        self.war_info.pack(anchor="w", pady=(S2, S2))

        # 四个输入 2×2 排布：比四行更紧凑，结果区能更早进入视野
        grid = ttk.Frame(war_box, style="Soft.TFrame")
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="warcell")
        grid.columnconfigure(1, weight=1, uniform="warcell")
        entries = {}
        for idx, (label, default) in enumerate((
            ("起始等级", ""), ("升至等级", ""),
            ("平均每把积分", "105"), ("一天打多少把", "10"),
        )):
            cell = ttk.Frame(grid, style="Soft.TFrame")
            cell.grid(row=idx // 2, column=idx % 2, sticky="w", pady=S1)
            # 标签固定宽度 + 右对齐：不同字数（起始等级 4 字 / 平均每把积分 6 字）
            # 都占同样宽度，输入框左缘严格对齐，两列竖线成一条直线。
            ttk.Label(
                cell, text=label, style="SoftMuted.TLabel", width=12, anchor="e"
            ).pack(side="left")
            e = ttk.Entry(cell, width=8, justify="center")
            e.pack(side="left", padx=(S2, 0))
            if default:
                e.insert(0, default)
            e.bind("<KeyRelease>", lambda ev: self._render_warrior())
            entries[label] = e
        self.war_start = entries["起始等级"]
        self.war_target = entries["升至等级"]
        self.war_avg = entries["平均每把积分"]
        self.war_games = entries["一天打多少把"]

        tk.Frame(war_box, bg=LINE, height=1).pack(fill="x", pady=(S3, S2))
        self.war_res1 = ttk.Label(war_box, text="—", style="SoftValue.TLabel", wraplength=420)
        self.war_res1.pack(anchor="w", pady=(0, S1))
        self.war_res2 = ttk.Label(war_box, text="—", style="SoftResult.TLabel", wraplength=420)
        self.war_res2.pack(anchor="w", pady=(0, S1))
        self.war_hint = ttk.Label(war_box, text="", style="SoftMuted.TLabel", wraplength=420)
        self.war_hint.pack(anchor="w", pady=(S1, 0))

        # 右侧外框（四大区域之一）：包住近期战绩 / 最佳战绩两个 tab
        self.right_border = tk.Frame(
            body, bg=BORDER_STRONG, padx=OUTER_BORDER_W, pady=OUTER_BORDER_W
        )
        self.right_border.grid(row=0, column=1, sticky="nsew", padx=(S4, 0))
        right = ttk.Frame(self.right_border, style="Dark.TFrame")
        right.pack(fill="both", expand=True)
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        # 玩家列紧跟时间列；排名列紧跟在时间之后，按当前排序从 1 重新编号
        # 排名 / 难度 / 玩家 三列内容都短（1~2 位数字、N6~N8、2~4 字名字），
        # 统一收窄成同一宽度，把空间让给时间、英雄、积分等长内容列。
        cols = ("time", "rank", "who", "difficulty", "party", "hero", "duration", "bp", "kda", "eff")
        headers = (
            ("time", "时间", 136),
            ("rank", "排名", SHORT_COL_WIDTH),
            ("who", "玩家", SHORT_COL_WIDTH),
            ("difficulty", "难度", SHORT_COL_WIDTH),
            ("party", "组队", SHORT_COL_WIDTH),
            ("hero", "英雄", 96),
            ("duration", "时长", 52),
            ("bp", "勇士积分", 68),
            ("kda", "杀/死/助", 86),
            ("eff", "效率", 64),
        )

        self.rec_nb = ttk.Notebook(right, style="TNotebook")
        self.rec_nb.grid(row=0, column=0, sticky="nsew")

        # ---------- 近期战绩 tab ----------
        rec_tab = ttk.Frame(self.rec_nb, style="Dark.TFrame")
        self.rec_nb.add(rec_tab, text="近期战绩")
        rec_tab.rowconfigure(1, weight=1)
        rec_tab.columnconfigure(0, weight=1)

        rec_bar = ttk.Frame(rec_tab, style="Dark.TFrame")
        rec_bar.grid(row=0, column=0, sticky="ew", pady=(0, S2))
        ttk.Label(rec_bar, text="近期战绩", style="Subhead.TLabel").pack(side="left")
        # 提示条保留对象但不显示：表头文案区只留「点击可排序」时太乱
        self.lbl_sort_hint = ttk.Label(rec_bar, text="点击可排序", style="Chip.TLabel")
        # 当前「已选中并生效」的英雄：仅打字时它不变，选中后才高亮
        self.lbl_hero_hint = ttk.Label(rec_bar, text="全部英雄", style="Chip.TLabel")
        # 筛选控件都用 side="right" 从右往左排，pack 顺序与视觉顺序相反。
        # 目标视觉顺序（与最佳战绩同一套）：重置查询 | 全部英雄 | 全部玩家 | 难度 | 组队场次，
        # 即组队在最右、难度第三个、重置查询站在所有下拉框左侧。
        # 组队筛选：默认「全部场次」，其余选项按助攻反推（domain.is_party）
        self.rec_party_var = tk.StringVar(value=PARTY_ALL)
        self.rec_party = ttk.Combobox(
            rec_bar, textvariable=self.rec_party_var, state="readonly", width=10,
            values=PARTY_CHOICES,
        )
        self.rec_party.pack(side="right", padx=(0, S2))
        self.rec_party.bind("<<ComboboxSelected>>", lambda e: self.apply_filter())
        # 难度筛选：不加「难度」文字标签，选项本身已自解释
        self.rec_diff_var = tk.StringVar(value=RECENT_ALL_DIFF)
        self.rec_diff = ttk.Combobox(
            rec_bar, textvariable=self.rec_diff_var, state="readonly", width=14,
            values=DIFF_CHOICES,
        )
        self.rec_diff.pack(side="right", padx=(0, S2))
        self.rec_diff.bind("<<ComboboxSelected>>", lambda e: self.apply_filter())
        self._build_who_filter(rec_bar, "recent")
        # 英雄筛选两阶段：输入只收窄下拉候选，从下拉选中后才筛表（觉醒/非觉醒同一英雄）
        self.hero_filter_var = tk.StringVar(value="全部英雄")
        self.hero_filter = ttk.Combobox(
            rec_bar, textvariable=self.hero_filter_var, state="normal", width=16,
            values=("全部英雄",),
        )
        self.hero_filter.pack(side="right", padx=(0, S2))
        # 候选收窄以 textvariable trace 为主驱动：中文输入法 / 粘贴 / 键盘都覆盖
        self.hero_filter_var.trace_add("write", self._on_recent_hero_var_changed)
        self.hero_filter.bind("<<ComboboxSelected>>", self._on_recent_hero_selected)
        self.hero_filter.bind("<KeyRelease>", self._on_recent_hero_typing)
        # 回车延迟确认（避开输入法上屏）；失焦时只清无意义的半截搜索词
        self.hero_filter.bind("<Return>", self._on_recent_hero_return)
        self.hero_filter.bind("<FocusOut>", self._on_recent_hero_blur)
        # 重置查询放在下拉框前面（最左）
        ttk.Button(rec_bar, text="重置查询", style="Ghost.TButton",
                   command=self._reset_query).pack(side="right", padx=(0, S2))

        tree_wrap = tk.Frame(rec_tab, bg=LINE, padx=1, pady=1)
        tree_wrap.grid(row=1, column=0, sticky="nsew")
        tree_inner = tk.Frame(tree_wrap, bg=PANEL)
        tree_inner.pack(fill="both", expand=True)
        tree_inner.columnconfigure(0, weight=1)
        tree_inner.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(tree_inner, columns=cols, show="headings", height=30)
        self.tree_headers = {col: text for col, text, _ in headers}
        for col, text, w in headers:
            # 表头点击三态循环：升序 → 降序 → 恢复；排名列是派生编号，不参与排序
            if col == "rank":
                self.tree.heading(col, text=text)
            else:
                self.tree.heading(col, text=text, command=lambda c=col: self._on_sort(c))
            self.tree.column(col, width=w, minwidth=w, stretch=col not in SHORT_COLS,
                             anchor="center")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self._style_tree(self.tree)
        vsb = ttk.Scrollbar(
            tree_inner, orient="vertical", command=self.tree.yview, style="Dark.Vertical.TScrollbar"
        )
        vsb.grid(row=0, column=1, sticky="ns")
        hsb = ttk.Scrollbar(
            tree_inner, orient="horizontal", command=self.tree.xview, style="Dark.Horizontal.TScrollbar"
        )
        hsb.grid(row=1, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.bind("<Button-3>", lambda e, k="recent": self._show_tree_menu(e, k))

        # ---------- 最佳战绩 tab ----------
        best_tab = ttk.Frame(self.rec_nb, style="Dark.TFrame")
        self.rec_nb.add(best_tab, text="最佳战绩")
        best_tab.rowconfigure(1, weight=1)
        best_tab.columnconfigure(0, weight=1)

        best_bar = ttk.Frame(best_tab, style="Dark.TFrame")
        best_bar.grid(row=0, column=0, sticky="ew", pady=(0, S2))
        ttk.Label(best_bar, text="最佳战绩", style="Subhead.TLabel").pack(side="left")
        # 提示条保留对象但不显示（同近期战绩）
        self.lbl_best_sort_hint = ttk.Label(best_bar, text="点击可排序", style="Chip.TLabel")
        self.lbl_best_hero_hint = ttk.Label(best_bar, text="全部英雄", style="Chip.TLabel")
        # 与近期战绩同一套顺序与宽度，视觉：重置查询 | 全部英雄 | 全部玩家 | 难度 | 组队场次。
        # side="right" 下 pack 顺序与视觉顺序相反，故组队先 pack、重置按钮最后 pack。
        # 组队筛选：同样默认「全部场次」
        self.best_party_var = tk.StringVar(value=PARTY_ALL)
        self.best_party = ttk.Combobox(
            best_bar, textvariable=self.best_party_var, state="readonly", width=10,
            values=PARTY_CHOICES,
        )
        self.best_party.pack(side="right", padx=(0, S2))
        self.best_party.bind("<<ComboboxSelected>>", lambda e: self._render_best())
        # 难度筛选：默认 N8（n6/n7/n8 每个难度各取该英雄用时最短一条）；不加文字标签
        self.best_diff_var = tk.StringVar(value="N8")
        self.best_diff = ttk.Combobox(
            best_bar, textvariable=self.best_diff_var, state="readonly", width=14,
            values=DIFF_CHOICES,
        )
        self.best_diff.pack(side="right", padx=(0, S2))
        self.best_diff.bind("<<ComboboxSelected>>", lambda e: self._render_best())
        self._build_who_filter(best_bar, "best")
        # 英雄搜索框：与近期战绩同款两阶段筛选，同样按「已选中」的英雄过滤；不加文字标签
        self.best_hero_filter_var = tk.StringVar(value="全部英雄")
        self.best_hero_filter = ttk.Combobox(
            best_bar, textvariable=self.best_hero_filter_var, state="normal", width=16,
            values=("全部英雄",),
        )
        self.best_hero_filter.pack(side="right", padx=(0, S2))
        self.best_hero_filter_var.trace_add("write", self._on_best_hero_var_changed)
        self.best_hero_filter.bind("<<ComboboxSelected>>", self._on_best_hero_selected)
        self.best_hero_filter.bind("<KeyRelease>", self._on_best_hero_typing)
        self.best_hero_filter.bind("<Return>", self._on_best_hero_return)
        self.best_hero_filter.bind("<FocusOut>", self._on_best_hero_blur)
        # 重置查询放在下拉框前面（最左）
        ttk.Button(best_bar, text="重置查询", style="Ghost.TButton",
                   command=self._reset_query).pack(side="right", padx=(0, S2))

        best_wrap = tk.Frame(best_tab, bg=LINE, padx=1, pady=1)
        best_wrap.grid(row=1, column=0, sticky="nsew")
        best_inner = tk.Frame(best_wrap, bg=PANEL)
        best_inner.pack(fill="both", expand=True)
        best_inner.columnconfigure(0, weight=1)
        best_inner.rowconfigure(0, weight=1)
        self.best_tree = ttk.Treeview(best_inner, columns=cols, show="headings", height=30)
        self.best_tree_headers = {col: text for col, text, _ in headers}
        for col, text, w in headers:
            if col == "rank":  # 派生编号，不参与排序
                self.best_tree.heading(col, text=text)
            else:
                self.best_tree.heading(col, text=text, command=lambda c=col: self._on_best_sort(c))
            self.best_tree.column(col, width=w, minwidth=w,
                                  stretch=col not in SHORT_COLS, anchor="center")
        self.best_tree.grid(row=0, column=0, sticky="nsew")
        self._style_tree(self.best_tree)
        bvsb = ttk.Scrollbar(
            best_inner, orient="vertical", command=self.best_tree.yview, style="Dark.Vertical.TScrollbar"
        )
        bvsb.grid(row=0, column=1, sticky="ns")
        bhsb = ttk.Scrollbar(
            best_inner, orient="horizontal", command=self.best_tree.xview, style="Dark.Horizontal.TScrollbar"
        )
        bhsb.grid(row=1, column=0, sticky="ew")
        self.best_tree.configure(yscrollcommand=bvsb.set, xscrollcommand=bhsb.set)
        self.best_tree.bind("<Button-3>", lambda e, k="best": self._show_tree_menu(e, k))

    # ================= 主题切换（黑灰 / 白板） =================
    def _theme_button_text(self):
        label = _theme.THEME_LABELS.get(getattr(self, "_theme_name", "dark"), "黑灰")
        return f"主题：{label}"

    def _load_theme_pref(self):
        """读取上次保存的主题；库不可读或没记录时默认黑灰（保留原配色）。"""
        try:
            saved = storage.get_meta(self.db_path, PREF_THEME, None)
        except Exception:
            saved = None
        return saved if saved in _theme.THEMES else "dark"

    def _save_theme_pref(self, name):
        try:
            storage.set_meta(self.db_path, PREF_THEME, name)
        except Exception:
            pass

    def _toggle_theme(self):
        if self._closed:
            return
        name = "light" if self._theme_name == "dark" else "dark"
        self._theme_name = name
        self._save_theme_pref(name)
        self._apply_theme_runtime(name)

    def _apply_theme_runtime(self, name):
        """即时换肤：同步 token、重配 ttk 样式、迁移已存在 tk 控件颜色与标题栏。"""
        old = _theme.current_palette()
        new = _theme.set_theme(name)
        self._theme_name = _theme.CURRENT_THEME
        try:
            from .windows import TaskWindow
            TaskWindow.DONE_COLOR = _theme.MUTED
        except Exception:
            pass
        self._apply_ttk_styles()
        if getattr(self, "tree", None) is not None:
            self._style_tree(self.tree)
        if getattr(self, "best_tree", None) is not None:
            self._style_tree(self.best_tree)
        cmap = _theme.color_map(old, new)
        _theme.recolor_widget_tree(self.root, cmap)
        self.root.configure(bg=_theme.BG)
        dark = _theme.is_dark()

        def walk_toplevels(widget):
            try:
                children = widget.winfo_children()
            except Exception:
                return
            for child in children:
                if isinstance(child, tk.Toplevel):
                    _theme.apply_titlebar(child, dark)
                walk_toplevels(child)

        walk_toplevels(self.root)
        # 属性对比表有多套语义分带色（与主色同源但换主题后取值不同），按新 token 重建
        prop = getattr(self, "_property_window", None)
        if prop is not None:
            try:
                if prop.winfo_exists():
                    prop._reload()
            except Exception:
                pass
        if hasattr(self, "version_badge"):
            try:
                self._set_version_badge(self._version_state, self._last_remote_version)
            except Exception:
                pass
        if hasattr(self, "btn_theme"):
            self.btn_theme.configure(text=self._theme_button_text())

    def _build_overview_rows(self):
        """按当前身份数重建概览矩阵骨架（导入新成员后调用）。

        所有数据行与表头直接挂在 cards_frame 同一个 grid 上，真正共享列宽：
        某人多出「（N 点还没加）」「今日获得 xx」等同行小字时只会让整列一起
        变宽，不会像「每人一个独立 Frame」那样把该行列撑宽、与其它行和表头
        错位（R065）。每格是「主值 + 副行」：成员格副行显示个人等级（勇士+会员），
        排名格副行显示周年庆签到积分与今日是否签到；勇士等级主行右侧上下两行
        显示「今日获得 xx / 昨日获得 xx」，会员等级主行右侧显示
        「有效期至 YYYY-MM-DD」。
        """
        for slave in self.cards_frame.grid_slaves():
            if int(slave.grid_info().get("row", 0)) >= 1:
                slave.destroy()
        self._card_slots = []
        ncols = len(self.cards_headers)
        for row, person in enumerate(self.identities, start=1):
            data_row, line_row = row * 2 - 1, row * 2
            row_bg = PANEL
            cells = []
            for i in range(ncols):
                cell = tk.Frame(self.cards_frame, bg=row_bg)
                cell.grid(row=data_row, column=i, sticky="ew",
                          padx=(S3, S2), pady=(S2, S2))
                lbl = None
                if i == 0:
                    # 成员格：主行是成员名，右侧同行放未加点黄字「（N 点还没加）」；
                    # 副行是个人等级（勇士 + 会员）
                    top_row = tk.Frame(cell, bg=row_bg)
                    top_row.pack(anchor="w", fill="x")
                    lbl = ttk.Label(top_row, text="—", style="SoftResult.TLabel")
                    lbl.pack(side="left")
                    pending = ttk.Label(top_row, text=" ", style="CardWarn.TLabel")
                    pending.pack(side="left", anchor="s", padx=(S1, 0), pady=(0, 3))
                elif i in (2, 3):
                    # 主行右侧附加小字：勇士等级上下两行「今日获得 xx /
                    # 昨日获得 xx」，会员等级放「有效期至 YYYY-MM-DD」；
                    # 副行都是缺口（放大强调）
                    top_row = tk.Frame(cell, bg=row_bg)
                    top_row.pack(anchor="w", fill="x")
                    lbl = ttk.Label(top_row, text="—", style="SoftResult.TLabel")
                    lbl.pack(side="left")
                    if i == 2:
                        gains = tk.Frame(top_row, bg=row_bg)
                        gains.pack(side="left", anchor="n", padx=(S2, 0), pady=(2, 0))
                        today_row = tk.Frame(gains, bg=row_bg)
                        today_row.pack(anchor="w")
                        today = ttk.Label(today_row, text=" ", style="CardSub.TLabel")
                        today.pack(side="left")
                        # 今日获得后面紧跟「任务 x 次」，未做完用显眼色，做完转普通灰字
                        today_task = ttk.Label(today_row, text=" ", style="CardSub.TLabel",
                                               cursor="hand2")
                        today_task.pack(side="left", padx=(S1, 0))
                        today_task.bind(
                            "<Button-1>",
                            lambda e, u=person["uid"]: self._show_task_window(u),
                        )
                        yesterday_row = tk.Frame(gains, bg=row_bg)
                        yesterday_row.pack(anchor="w")
                        yesterday = ttk.Label(yesterday_row, text=" ", style="CardSub.TLabel")
                        yesterday.pack(side="left")
                        # 昨日行同样带「任务 x 次」，与其它小字同款灰色
                        yesterday_task = ttk.Label(yesterday_row, text=" ", style="CardSub.TLabel",
                                                   cursor="hand2")
                        yesterday_task.pack(side="left", padx=(S1, 0))
                        yesterday_task.bind(
                            "<Button-1>",
                            lambda e, u=person["uid"]: self._show_task_window(u),
                        )
                    else:
                        expire = ttk.Label(top_row, text=" ", style="CardSub.TLabel")
                        expire.pack(side="left", anchor="s", padx=(S2, 0), pady=(0, 3))
                else:
                    lbl = ttk.Label(cell, text="—", style="SoftResult.TLabel")
                    lbl.pack(anchor="w")
                if i == 2:
                    # 勇士等级副行：「距 N 级还差」用小灰字，缺口数值单独放大
                    # 并用强调色（CardSubNum），一眼扫到关键缺口
                    sub_row = tk.Frame(cell, bg=row_bg)
                    sub_row.pack(anchor="w", pady=(S1, 0))
                    lead = ttk.Label(sub_row, text=" ", style="CardSub.TLabel")
                    lead.pack(side="left")
                    num = ttk.Label(sub_row, text="", style="CardSubNum.TLabel")
                    num.pack(side="left", padx=(S1, 0))
                    cells.append((lbl, lead, num, today, today_task,
                                  yesterday, yesterday_task))
                elif i == 3:
                    # 会员等级副行：距下一级缺口（放大强调）；到期日在主行右侧
                    sub_row = tk.Frame(cell, bg=row_bg)
                    sub_row.pack(anchor="w", pady=(S1, 0))
                    lead = ttk.Label(sub_row, text=" ", style="CardSub.TLabel")
                    lead.pack(side="left")
                    num = ttk.Label(sub_row, text="", style="CardSubNum.TLabel")
                    num.pack(side="left", padx=(S1, 0))
                    # 会员每日积分已领小字（绿色，与签到奖励同色），紧跟在缺口后
                    reward = ttk.Label(sub_row, text=" ", style="CardDone.TLabel")
                    reward.pack(side="left", padx=(S1, 0))
                    cells.append((lbl, lead, num, expire, reward))
                elif i == 1:
                    # 排名副行：签到积分（中性色）+ 未签到提醒（黄字，两个 Label 并排）
                    sub_row = tk.Frame(cell, bg=row_bg)
                    sub_row.pack(anchor="w", pady=(S1, 0))
                    pts = ttk.Label(sub_row, text=" ", style="CardSub.TLabel")
                    pts.pack(side="left")
                    warn = ttk.Label(sub_row, text="", style="CardWarn.TLabel")
                    warn.pack(side="left", padx=(S1, 0))
                    cells.append((lbl, pts, warn))
                else:
                    sub = ttk.Label(cell, text=" ", style="CardSub.TLabel")
                    sub.pack(anchor="w", pady=(S1, 0))
                    cells.append((lbl, sub, pending) if i == 0 else (lbl, sub))
            tk.Frame(self.cards_frame, bg=LINE, height=1).grid(
                row=line_row, column=0, columnspan=ncols, sticky="ew")
            self._card_slots.append(cells)
        self._render_cards(force=True)

    def _build_who_filter(self, parent, key):
        """「谁」筛选控件：默认自己，可切某人或全部；不写「筛选」二字。"""
        var = tk.StringVar(value=self.who_selected.get(key, self.self_name))
        self._who_vars[key] = var
        combo = ttk.Combobox(
            parent, textvariable=var, state="readonly", width=10,
            values=(ALL_PEOPLE,) + tuple(p["name"] for p in self.identities),
        )
        combo.pack(side="right", padx=(S2, 0))
        self._who_combos[key] = combo
        combo.bind("<<ComboboxSelected>>", lambda e, k=key: self._on_who_changed(k))

    def _make_selectable(self, label):
        """让 Label 可被鼠标选中并复制 (Ctrl+C)"""
        label.configure(takefocus=True)
        label.bind("<Button-1>", lambda e: self._start_select(label, e))
        label.bind("<B1-Motion>", lambda e: self._extend_select(label, e))
        label.bind("<ButtonRelease-1>", lambda e: self._end_select(label, e))
        label.bind("<Control-c>", lambda e: self._copy_select(label))

    def _start_select(self, label, event):
        label.focus_set()
        try:
            label.selection_range(0, "end")
            label.selection_anchor(0)
            label.icursor("xterm")
        except Exception:
            pass

    def _extend_select(self, label, event):
        try:
            label.icursor("xterm")
            label.selection_range(0, f"@{event.x}")
        except Exception:
            pass

    def _end_select(self, label, event):
        try:
            label.selection_clear()
        except Exception:
            pass

    def _copy_select(self, label):
        try:
            text = label.selection_get()
        except Exception:
            text = label.cget("text")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.lbl_status.config(text=f"已复制: {text}")

    # ================= 会员表 / 勇士表 =================
    def _on_mousewheel(self, event):
        """左列和会员表各自滚动；鼠标在右侧战绩表时不干预"""
        path = str(event.widget)
        step = -3 if event.delta > 0 else 3
        if path == str(self.mem_canvas) or path.startswith(str(self.mem_canvas) + "."):
            self.mem_canvas.yview_scroll(step, "units")
        elif path == str(self.day_canvas) or path.startswith(str(self.day_canvas) + "."):
            self.day_canvas.yview_scroll(step, "units")
        elif path == str(self.month_canvas) or path.startswith(str(self.month_canvas) + "."):
            self.month_canvas.yview_scroll(step, "units")
        elif path == str(self.left_canvas) or path.startswith(str(self.left_canvas) + "."):
            self.left_canvas.yview_scroll(step, "units")
