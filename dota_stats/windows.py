"""独立弹窗：更新日志、发现新版本、历史对局全量同步。"""

import json
import os
import tkinter as tk
from tkinter import filedialog, ttk
from datetime import datetime
from .config import APP_VERSION
from .identity import KNOWN_NAMES
from .properties import PROPERTY_MAX_LEVEL, display_level, grouped_rows, level_map
import storage
from .theme import ACCENT, ACCENT_HOVER, BG, FAINT, FULL, FULL_BG, FONT_UI, LINE, MUTED, PANEL, PANEL_SOFT, S1, S2, S3, S4, S5, SUCCESS, TEXT, _changelog_metrics, _render_changelog
from .updater import new_changelog_entries


class ChangelogWindow(tk.Toplevel):
    """深色卡片式只读窗口：高度随内容收缩，按钮常驻底部，滚动条按需出现。"""

    WIDTH_CHARS = 80
    OUTSIDE_CLOSE_DELAY_MS = 150   # 跳过开窗瞬间的焦点抖动，避免刚弹出就自关

    def __init__(self, master, title, subtitle, entries, show_close=True,
                 close_text="关闭", headline=None, close_on_focus_out=False,
                 toggle_widget=None):
        super().__init__(master)
        self.title(title)
        self.configure(bg=BG)
        self.transient(master)
        self.resizable(False, True)
        self.minsize(480, 220)
        self._close_on_focus_out = close_on_focus_out
        self._toggle_widget = toggle_widget
        self._outside_binds = []
        self._outside_armed = False

        head = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S4, S5, S3))
        head.pack(fill="x")
        title_row = ttk.Frame(head, style="Dark.TFrame")
        title_row.pack(fill="x")
        tk.Frame(title_row, bg=ACCENT, width=3, height=20).pack(side="left", padx=(0, S2))
        ttk.Label(title_row, text=headline or title, style="Head.TLabel").pack(side="left")
        if subtitle:
            ttk.Label(head, text=subtitle, style="Muted.TLabel", wraplength=580).pack(
                anchor="w", pady=(S2, 0)
            )

        body = ttk.Frame(self, style="Dark.TFrame", padding=(S5, 0, S5, 0))
        body.pack(fill="both", expand=True)
        height, need_scroll = _changelog_metrics(entries)
        self.text = tk.Text(
            body, wrap="word", height=height, width=self.WIDTH_CHARS,
            bg=PANEL, fg=TEXT, bd=0, relief="flat",
            highlightbackground=LINE, highlightthickness=1,
            padx=S4, pady=S3, insertbackground=TEXT,
            font=(FONT_UI, 10),
        )
        self.text.tag_configure("version", foreground=ACCENT,
                                font=(FONT_UI, 11, "bold"), spacing1=6)
        self.text.tag_configure("date", foreground=FAINT,
                                font=(FONT_UI, 9))
        self.text.tag_configure("item", lmargin1=4, lmargin2=24,
                                spacing1=2, spacing3=5)
        self.text.tag_configure("bullet", foreground=ACCENT)
        self.text.tag_configure("blank", spacing1=0, spacing3=0,
                                font=(FONT_UI, 4))
        self.sb = ttk.Scrollbar(
            body, orient="vertical", command=self.text.yview,
            style="Dark.Vertical.TScrollbar"
        )
        self.text.configure(yscrollcommand=self.sb.set)
        if need_scroll:
            self.sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        _render_changelog(self.text, entries)

        self.action_bar = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S3, S5, S4))
        self.action_bar.pack(fill="x")
        self.btn_close = None
        if show_close:
            self.btn_close = ttk.Button(
                self.action_bar, text=close_text, command=self.destroy, style="Ghost.TButton"
            )
            self.btn_close.pack(side="right")
        self._center_on_master()
        if close_on_focus_out:
            # 「更新日志」是纯查看窗口，点窗口外任意位置即关闭；「发现新版本」
            # 带下载操作，保持原行为，避免误点打断更新。
            self.after(self.OUTSIDE_CLOSE_DELAY_MS, self._arm_outside_close)

    def _arm_outside_close(self):
        """延迟绑定：FocusOut 覆盖切到别的应用/桌面，主窗口点击作为兜底。"""
        try:
            if not self.winfo_exists():
                return
            self._outside_armed = True
            self._track_bind(self, "<FocusOut>", self._on_focus_out)
            self._track_bind(self.master, "<ButtonPress-1>", self._on_master_press)
        except tk.TclError:
            pass  # 窗口已被用户关掉

    def _track_bind(self, widget, sequence, func):
        before = widget.bind(sequence)
        funcid = widget.bind(sequence, func, add="+")
        # 记下本次追加的脚本片段：tkinter 的 unbind(seq, funcid) 会清掉该 widget
        # 上这个事件的全部绑定，主窗口上不能这么用，只能精确摘除自己那一段。
        added = widget.bind(sequence)[len(before):]
        self._outside_binds.append((widget, sequence, funcid, added))

    def _on_focus_out(self, event=None):
        # 焦点切换过程中 focus_get() 可能短暂为空，等事件处理完再判断是否真的离开
        self.after_idle(self._close_if_focus_left)

    def _on_master_press(self, event=None):
        if event is not None and self._toggle_widget is not None \
                and event.widget is self._toggle_widget:
            return  # 点的是「更新日志」按钮本身，交给按钮命令复用窗口
        self.after_idle(self._close_if_click_outside, event)

    def _close_if_click_outside(self, event):
        """主窗口内任意组件（排行榜卡片/表头/按钮…）被点击即关闭；窗口内点击不关。

        用点击目标的组件层级判断，而非焦点——ttk 标签、卡片默认不抢焦点，
        点它们时焦点仍停留在更新日志窗口，单纯看焦点会误判成「窗口内」而关不掉。
        """
        if not self._outside_armed:
            return
        try:
            if not self.winfo_exists():
                return
            widget = event.widget if event is not None else None
            if widget is self._toggle_widget:
                return
            w = widget
            while w is not None:
                if w is self:
                    return  # 点的是更新日志窗口内部，不关闭
                w = getattr(w, "master", None)
            self.destroy()
        except tk.TclError:
            pass

    def _close_if_focus_left(self):
        """焦点已不在本窗口（含整个应用失焦）时关闭；窗口内切换焦点不关。"""
        if not self._outside_armed:
            return
        try:
            if not self.winfo_exists():
                return
            focus = self.focus_get()
            if focus is self._toggle_widget and self._toggle_widget is not None:
                return
            if focus is None:
                self.destroy()
                return
            widget = focus
            while widget is not None:
                if widget is self:
                    return
                widget = getattr(widget, "master", None)
            self.destroy()
        except tk.TclError:
            pass

    def destroy(self):
        for widget, sequence, funcid, added in self._outside_binds:
            try:
                script = widget.bind(sequence)
                if added and added in script:
                    widget.bind(sequence, script.replace(added, "", 1))
                widget.deletecommand(funcid)
            except (tk.TclError, TypeError):
                pass
        self._outside_binds.clear()
        self._outside_armed = False
        super().destroy()

    def _center_on_master(self):
        """相对主窗口居中；请求尺寸不依赖窗口是否已映射。"""
        try:
            self.update_idletasks()
            w, h = self.winfo_reqwidth(), self.winfo_reqheight()
            x = self.master.winfo_rootx() + (self.master.winfo_width() - w) // 2
            y = self.master.winfo_rooty() + (self.master.winfo_height() - h) // 2
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass


