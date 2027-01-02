"""界面设计 token、主题切换与通用绘制工具（细线、更新日志文本排版）。

两套主题共用同一组 token 名称：
- dark  ：原有 Tokyo Night 风格墨蓝暗色（黑灰），保留不变；
- light ：干净的白板浅色主题，白底深字、蓝色强调。
运行中切主题时同步更新本模块与已导入 token 的模块级变量，再刷新 ttk 样式
与现有 tk 控件的颜色，所有已打开窗口即时换肤、无需重启。
"""

import math
import sys
import tkinter as tk
from tkinter import ttk


# ================= 界面主题 token =================
DARK_THEME = {
    # 页面与表面
    "BG": "#16161e",          # 页面底（深墨蓝黑）
    "PANEL": "#1a1b26",       # 一级表面：指标区 / 表格 / 区块
    "PANEL_SOFT": "#24283b",  # 二级表面：表头 / 输入框 / 斑马纹
    "LINE": "#2f3549",        # 描边与 1px 分隔线
    "BORDER_STRONG": "#4a5779",  # 四大区域外框：比内部细线更亮更粗，清楚划分上1/上2/左/右
    # 自己的账号所在整行：深皇家蓝高亮底（只在下方统计/战绩表使用，顶部概览卡不高亮）
    "SELF_ROW_BG": "#263a66",
    "SELF_ROW_BG_ALT": "#293d69",
    # 文字层级
    "TEXT": "#c0caf5",        # 主文字（柔白偏蓝）
    "MUTED": "#9aa5ce",       # 次要文字
    "FAINT": "#7d87b0",       # 三级文字（仍满足小字 4.5:1 对比度）
    # 强调与语义色
    "ACCENT": "#e0af68",      # 唯一强调色：关键动作、焦点、高亮数值
    "ACCENT_HOVER": "#ecc67a",
    "ACCENT_SOFT": "#3b3248",  # 强调色低饱和深底：标签 / 进度 / 辅助态
    "SUCCESS": "#9ece6a",
    "FULL": "#f2c57c",        # 满级/缺口高亮字：柔和琥珀金，三人统一
    "FULL_BG": "#3f3428",     # 满级单元格底色：深金，和亮字成对，一眼可辨
    "DANGER": "#f7768e",
    "WARN": "#e0af68",        # 待办/未签到提醒（深色沿用原琥珀强调色）
    "GOLD": "#e0af68",
    # 控件状态
    "BTN_HOVER": "#2a2f44",
    "BTN_PRESSED": "#343b55",
    "BADGE_ALERT_BG": "#3a2430",     # 有新版本时徽章的暗红底
    "BADGE_ALERT_HOVER": "#4d2c3a",
    # 属性对比表（官网存档属性表的深色版）
    "SHEET_BG": "#16161e",
    "SHEET_CELL": "#1a1b26",
    "SHEET_GRID": "#2f3549",
    "SHEET_TEXT": "#c0caf5",
    "SHEET_MUTED": "#9aa5ce",
    "SHEET_HEAD_NAME_BG": "#3b3248",
    "SHEET_HEAD_NAME_FG": "#e0af68",
    "SHEET_BAND_YELLOW_BG": "#3f3428",
    "SHEET_BAND_YELLOW_FG": "#f2c57c",
    "SHEET_BAND_PINK_BG": "#3a2430",
    "SHEET_BAND_PINK_FG": "#f5a9b8",
    "SHEET_BAND_ORANGE_BG": "#4a3324",
    "SHEET_BAND_ORANGE_FG": "#e0af68",
    "SHEET_FULL_BG": "#2f4a34",
    "SHEET_TOTAL_FG": "#f7768e",
    "SHEET_BTN_BG": "#24283b",
    "SHEET_BTN_HOVER": "#2a2f44",
    "PERSON_COLORS": ("#f7768e", "#c792ea", "#82aaff"),
}

