"""独立弹窗：更新日志、发现新版本、历史对局全量同步。"""

import json
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from datetime import datetime, timezone
from .config import APP_VERSION
from .daily_tasks import (
    candidate_tasks,
    completed_tasks,
    format_task_description,
    game_today_from,
    month_bounds,
    month_calendar,
    reward_text,
    star_label,
)
from .identity import KNOWN_NAMES
from .properties import (
    BAND_ORANGE,
    BAND_YELLOW,
    PROPERTY_MAX_LEVEL,
    PROPERTY_ROWS,
    band_of,
    level_map,
)
import storage
from .theme import (
    ACCENT,
    ACCENT_HOVER,
    BG,
    BTN_HOVER,
    DANGER,
    FAINT,
    FULL,
    FULL_BG,
    FONT_UI,
    LINE,
    MUTED,
    PANEL,
    PANEL_SOFT,
    PERSON_COLORS,
    S1,
    S2,
    S3,
    S4,
    S5,
    SHEET_BAND_ORANGE_BG,
    SHEET_BAND_ORANGE_FG,
    SHEET_BAND_PINK_BG,
    SHEET_BAND_PINK_FG,
    SHEET_BAND_YELLOW_BG,
    SHEET_BAND_YELLOW_FG,
    SHEET_BG,
    SHEET_BTN_BG,
    SHEET_BTN_HOVER,
    SHEET_CELL,
    SHEET_FULL_BG,
    SHEET_GRID,
    SHEET_HEAD_NAME_BG,
    SHEET_HEAD_NAME_FG,
    SHEET_MUTED,
    SHEET_TEXT,
    SHEET_TOTAL_FG,
    SUCCESS,
    TEXT,
    _changelog_metrics,
    _render_changelog,
)
from .updater import new_changelog_entries