class UpdateWindow(ChangelogWindow):
    """非模态提示窗：可随时关闭，关闭后照常使用当前版本，绝不强制更新。"""

    def __init__(self, master, app, info):
        self._info = info
        self.app = app
        entries = new_changelog_entries(info)
        if not entries:
            entries = [{
                "version": info.get("version", "?"),
                "items": [info.get("notes") or "请前往下载页查看本次更新内容。"],
            }]
        super().__init__(
            master,
            title="发现新版本",
            headline=f"v{APP_VERSION}   →   v{info.get('version', '?')}",
            subtitle="有新版本可用，可关闭本窗口继续使用当前版本，不会强制更新",
            entries=entries,
            show_close=False,
        )
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.pbar = ttk.Progressbar(
            self, style="Update.Horizontal.TProgressbar", mode="determinate", maximum=100
        )
        self.lbl_state = ttk.Label(self.action_bar, text="", style="Muted.TLabel")
        self.lbl_state.pack(side="left", padx=(0, 10))
        self.btn_update = tk.Button(
            self.action_bar, text="立即更新", command=self._on_update,
            bg=ACCENT, fg=BG, activebackground=ACCENT_HOVER, activeforeground=BG,
            disabledforeground=MUTED, relief="flat", bd=0, padx=S4, pady=5,
            font=(FONT_UI, 10, "bold"), cursor="hand2",
        )
        self.btn_update.pack(side="right", padx=(0, 8))
        self.btn_later = ttk.Button(
            self.action_bar, text="稍后再说", command=self.destroy, style="Update.TButton"
        )
        self.btn_later.pack(side="right")

    def _on_update(self):
        self.app.start_update(self._info, self)

    def _on_restart(self):
        self.app.finish_update(self)

    def set_busy(self):
        self.btn_update.configure(state="disabled", text="正在下载...")
        self.lbl_state.configure(text="正在下载更新包...")
        self.pbar.configure(value=0)
        self.pbar.pack(fill="x", padx=18, pady=(0, 4), before=self.action_bar)

    def set_progress(self, done, total):
        if total:
            self.pbar.configure(maximum=total, value=min(done, total))
            self.lbl_state.configure(text=f"正在下载更新包... {done * 100 // total}%")
        else:
            self.lbl_state.configure(text=f"正在下载更新包... {done / 1048576:.1f} MB")

    def set_ready(self):
        self.pbar.pack_forget()
        self.btn_update.configure(state="normal", text="重启并完成更新", command=self._on_restart)
        self.lbl_state.configure(text="更新包已就绪，点击后程序将关闭并自动重启")

    def set_error(self, msg):
        self.pbar.pack_forget()
        self.btn_update.configure(state="normal", text="重试", command=self._on_update)
        self.lbl_state.configure(text=f"更新失败：{msg}")