LIGHT_THEME = {
    # 白板浅色：GitHub Primer Light 配色体系——雾白画布 #f6f8fa、纯白面板、
    # 中性灰蓝描边 #d0d7de，主强调色用克制的链接蓝 #0969da，语义色
    # 统一采用 GitHub 的 success/attention/danger/done 低饱和色阶。
    "BG": "#f6f8fa",          # 画布底：极浅冷灰，与纯白卡面拉开层次
    "PANEL": "#ffffff",       # 一级表面：卡片 / 表格 / 面板
    "PANEL_SOFT": "#eaeef2",  # 二级表面：表头、页签、输入框、斑马纹、次按钮
    "LINE": "#d0d7de",        # 1px 描边与分隔线
    "BORDER_STRONG": "#8c959f",  # 四大区域外框：中灰实线，白板里也能一眼看出分区边界
    # 自己的账号整行：极淡的晴空蓝，保持白板通透感，文字仍用深墨色
    "SELF_ROW_BG": "#eff6ff",
    "SELF_ROW_BG_ALT": "#f8fbff",
    # 文字层级：深墨主字 + 蓝灰次字 + 三级灰字（在表头灰底也满足 4.5:1）
    "TEXT": "#1f2328",
    "MUTED": "#4c5661",
    "FAINT": "#5f6b7a",
    # 强调与语义色：蓝色只给主操作/当前页签/关键数字，警告改用琥珀
    "ACCENT": "#0969da",
    "ACCENT_HOVER": "#0860ca",
    "ACCENT_SOFT": "#ddf4ff",
    "SUCCESS": "#1a7f37",
    "FULL": "#bc4c00",
    "FULL_BG": "#fff1e5",
    "DANGER": "#cf222e",
    "WARN": "#9a6700",
    "GOLD": "#bc4c00",
    # 控件状态：浅灰按钮底、悬停加深一档，按下回到描边灰
    "BTN_HOVER": "#dfe5ec",
    "BTN_PRESSED": "#d0d7de",
    "BADGE_ALERT_BG": "#ffebe9",
    "BADGE_ALERT_HOVER": "#ffd8d3",
    # 属性对比表（白板版）：保留黄/粉/橙语义分带，但统一成低饱和 GitHub 色阶
    "SHEET_BG": "#f6f8fa",
    "SHEET_CELL": "#ffffff",
    "SHEET_GRID": "#d0d7de",
    "SHEET_TEXT": "#1f2328",
    "SHEET_MUTED": "#4c5661",
    "SHEET_HEAD_NAME_BG": "#ddf4ff",
    "SHEET_HEAD_NAME_FG": "#0550ae",
    "SHEET_BAND_YELLOW_BG": "#fff8c5",
    "SHEET_BAND_YELLOW_FG": "#7d4e00",
    "SHEET_BAND_PINK_BG": "#ffeef8",
    "SHEET_BAND_PINK_FG": "#a1256b",
    "SHEET_BAND_ORANGE_BG": "#fff1e5",
    "SHEET_BAND_ORANGE_FG": "#953800",
    "SHEET_FULL_BG": "#dafbe1",
    "SHEET_TOTAL_FG": "#cf222e",
    "SHEET_BTN_BG": "#f6f8fa",
    "SHEET_BTN_HOVER": "#eaeef2",
    "PERSON_COLORS": ("#cf222e", "#8250df", "#0969da"),
}

THEMES = {"dark": DARK_THEME, "light": LIGHT_THEME}
THEME_LABELS = {"dark": "黑灰", "light": "白板"}
CURRENT_THEME = "dark"

# 把当前（默认黑灰）主题 token 暴露为模块级名称，兼容现有 from .theme import XXX
globals().update(DARK_THEME)

# 排版与间距 token：统一字体族、3 级字号、8pt 基准网格
FONT_UI = "Microsoft YaHei UI"
FONT_NUM = "Consolas"          # 数字等宽，指标与表格对齐
S1, S2, S3, S4, S5 = 4, 8, 12, 16, 24  # spacing scale

# 所有持有 token 绑定的业务模块：切换主题时同步更新其模块级变量
_TOKEN_MODULES = (
    "dota_stats.ui_build",
    "dota_stats.ui_render",
    "dota_stats.ui_version",
    "dota_stats.windows",
    "dota_stats.app_core",
    "app",
)


def current_palette():
    return dict(THEMES[CURRENT_THEME])


def is_dark():
    return CURRENT_THEME == "dark"


def set_theme(name):
    """切换全局主题 token，返回新主题字典供调用方做控件级换肤。"""
    global CURRENT_THEME
    name = name if name in THEMES else "dark"
    CURRENT_THEME = name
    palette = dict(THEMES[name])
    globals().update(palette)
    for mod_name in _TOKEN_MODULES:
        mod = sys.modules.get(mod_name)
        if mod is None:
            continue
        for key, value in palette.items():
            if hasattr(mod, key):
                try:
                    setattr(mod, key, value)
                except (AttributeError, TypeError):
                    pass
    return palette


def color_map(old_palette, new_palette):
    """按 token 角色把旧颜色映射成新颜色；同一旧颜色多角色冲突时以主色为准。

    属性对比表的特殊分带色在切换后会由 PropertyWindow._reload() 按新 token
    重建，因此主色角色优先不会被次要同色 token 覆盖。
    """
    mapping = {}
    for key, old in old_palette.items():
        if key == "PERSON_COLORS":
            continue
        new = new_palette.get(key)
        if isinstance(old, str) and isinstance(new, str) and old.lower() != new.lower():
            mapping.setdefault(old.lower(), new)
    for old, new in zip(old_palette.get("PERSON_COLORS", ()),
                        new_palette.get("PERSON_COLORS", ())):
        if old.lower() != new.lower():
            mapping.setdefault(old.lower(), new)
    return mapping