def _apply_dark_titlebar(window):
    """Windows 10/11 启用深色标题栏（Toplevel 同样处理），失败静默跳过。"""
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        for attr in (20, 19):
            value = ctypes.c_int(1)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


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
    """属性对比表：1:1 还原官网「存档属性」表的配色与结构。

    配色全部取自截图逐像素取样（theme.SHEET_*）：即时块黄底、逐级块粉底、
    额外技能点橙底、满级 8 绿底、表头浅蓝、纯黑细网格；每人一列且数值用各自
    的主色（红/紫/蓝），末行给出合计。属性按官网原表顺序平铺，不再分组折叠，
    一屏从上到下扫完即可对比。
    """

    NAME_WIDTH = 208      # 「攻击距离（仅远程英雄）」11 字，留足边距
    PERSON_WIDTH = 96
    HEAD_HEIGHT = 1       # 表头行高由 padding 撑开
    ROW_PADY = 7          # 每行上下内边距，行高约 30px，与截图比例接近

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.title("属性对比")
        self.configure(bg=SHEET_BG)
        self.transient(master)
        self.minsize(360, 260)

        head = tk.Frame(self, bg=SHEET_BG, padx=S4, pady=S2)
        head.pack(fill="x")
        tk.Label(head, text="属性对比", bg=SHEET_BG, fg=SHEET_TEXT,
                 font=(FONT_UI, 14, "bold")).pack(side="left")
        tk.Button(
            head, text="刷新数据", command=self._refresh, font=(FONT_UI, 9),
            bg=SHEET_BTN_BG, fg=SHEET_TEXT, activebackground=SHEET_BTN_HOVER,
            activeforeground=SHEET_TEXT, relief="flat", bd=0, padx=10, pady=4,
            cursor="hand2",
        ).pack(side="right")
        tk.Label(
            head, text="绿底 = 满级 8 · 合计 = 已加点数总和", bg=SHEET_BG,
            fg=SHEET_MUTED, font=(FONT_UI, 9),
        ).pack(side="right", padx=(0, S3))

        body = tk.Frame(self, bg=SHEET_BG)
        body.pack(fill="both", expand=True, padx=S4, pady=(0, S2))
        self.canvas = tk.Canvas(body, bg=SHEET_BG, highlightthickness=0)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview,
                           style="Dark.Vertical.TScrollbar")
        sb.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=sb.set)
        # 滚轮必须绑在 Toplevel 层并返回 break：主窗口用 bind_all 处理滚轮，
        # 只绑 Canvas 时鼠标停在属性 Label 上会被全局处理器吞掉（R066）。
        self.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        # 表格容器底色用线色：格子之间留出的 1px 缝隙即网格线
        self.content = tk.Frame(self.canvas, bg=SHEET_GRID)
        self._content_win = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.content.bind(
            "<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        # 内容宽度取「可视宽」与「需求宽」的较大者：uniform 列宽会被最长的
        # 成员名（如「猪猪（自己）」）撑开，硬压到 e.width 会把最右列切掉。
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfig(
                self._content_win, width=max(e.width, self.content.winfo_reqwidth())),
        )

        bar = tk.Frame(self, bg=SHEET_BG, padx=S4, pady=S2)
        bar.pack(fill="x")
        tk.Button(
            bar, text="关闭", command=self.destroy, font=(FONT_UI, 10),
            bg=SHEET_BTN_BG, fg=SHEET_TEXT, activebackground=SHEET_BTN_HOVER,
            activeforeground=SHEET_TEXT, relief="flat", bd=0, padx=16, pady=5,
            cursor="hand2",
        ).pack(side="right")

        # 保留给测试与外部读取的两份结构：分组标题与逐行单元格
        self.group_labels = []
        self.property_rows = []
        self._reload()
        _apply_dark_titlebar(self)
        self.after(50, lambda: _apply_dark_titlebar(self))

    def _on_mousewheel(self, event):
        self.canvas.yview_scroll(-3 if event.delta > 0 else 3, "units")
        return "break"

    def _configure_cols(self, widget, count):
        """所有单元格放在同一个栅格里，列宽天然一致。

        成员列必须进同一个 uniform 组（weight 相同且 uniform 相同 → 大小严格
        按比例分配）：只给 minsize 的话，表头「猪猪（自己）」比「8」宽，Tk 会
        把表头那一列撑大，数据行仍是缩进后的宽度，逐列错位（R072）。
        """
        widget.columnconfigure(0, minsize=self.NAME_WIDTH, weight=0)
        for i in range(1, count):
            widget.columnconfigure(
                i, minsize=self.PERSON_WIDTH, weight=1, uniform="person",
            )

    def _grid_cell(self, row, col, text, bg, fg, bold=False, size=11,
                   anchor="center"):
        """在统一栅格上画一个单元格：黑底 Frame + 内缩 1px 的 Label = 网格线。"""
        cell = tk.Frame(self.content, bg=SHEET_GRID)
        cell.grid(row=row, column=col, sticky="nsew")
        label = tk.Label(
            cell, text=text, bg=bg, fg=fg, anchor=anchor, justify="left",
            font=(FONT_UI, size, "bold" if bold else "normal"),
            padx=S2, pady=self.ROW_PADY,
        )
        label.pack(fill="both", expand=True, padx=(0, 1), pady=(0, 1))
        return label

    def _reload(self):
        for w in self.content.winfo_children():
            w.destroy()
        self.group_labels = []
        self.property_rows = []

        people = list(self.app.identities)
        levels = []
        for person in people:
            raw = storage.load_snapshot(self.app.db_path, person["uid"], "info")
            try:
                info = json.loads(raw) if raw else {}
            except (TypeError, ValueError):
                info = {}
            levels.append(level_map(info))
        names = [p["name"] + ("（自己）" if p["is_self"] else "") for p in people]
        col_count = 1 + len(names)

        # 先按「列宽 × 人数」估一个宽度再布局；布局完用内容真实需求宽校正，
        # 因为成员名会撑宽 uniform 列，估算值可能偏小导致最右列被切。
        width = self.NAME_WIDTH + self.PERSON_WIDTH * len(names) + 72
        self._place_on_master(width)
        self._configure_cols(self.content, col_count)

        # 全部单元格放在同一个栅格（self.content）上：表头 / 26 个属性行 /
        # 合计行都是它的 row，列宽由一次 columnconfigure 决定，任何一行都不会
        # 因文字长短把某一列撑歪（R072）。
        row_idx = 0
        # 表头：属性名称（深紫底琥珀字）+ 各成员（深墨蓝底、各自主色、加粗）
        for c in range(col_count):
            if c == 0:
                bg, fg, text = SHEET_HEAD_NAME_BG, SHEET_HEAD_NAME_FG, "属性名称"
            else:
                bg, fg = SHEET_CELL, PERSON_COLORS[(c - 1) % len(PERSON_COLORS)]
                text = names[c - 1]
            self._grid_cell(row_idx, c, text, bg, fg, bold=True, size=12)
        row_idx += 1

        totals = [0] * len(names)
        for item in PROPERTY_ROWS:
            key, label, _group, _value, _unit, one_shot = item
            band = band_of(item)
            if band == BAND_ORANGE:
                name_bg, name_fg = SHEET_BAND_ORANGE_BG, SHEET_BAND_ORANGE_FG
            elif band == BAND_YELLOW:
                name_bg, name_fg = SHEET_BAND_YELLOW_BG, SHEET_BAND_YELLOW_FG
            else:
                name_bg, name_fg = SHEET_BAND_PINK_BG, SHEET_BAND_PINK_FG

            name_text = f"{label}  （%）" if _unit == "%" else label
            self._grid_cell(row_idx, 0, name_text, name_bg, name_fg)

            values = []
            for j, lm in enumerate(levels, start=1):
                level = lm.get(key, 0)
                totals[j - 1] += level
                if one_shot:
                    text = "" if level < PROPERTY_MAX_LEVEL else str(PROPERTY_MAX_LEVEL)
                else:
                    text = str(level) if level else ""
                filled = level >= PROPERTY_MAX_LEVEL
                # 满级只换深绿底，数字仍用各列自己的颜色
                cell_bg = SHEET_FULL_BG if filled else SHEET_CELL
                cell_fg = PERSON_COLORS[(j - 1) % len(PERSON_COLORS)]
                cell = self._grid_cell(row_idx, j, text, cell_bg, cell_fg,
                                       bold=True, size=13)
                values.append(cell)
            self.property_rows.append({
                "key": key, "label": label, "group": _group,
                "one_shot": one_shot, "values": values, "band": band,
            })
            row_idx += 1

        # 合计行：标签红字，数值与各成员列同色
        self._grid_cell(row_idx, 0, "合计：", SHEET_CELL, SHEET_TOTAL_FG, bold=True, size=12)
        self.total_cells = []
        for j, value in enumerate(totals, start=1):
            cell = self._grid_cell(row_idx, j, str(value), SHEET_CELL,
                                   PERSON_COLORS[(j - 1) % len(PERSON_COLORS)],
                                   bold=True, size=12)
            self.total_cells.append(cell)
        row_idx += 1

        # 行高交给行内容；每行等重（不 weight），行距由 Label 的 pady 撑开
        for r in range(row_idx):
            self.content.rowconfigure(r, weight=0)

        # 用真实需求宽校正窗口宽度：滚动条 10px + 左右各 S4 内边距
        self.update_idletasks()
        need = self.content.winfo_reqwidth() + 10 + S4 * 2
        if need > width:
            self._place_on_master(need)

        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _place_on_master(self, width):
        """窗口居中于主窗口，高度与主窗口一致（仅宽度按实际人数变化）。"""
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
        y = my + (mh - height) // 2
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")

    def _refresh(self):
        self.app.refresh()
        self.after(1200, self._reload)