class SyncWindow(tk.Toplevel):
    """全量同步历史对局：非模态窗口，进度条 + 完成后提示 / 失败后重新同步。"""

    def __init__(self, master, app, local_count=0, last_sync=""):
        super().__init__(master)
        self.app = app
        self.title("历史对局同步")
        self.configure(bg=BG)
        self.transient(master)
        self.resizable(False, False)
        self.minsize(520, 250)

        head = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S4, S5, S2))
        head.pack(fill="x")
        title_row = ttk.Frame(head, style="Dark.TFrame")
        title_row.pack(fill="x")
        tk.Frame(title_row, bg=ACCENT, width=3, height=20).pack(side="left", padx=(0, S2))
        ttk.Label(title_row, text="历史对局同步", style="Head.TLabel").pack(side="left")
        ttk.Label(
            head,
            text="从服务器拉取全部历史对局并写入本地 SQLite，按时间去重，重复数据不会插入",
            style="Muted.TLabel", wraplength=460,
        ).pack(anchor="w", pady=(S2, 0))

        body = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S2, S5, S2))
        body.pack(fill="x")
        self.lbl_local = ttk.Label(
            body, text=f"本地已存 {local_count} 场 · 上次全量同步：{last_sync or '从未'}",
            style="SoftMuted.TLabel",
        )
        self.lbl_local.pack(anchor="w", pady=(0, S2))
        self.pbar = ttk.Progressbar(
            body, style="Update.Horizontal.TProgressbar", mode="determinate", maximum=100,
        )
        self.lbl_state = ttk.Label(body, text="点击按钮开始同步", style="Muted.TLabel")
        self.lbl_state.pack(anchor="w")

        # 多人入口：三个伙伴各自导入 config.json + matches.db；若导入的 userId
        # 就是本机自己，则这个按钮变成「无需同步」，页面上始终能看到自己是谁。
        people = ttk.Frame(body, style="Dark.TFrame")
        people.pack(fill="x", pady=(S3, 0))
        ttk.Label(people, text="其他成员", style="Section.TLabel").pack(anchor="w")
        me = next((p for p in app.identities if p["is_self"]), None)
        self.lbl_self = ttk.Label(
            people, text=f"自己：{me['name'] if me else '自己'} · 无需同步", style="SoftMuted.TLabel"
        )
        self.lbl_self.pack(anchor="w", pady=(S1, S2))
        self.person_buttons = {}
        for name in KNOWN_NAMES:
            row = ttk.Frame(people, style="Dark.TFrame")
            row.pack(fill="x", pady=S1)
            ttk.Label(row, text=name, width=12, style="SoftMuted.TLabel").pack(side="left")
            is_self = any(p["is_self"] and p["name"] == name for p in app.identities)
            if is_self:
                ttk.Label(row, text="无需同步", style="Chip.TLabel").pack(side="right")
                self.person_buttons[name] = None
            else:
                btn = ttk.Button(
                    row, text=f"{name} 同步", style="Ghost.TButton",
                    command=lambda n=name: app._show_import_window(n),
                )
                btn.pack(side="right")
                self.person_buttons[name] = btn

        self.action_bar = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S2, S5, S4))
        self.action_bar.pack(fill="x")
        self.btn_close = ttk.Button(
            self.action_bar, text="关闭", command=self.destroy, style="Ghost.TButton"
        )
        self.btn_close.pack(side="right")
        self.btn_sync = tk.Button(
            self.action_bar, text="全量同步历史对局", command=self._on_sync,
            bg=ACCENT, fg=BG, activebackground=ACCENT_HOVER, activeforeground=BG,
            disabledforeground=MUTED, relief="flat", bd=0, padx=S4, pady=5,
            font=(FONT_UI, 10, "bold"), cursor="hand2",
        )
        self.btn_sync.pack(side="right", padx=(0, S2))
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._center_on_master(master)

    def _center_on_master(self, master):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - w) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 3)
        self.geometry(f"+{x}+{y}")

    def _on_sync(self):
        self.app._start_full_sync()

    def set_busy(self):
        self.btn_sync.configure(state="disabled", text="正在同步...")
        self.lbl_state.configure(text="正在连接服务器...")
        self.pbar.configure(value=0)
        self.pbar.pack(fill="x", pady=(0, S2), before=self.lbl_state)

    def set_progress(self, done, total, msg):
        total = max(1, int(total or 1))
        self.pbar.configure(maximum=total, value=min(done, total))
        self.lbl_state.configure(text=msg)

    def set_done(self, inserted, total_count):
        self.pbar.configure(value=float(self.pbar.cget("maximum")))
        self.btn_sync.configure(state="normal", text="全量同步历史对局")
        self.lbl_state.configure(
            text=f"同步完成 · 新增 {inserted} 场 · 本地共 {total_count} 场",
            style="SoftValue.TLabel",
        )
        self.lbl_local.configure(
            text=f"本地已存 {total_count} 场 · 上次全量同步：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )

    def set_error(self, msg):
        self.btn_sync.configure(state="normal", text="重新同步")
        self.lbl_state.configure(text=f"同步失败：{msg}", style="Error.TLabel")

    def destroy(self):
        if getattr(self.app, "_sync_window", None) is self:
            self.app._sync_window = None
        super().destroy()


class ImportWindow(tk.Toplevel):
    """导入某位伙伴的 config.json + matches.db，确认后才写库。"""

    def __init__(self, master, app, name):
        super().__init__(master)
        self.app = app
        self.name = name
        self.title(f"{name} · 导入资料")
        self.configure(bg=BG)
        self.transient(master)
        self.resizable(False, False)
        person = next((p for p in app.identities if p["name"] == name), None)
        self.cfg_path = tk.StringVar(value=(person or {}).get("config_path", ""))
        self.db_path = tk.StringVar(value=(person or {}).get("db_path", ""))

        head = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S4, S5, S2))
        head.pack(fill="x")
        tk.Frame(head, bg=ACCENT, width=3, height=20).pack(side="left", padx=(0, S2))
        ttk.Label(head, text=f"{name} · 导入资料", style="Head.TLabel").pack(side="left")
        ttk.Label(
            head,
            text="config.json 提供 userId / refreshToken，用于实时取数；matches.db 提供历史对局。"
                 "两份文件都要导入，重复导入会自动排重。",
            style="Muted.TLabel", wraplength=540,
        ).pack(anchor="w", pady=(S2, 0))

        body = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S3, S5, S2))
        body.pack(fill="x")
        self.status = {}
        for i, (kind, var, filetypes) in enumerate((
            ("config.json", self.cfg_path, [("JSON 配置", "*.json"), ("所有文件", "*.*")]),
            ("matches.db", self.db_path, [("SQLite 战绩库", "*.db"), ("所有文件", "*.*")]),
        )):
            row = ttk.Frame(body, style="Dark.TFrame")
            row.pack(fill="x", pady=S2)
            ttk.Label(row, text=kind, width=14, style="SoftMuted.TLabel").pack(side="left")
            entry = ttk.Entry(row, textvariable=var, width=46, state="readonly")
            entry.pack(side="left", padx=(0, S2))
            ttk.Button(
                row, text="选择文件", style="Ghost.TButton",
                command=lambda k=kind, ft=filetypes: self._browse(k, ft),
            ).pack(side="left")
            imported = bool(person and person.get("has_config" if kind == "config.json" else "has_db"))
            lbl = ttk.Label(
                body, text=self._status_text(kind, imported, var.get()),
                style="SoftMuted.TLabel", wraplength=540,
            )
            lbl.pack(anchor="w")
            self.status[kind] = lbl

        bar = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S2, S5, S4))
        bar.pack(fill="x")
        self.lbl_result = ttk.Label(bar, text="", style="Muted.TLabel", wraplength=380)
        self.lbl_result.pack(side="left")
        ttk.Button(bar, text="关闭", style="Ghost.TButton", command=self.destroy).pack(side="right")
        self.btn_confirm = tk.Button(
            bar, text="确认导入", command=self._on_confirm,
            bg=ACCENT, fg=BG, activebackground=ACCENT_HOVER, activeforeground=BG,
            disabledforeground=MUTED, relief="flat", bd=0, padx=S4, pady=5,
            font=(FONT_UI, 10, "bold"), cursor="hand2",
        )
        self.btn_confirm.pack(side="right", padx=(0, S2))
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._center_on_master(master)

    @staticmethod
    def _status_text(kind, imported, path):
        if imported and path:
            return f"{kind}：已导入 · {os.path.basename(path)}"
        if path:
            return f"{kind}：已选择，待确认 · {os.path.basename(path)}"
        return f"{kind}：未导入"

    def _browse(self, kind, filetypes):
        path = filedialog.askopenfilename(title=f"选择 {kind}", filetypes=filetypes)
        if not path:
            return
        (self.cfg_path if kind == "config.json" else self.db_path).set(path)
        self.status[kind].configure(text=self._status_text(kind, False, path))
        self.lbl_result.configure(text="")

    def _on_confirm(self):
        ok, msg = self.app.import_person(self.name, self.cfg_path.get(), self.db_path.get())
        self.lbl_result.configure(text=msg, style="SoftValue.TLabel" if ok else "Error.TLabel")
        if ok:
            person = next((p for p in self.app.identities if p["name"] == self.name), None)
            for kind, flag in (("config.json", "has_config"), ("matches.db", "has_db")):
                self.status[kind].configure(text=self._status_text(
                    kind, bool(person and person.get(flag)),
                    self.cfg_path.get() if kind == "config.json" else self.db_path.get(),
                ))

    def _center_on_master(self, master):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - w) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 3)
        self.geometry(f"+{x}+{y}")