_TK_COLOR_OPTIONS = (
    "background", "foreground", "activebackground", "activeforeground",
    "disabledforeground", "selectcolor", "highlightbackground",
    "highlightcolor", "insertbackground", "selectbackground",
    "selectforeground", "fieldbackground", "troughcolor", "inactivebackground",
)


def recolor_widget_tree(widget, cmap):
    """递归把现有 tk 控件（含已打开的 Toplevel）颜色换到新主题。

    ttk 控件由样式统一驱动，跳过；Text 的 tag 前景/背景色一并迁移。
    """
    if not cmap:
        return

    def map_value(value):
        if not isinstance(value, str):
            return None
        return cmap.get(value.lower())

    def walk(w):
        try:
            is_ttk = isinstance(w, ttk.Widget)
        except Exception:
            is_ttk = False
        if not is_ttk:
            try:
                keys = set(w.keys())
            except Exception:
                keys = set()
            updates = {}
            for opt in _TK_COLOR_OPTIONS:
                if opt not in keys:
                    continue
                try:
                    value = w.cget(opt)
                except Exception:
                    continue
                new = map_value(value)
                if new and new.lower() != str(value).lower():
                    updates[opt] = new
            if updates:
                try:
                    w.configure(**updates)
                except Exception:
                    pass
            try:
                if w.winfo_class() == "Text":
                    for tag in w.tag_names():
                        for opt in ("foreground", "background", "selectbackground"):
                            try:
                                value = w.tag_cget(tag, opt)
                            except Exception:
                                continue
                            new = map_value(value)
                            if new and new.lower() != str(value).lower():
                                try:
                                    w.tag_configure(tag, **{opt: new})
                                except Exception:
                                    pass
            except Exception:
                pass
        try:
            children = w.winfo_children()
        except Exception:
            children = []
        for child in children:
            walk(child)

    walk(widget)


def apply_titlebar(window, dark=True):
    """Windows 10/11 标题栏跟随主题（深色 1 / 浅色 0），失败静默跳过。"""
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        for attr in (20, 19):
            value = ctypes.c_int(1 if dark else 0)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def _divider(parent, side="top", color=None, pad=0):
    """1px 分隔线：tkinter 没有 border-color，用无子控件的 Frame 精确模拟。"""
    color = LINE if color is None else color
    line = tk.Frame(parent, bg=color, height=1 if side in ("top", "bottom") else 0,
                    width=1 if side in ("left", "right") else 0)
    line.pack(side=side, fill="y" if side in ("left", "right") else "x",
              padx=(pad, 0) if side == "left" else 0)
    return line


# ================= 更新日志 / 版本提示窗 =================
CHANGELOG_TEXT_WIDTH = 76      # 单行可容纳的半角显示宽度（中文按 2 计）
CHANGELOG_MAX_LINES = 16       # 超过则固定高度并启用滚动条


def _display_width(text):
    return sum(2 if ord(c) > 127 else 1 for c in str(text))


def _changelog_lines(entries):
    """结构化行：('version', 版本号, 日期) / ('item', 说明) / ('blank', '')。"""
    rows = []
    for e in entries or []:
        rows.append(("version", f"v{e.get('version', '?')}", e.get("date") or ""))
        for item in e.get("items") or []:
            rows.append(("item", item))
        rows.append(("blank", ""))
    return rows or [("item", "暂无更新内容")]


def _changelog_metrics(entries):
    """按内容估算 Text 高度（行数）与是否需要滚动条，避免固定 460px 大空白。"""
    lines = 0
    for row in _changelog_lines(entries):
        lines += (max(1, math.ceil(_display_width(row[1]) / CHANGELOG_TEXT_WIDTH))
                  if row[0] == "item" else 1)
    return max(5, min(lines, CHANGELOG_MAX_LINES)), lines > CHANGELOG_MAX_LINES


def _render_changelog(text, entries):
    """版本行高亮、条目悬挂缩进，避免用空格模拟列表造成的断行错位。"""
    text.configure(state="normal")
    text.delete("1.0", "end")
    for row in _changelog_lines(entries):
        kind, value = row[0], row[1]
        if kind == "version":
            text.insert("end", value, "version")
            if len(row) > 2 and row[2]:
                text.insert("end", "    " + row[2], "date")
            text.insert("end", "\n")
        elif kind == "item":
            text.insert("end", "•  ", ("item", "bullet"))
            text.insert("end", value + "\n", "item")
        else:
            text.insert("end", "\n", "blank")
    text.configure(state="disabled")