class TaskWindow(tk.Toplevel):
    """每日任务详情：今日 1/2/3 星任务 + 按本地 task_bonus_log 汇总的任务日历。

    点击概览卡任意成员行的「任务 x 次」打开。任务详情按该成员自己的
    refreshToken 调 /api/daily-task/{uid}；日历直接查本地 SQLite，所以离线也有历史。
    日历格规则：3 次用普通灰字，0/1/2 次用红色加粗（与概览卡未做完醒目色一致）。
    """

    WIDTH = 880
    HEIGHT = 800
    DONE_COLOR = MUTED

    def __init__(self, master, app, uid, auto_load=True, today=None, task_loader=None):
        super().__init__(master)
        self.app = app
        self.uid = str(uid)
        self.person = next((p for p in app.identities if str(p["uid"]) == self.uid), None)
        self.person_name = (self.person or {}).get("name") or self.uid
        self.is_self = bool((self.person or {}).get("is_self"))
        self._task_loader = task_loader
        self._closed = False
        self._task_q = queue.Queue()
        self._task_seq = 0
        self._task_data = None
        self._task_error = None
        self._loading = bool(auto_load)
        self.task_rows = []
        self.cal_cells = []
        self._today = str(today or game_today_from(
            datetime.now(timezone.utc).isoformat(),
            app.tz_offset, app.day_start_hour,
        ))
        y, m, _d = (int(v) for v in self._today.split("-"))
        self._cal_year, self._cal_month = y, m

        self.title(f"每日任务 · {self.person_name}")
        self.configure(bg=BG)
        self.transient(master)
        self.resizable(False, False)

        head = tk.Frame(self, bg=BG, padx=S4, pady=S3)
        head.pack(fill="x")
        title_row = tk.Frame(head, bg=BG)
        title_row.pack(fill="x")
        tk.Frame(title_row, bg=ACCENT, width=3, height=20).pack(side="left", padx=(0, S2))
        suffix = "（自己）" if self.is_self else ""
        tk.Label(title_row, text=f"每日任务 · {self.person_name}{suffix}", bg=BG, fg=TEXT,
                 font=(FONT_UI, 14, "bold")).pack(side="left")
        tk.Label(head, text="今日 1/2/3 星任务 · 历史任务日历（本地 SQLite 记录）",
                 bg=BG, fg=MUTED, font=(FONT_UI, 9)).pack(anchor="w", pady=(S1, 0))
        btn_close = self._flat_button(title_row, "关闭", self.destroy)
        btn_close.pack(side="right")
        btn_refresh = self._flat_button(title_row, "刷新任务", self._load_tasks)
        btn_refresh.pack(side="right", padx=(0, S2))
        tk.Frame(self, bg=LINE, height=1).pack(fill="x")

        # ---------- 今日任务 ----------
        today_box = tk.Frame(self, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        today_box.pack(fill="x", padx=S4, pady=(S3, S2))
        today_head = tk.Frame(today_box, bg=PANEL)
        today_head.pack(fill="x", padx=S3, pady=(S2, S2))
        tk.Label(today_head, text="今日任务", bg=PANEL, fg=TEXT,
                 font=(FONT_UI, 11, "bold")).pack(side="left")
        self.lbl_today_stat = tk.Label(
            today_head, text=f"本地记录今日 {int(app.today_tasks.get(self.uid, 0))} 次",
            bg=PANEL, fg=MUTED, font=(FONT_UI, 9, "bold"),
        )
        self.lbl_today_stat.pack(side="right")
        tk.Frame(today_box, bg=LINE, height=1).pack(fill="x")
        self.today_rows_frame = tk.Frame(today_box, bg=PANEL, padx=S3, pady=S2)
        self.today_rows_frame.pack(fill="x")

        # ---------- 任务日历 ----------
        cal_head = tk.Frame(self, bg=BG, padx=S4, pady=S2)
        cal_head.pack(fill="x")
        tk.Label(cal_head, text="任务日历", bg=BG, fg=TEXT,
                 font=(FONT_UI, 11, "bold")).pack(side="left")
        controls = tk.Frame(cal_head, bg=BG)
        controls.pack(side="right")
        self._flat_button(controls, "‹", lambda: self._shift_month(-1), width=2).pack(side="left")
        self.lbl_month = tk.Label(
            controls, text="", bg=BG, fg=TEXT, font=(FONT_UI, 10, "bold"), width=12,
        )
        self.lbl_month.pack(side="left", padx=S2)
        self._flat_button(controls, "›", lambda: self._shift_month(1), width=2).pack(side="left")
        self._flat_button(controls, "本月", self._go_current_month).pack(side="left", padx=(S2, 0))
        tk.Label(
            cal_head, text="3 次灰色 · 0/1/2 次红色", bg=BG, fg=MUTED,
            font=(FONT_UI, 9),
        ).pack(side="left", padx=(S3, 0))

        cal_wrap = tk.Frame(self, bg=BG, padx=S4, pady=S3)
        cal_wrap.pack(fill="both", expand=True)
        self.cal_grid = tk.Frame(cal_wrap, bg=BG)
        self.cal_grid.pack(fill="both", expand=True)
        for col, name in enumerate(("一", "二", "三", "四", "五", "六", "日")):
            self.cal_grid.columnconfigure(col, weight=1, uniform="task-cal")
            tk.Label(
                self.cal_grid, text=name, bg=PANEL_SOFT, fg=MUTED,
                font=(FONT_UI, 9, "bold"), pady=3,
            ).grid(row=0, column=col, sticky="ew", padx=2, pady=(0, 2))
        self._render_calendar()
        self._render_today_tasks()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._center_on_master()
        _apply_dark_titlebar(self)
        self.after(50, lambda: _apply_dark_titlebar(self))
        if auto_load:
            self._load_tasks()

    # ---------- 按钮 / 关闭 ----------
    def _flat_button(self, parent, text, command, width=None):
        kw = {}
        if width is not None:
            kw["width"] = width
        return tk.Button(
            parent, text=text, command=command, font=(FONT_UI, 9),
            bg=PANEL_SOFT, fg=TEXT, activebackground=BTN_HOVER,
            activeforeground=TEXT, relief="flat", bd=0, padx=10, pady=4,
            cursor="hand2", **kw,
        )

    def _center_on_master(self):
        try:
            self.update_idletasks()
            master = self.master
            mw = master.winfo_width()
            mh = master.winfo_height()
            if mw <= 1:
                mw = master.winfo_reqwidth()
            if mh <= 1:
                mh = master.winfo_reqheight()
            width = self.WIDTH
            # 今日任务行数随接口变化（候选 + 已完成），高度按实际内容收缩/展开，
            # 同时不超过屏幕可用高度，避免已完成任务多时把日历底部裁掉。
            want = max(self.HEIGHT, self.winfo_reqheight())
            height = min(want, max(640, self.winfo_screenheight() - 100))
            x = master.winfo_rootx() + max(0, (mw - width) // 2)
            y = master.winfo_rooty() + max(0, (mh - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            self.geometry(f"{self.WIDTH}x{self.HEIGHT}")

    def destroy(self):
        self._closed = True
        if getattr(self.app, "_task_window", None) is self:
            self.app._task_window = None
        super().destroy()

    # ---------- 今日任务取数 ----------
    def _load_tasks(self):
        if self._closed:
            return
        self._task_seq += 1
        seq = self._task_seq
        self._loading = True
        self._task_error = None
        self._render_today_tasks()
        fetcher = self.app.fetchers.get(self.uid, self.app.fetcher)
        loader = self._task_loader or fetcher.fetch_daily_task
        q = self._task_q

        def work():
            try:
                data = loader()
                q.put((seq, data, None))
            except Exception as e:  # noqa: BLE001 子线程收集错误交给主线程展示
                q.put((seq, None, e))

        threading.Thread(target=work, daemon=True, name=f"daily-task-{self.uid}").start()
        self.after(60, self._poll_task_result)

    def _poll_task_result(self):
        if self._closed:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            seq, data, err = self._task_q.get_nowait()
        except queue.Empty:
            self.after(80, self._poll_task_result)
            return
        if seq != self._task_seq:
            self.after(20, self._poll_task_result)
            return
        if err is not None:
            self._apply_task_data(None, self._error_text(err))
        else:
            self._apply_task_data(data, None)

    @staticmethod
    def _error_text(err):
        code = getattr(err, "code", None)
        if code == 403:
            return "该账号无权查看每日任务（需要本人登录凭证）"
        if code == 404:
            return "每日任务接口暂不可用"
        text = str(err).strip() or err.__class__.__name__
        return text

    def _apply_task_data(self, data, error):
        """主线程写入接口结果并重绘今日任务区（测试可直接调用）。"""
        self._loading = False
        self._task_error = error
        self._task_data = data if isinstance(data, dict) else None
        if self._closed:
            return
        self._render_today_tasks()
        self._center_on_master()

    def _make_task_row(self, task, done=False):
        parent = self.today_rows_frame
        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="x", pady=(0, S2))
        badge = tk.Label(
            frame, text=star_label(task.get("star")), bg=PANEL_SOFT, fg=ACCENT,
            font=(FONT_UI, 9, "bold"), width=9, pady=4,
        )
        badge.pack(side="left", padx=(0, S3))
        mid = tk.Frame(frame, bg=PANEL)
        mid.pack(side="left", fill="x", expand=True)
        desc_text = format_task_description(task, getattr(self.app, "heroes", {}))
        desc = tk.Label(
            mid, text=desc_text, bg=PANEL, fg=TEXT, font=(FONT_UI, 10),
            anchor="w", justify="left", wraplength=560,
        )
        desc.pack(anchor="w")
        reward = tk.Label(
            mid, text=reward_text(task), bg=PANEL, fg=MUTED, font=(FONT_UI, 9),
            anchor="w",
        )
        reward.pack(anchor="w", pady=(1, 0))
        status = tk.Label(
            frame, text="已完成" if done else "未完成", bg=PANEL,
            fg=SUCCESS if done else DANGER, font=(FONT_UI, 9, "bold"),
        )
        status.pack(side="right", padx=(S2, 0))
        self.task_rows.append({
            "task": task, "done": bool(done), "frame": frame,
            "badge": badge, "desc": desc, "reward": reward, "status": status,
        })
        return frame

    def _render_today_tasks(self):
        if self._closed:
            return
        for w in self.today_rows_frame.winfo_children():
            w.destroy()
        self.task_rows = []
        local_cnt = int(self.app.today_tasks.get(self.uid, 0) or 0)
        if self._loading:
            tk.Label(
                self.today_rows_frame, text="正在加载今日任务…", bg=PANEL, fg=MUTED,
                font=(FONT_UI, 10), anchor="w",
            ).pack(anchor="w", pady=S2)
            self.lbl_today_stat.configure(
                text=f"本地记录今日 {local_cnt} 次", fg=MUTED,
            )
            return
        if self._task_error:
            row = tk.Frame(self.today_rows_frame, bg=PANEL)
            row.pack(fill="x", pady=S1)
            tk.Label(
                row, text=f"今日任务加载失败：{self._task_error}", bg=PANEL,
                fg=DANGER, font=(FONT_UI, 10), anchor="w", justify="left",
                wraplength=620,
            ).pack(side="left", fill="x", expand=True)
            self._flat_button(row, "重试", self._load_tasks).pack(side="right")
            self.lbl_today_stat.configure(
                text=f"本地记录今日 {local_cnt} 次", fg=MUTED,
            )
            return
        data = self._task_data or {}
        cands = candidate_tasks(data)
        done = completed_tasks(data)
        count = len(done) if data else local_cnt
        stat_fg = MUTED if count >= 3 else DANGER
        self.lbl_today_stat.configure(
            text=f"今日已完成 {count} 次 · 候选 {len(cands)} 个", fg=stat_fg,
        )
        for task in cands:
            self._make_task_row(task, done=False)
        if done:
            tk.Label(
                self.today_rows_frame, text="今日已完成", bg=PANEL, fg=MUTED,
                font=(FONT_UI, 9, "bold"), anchor="w",
            ).pack(anchor="w", pady=(S1, S1))
            for task in done:
                self._make_task_row(task, done=True)
        if not cands and not done:
            text = "今日没有候选任务" if data else "尚未获取到今日任务"
            tk.Label(
                self.today_rows_frame, text=text, bg=PANEL, fg=MUTED,
                font=(FONT_UI, 10), anchor="w",
            ).pack(anchor="w", pady=S2)

    # ---------- 任务日历 ----------
    def _shift_month(self, delta):
        total = self._cal_year * 12 + (self._cal_month - 1) + int(delta)
        self._cal_year, m0 = divmod(total, 12)
        self._cal_month = m0 + 1
        self._render_calendar()

    def _go_current_month(self):
        y, m, _d = (int(v) for v in self._today.split("-"))
        self._cal_year, self._cal_month = y, m
        self._render_calendar()

    def _render_calendar(self):
        if self._closed:
            return
        for w in self.cal_grid.winfo_children():
            info = w.grid_info()
            if info and int(info.get("row", 0)) >= 1:
                w.destroy()
        self.cal_cells = []
        self.lbl_month.configure(text=f"{self._cal_year} 年 {self._cal_month} 月")
        start, end = month_bounds(self._cal_year, self._cal_month)
        counts = storage.task_counts_between(self.app.db_path, self.uid, start, end)
        weeks = month_calendar(self._cal_year, self._cal_month)
        for r, week in enumerate(weeks, start=1):
            self.cal_grid.rowconfigure(r, minsize=58)
            for c, day in enumerate(week):
                if day == 0:
                    tk.Frame(self.cal_grid, bg=BG).grid(
                        row=r, column=c, sticky="nsew", padx=2, pady=2,
                    )
                    continue
                ds = f"{self._cal_year:04d}-{self._cal_month:02d}-{day:02d}"
                count = int(counts.get(ds, 0) or 0)
                future = ds > self._today
                is_today = ds == self._today
                border = ACCENT if is_today else LINE
                cell = tk.Frame(self.cal_grid, bg=PANEL,
                                highlightbackground=border, highlightthickness=1)
                cell.grid(row=r, column=c, sticky="nsew", padx=2, pady=2)
                day_fg = ACCENT if is_today else (FAINT if future else MUTED)
                tk.Label(
                    cell, text=str(day), bg=PANEL, fg=day_fg,
                    font=(FONT_UI, 8, "bold"), anchor="w",
                ).pack(anchor="w", padx=S1, pady=(S1, 0))
                if future:
                    state = "future"
                    text = " "
                    fg, font = FAINT, (FONT_UI, 9)
                elif count >= 3:
                    state = "done"
                    text = f"任务 {count} 次"
                    fg, font = self.DONE_COLOR, (FONT_UI, 9)
                else:
                    state = "alert"
                    text = f"任务 {count} 次"
                    fg, font = DANGER, (FONT_UI, 10, "bold")
                lbl = tk.Label(
                    cell, text=text, bg=PANEL, fg=fg, font=font, anchor="w",
                )
                lbl.pack(anchor="w", padx=S1, pady=(2, S2))
                self.cal_cells.append({
                    "date": ds, "day": day, "count": count,
                    "state": state, "cell": cell, "label": lbl,
                })
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