class PropertyWindow(tk.Toplevel):
    """三人最新加点对比：按类别分组、大字号，属性名固定、每人一列并排。"""

    # 属性名最长「攻击距离（仅远程英雄）」11 字，196px 足够；数值只有 0~8 的
    # 个位数或「已激活」，112px 足够。列宽按内容收紧，窗口不再大片留白。
    NAME_WIDTH = 196
    PERSON_WIDTH = 112

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.title("最新加点对比")
        self.configure(bg=BG)
        self.transient(master)
        self.minsize(340, 240)  # 高度随主窗口，具体几何在 _place_on_master 统一设置

        head = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S4, S5, S3))
        head.pack(fill="x")
        title_row = ttk.Frame(head, style="Dark.TFrame")
        title_row.pack(fill="x")
        tk.Frame(title_row, bg=ACCENT, width=3, height=22).pack(side="left", padx=(0, S2))
        ttk.Label(title_row, text="最新加点对比", style="Head.TLabel").pack(side="left")
        ttk.Button(title_row, text="刷新数据", style="Ghost.TButton",
                   command=self._refresh).pack(side="right")
        ttk.Label(
            head,
            text="数据来源：各成员 info 接口；金黄色 = 满级（8 级），三人统一高亮",
            style="Muted.TLabel", wraplength=300,
        ).pack(anchor="w", pady=(S2, 0))

        body = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S2, S5, S2))
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        self.canvas.pack(side="left", fill="both", expand=True)
        # 原生 Scrollbar 显式指定深色：clam 主题的浅色槽在深色窗口里很突兀。
        sb = tk.Scrollbar(body, orient="vertical", command=self.canvas.yview,
                          bg=PANEL_SOFT, troughcolor=BG, activebackground=LINE,
                          highlightthickness=0, width=10)
        sb.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=sb.set)
        # 主窗口用 root.bind_all 处理滚轮，全局绑定位于 bindtags 的 "all" 层，
        # 会先被子部件（Label/Frame）收到；只在 Canvas 上绑定时，鼠标停在属性
        # 文字上滚轮就被全局处理器吞掉，窗口纹丝不动。绑定到 Toplevel 层并在
        # 处理器里返回 break，才能覆盖所有子部件且阻止全局处理器抢事件。
        self.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.content = tk.Frame(self.canvas, bg=BG)
        self._content_win = self.canvas.create_window(
            (0, 0), window=self.content, anchor="nw"
        )
        self.content.bind(
            "<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        self.canvas.bind(
            "<Configure>", lambda e: self.canvas.itemconfig(self._content_win, width=e.width)
        )

        bar = ttk.Frame(self, style="Dark.TFrame", padding=(S5, S2, S5, S4))
        bar.pack(fill="x")
        ttk.Button(bar, text="关闭", style="Ghost.TButton", command=self.destroy).pack(side="right")
        self.group_labels = []
        self.property_rows = []
        self._reload()

    def _on_mousewheel(self, event):
        # 每次滚 3 行，与主窗口左列滚动手感一致；break 阻止 bind_all 的全局处理器
        self.canvas.yview_scroll(-3 if event.delta > 0 else 3, "units")
        return "break"

    def _configure_cols(self, widget, count):
        """每个分组的表头/数据行都用同一套列宽，保证三人列垂直对齐。"""
        for i in range(count):
            widget.columnconfigure(
                i,
                minsize=self.NAME_WIDTH if i == 0 else self.PERSON_WIDTH,
                weight=1 if i else 0,
            )

    def _reload(self):
        for w in self.content.winfo_children():
            w.destroy()
        self.group_labels = []
        self.property_rows = []
        people = list(self.app.identities)[:3]
        levels = []
        for p in people:
            raw = storage.load_snapshot(self.app.db_path, p["uid"], "info")
            try:
                info = json.loads(raw) if raw else {}
            except (TypeError, ValueError):
                info = {}
            levels.append(level_map(info))
        names = [
            f"{p['name']}{'（自己）' if p['is_self'] else ''}" for p in people
        ]
        col_count = 1 + len(names)
        # 几何统一交给 _place_on_master：宽度按人数收紧，高度与主窗口一致并居中
        width = self.NAME_WIDTH + self.PERSON_WIDTH * len(names) + 76
        self._place_on_master(width)
        self._configure_cols(self.content, col_count)
        row_idx = 0
        for group_name, rows in grouped_rows():
            section = tk.Frame(self.content, bg=PANEL_SOFT)
            section.grid(row=row_idx, column=0, columnspan=col_count, sticky="ew",
                         pady=(S3, 0))
            tk.Frame(section, bg=ACCENT, width=3, height=18).pack(
                side="left", padx=(S2, S2), pady=S2
            )
            title = tk.Label(
                section, text=f"{group_name}  ·  {len(rows)} 项", bg=PANEL_SOFT,
                fg=TEXT, font=(FONT_UI, 12, "bold"), anchor="w",
            )
            title.pack(side="left", pady=S2)
            self.group_labels.append(title)
            row_idx += 1

            head_row = tk.Frame(self.content, bg=BG)
            head_row.grid(row=row_idx, column=0, columnspan=col_count, sticky="ew")
            self._configure_cols(head_row, col_count)
            tk.Label(head_row, text="属性", bg=BG, fg=MUTED,
                     font=(FONT_UI, 11, "bold"), anchor="w").grid(
                row=0, column=0, sticky="ew", padx=(S3, S2), pady=S1)
            for j, name in enumerate(names, start=1):
                tk.Label(head_row, text=name, bg=BG, fg=ACCENT,
                         font=(FONT_UI, 11, "bold"), anchor="center").grid(
                    row=0, column=j, sticky="ew", padx=2, pady=S1)
            row_idx += 1

            for n, item in enumerate(rows):
                key, label, _group, _value, _unit, one_shot = item
                bg = PANEL if n % 2 == 0 else PANEL_SOFT
                line = tk.Frame(self.content, bg=bg)
                line.grid(row=row_idx, column=0, columnspan=col_count, sticky="ew")
                self._configure_cols(line, col_count)
                tk.Frame(line, bg=LINE, height=1).grid(
                    row=1, column=0, columnspan=col_count, sticky="ew")
                tk.Label(line, text=label, bg=bg, fg=TEXT,
                         font=(FONT_UI, 11), anchor="w").grid(
                    row=0, column=0, sticky="ew", padx=(S3, S2), pady=S2)
                values = []
                for j, lm in enumerate(levels, start=1):
                    level = lm.get(key, 0)
                    text = display_level(key, level, one_shot)
                    if text == "—":
                        text = "-"  # Consolas 对 em dash 渲染异常，等宽短横更清楚
                    filled = level >= PROPERTY_MAX_LEVEL
                    # 满级 8 统一高亮：深金底 + 亮金字 + 加大字号，三人同色，
                    # 一眼扫过去就能定位；未满级沿用斑马纹底色。
                    if filled:
                        cell_bg, fg, size = FULL_BG, FULL, 13
                    else:
                        cell_bg, fg, size = bg, (FAINT if not level else TEXT), 12
                    cell = tk.Label(line, text=text, bg=cell_bg, fg=fg,
                                    font=(FONT_UI, size, "bold"), anchor="center")
                    cell.grid(row=0, column=j, sticky="ew", padx=2, pady=S2)
                    values.append(cell)
                self.property_rows.append({
                    "key": key, "label": label, "group": group_name,
                    "one_shot": one_shot, "values": values,
                })
                row_idx += 1
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _place_on_master(self, width):
        """窗口居中于主窗口，高度与主窗口一致（仅宽度按实际人数变化）。

        主窗口由用户点击按钮触发，正常已映射、winfo_* 可用；测试或极早调用时
        可能拿到 1，退回请求尺寸/屏幕尺寸避免算出负数或贴到屏幕左上角。
        """
        try:
            master = self.master
            mw = master.winfo_width()
            mh = master.winfo_height()
            if mw <= 1:
                mw = master.winfo_reqwidth()
            if mh <= 1:
                mh = master.winfo_reqheight()
            mx = master.winfo_rootx()
            my = master.winfo_rooty()
        except Exception:
            mw, mh, mx, my = 1000, 720, 0, 0
        height = max(1, mh)
        x = mx + (mw - width) // 2
        y = my + (mh - height) // 2  # 高度相同，实际等于主窗口顶部
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")

    def _refresh(self):
        self.app.refresh()
        self.after(1200, self._reload)
