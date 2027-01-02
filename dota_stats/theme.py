"""界面设计 token 与通用绘制工具（细线、更新日志文本排版）。"""

import math
import tkinter as tk




# ================= 界面 / 设计系统 =================
# 设计 DNA：暗色「竞技数据终端」，采用 Tokyo Night 风格墨蓝中性面 + 唯一琥珀强调色，
# 用表面亮度、细分隔线与字体层级建立秩序，不用阴影/渐变/卡片套卡片。
# 色彩角色遵循 60-30-10：中性底 60%、文字与描边 30%、强调色 10%。
BG = "#16161e"          # 页面底（深墨蓝黑）
PANEL = "#1a1b26"       # 一级表面：指标区 / 表格 / 区块
PANEL_SOFT = "#24283b"  # 二级表面：表头 / 输入框 / 斑马纹
# 自己的账号所在整行：深皇家蓝高亮底（只在下方统计/战绩表使用，顶部概览卡不再高亮），
# 饱和度高、亮度克制，文字与琥珀/绿色数字保持清晰对比，避免发亮发雾（R077）。
SELF_ROW_BG = "#263a66"
SELF_ROW_BG_ALT = "#293d69"
LINE = "#2f3549"        # 描边与 1px 分隔线
TEXT = "#c0caf5"        # 主文字（柔白偏蓝）
MUTED = "#9aa5ce"       # 次要文字
FAINT = "#7d87b0"       # 三级文字（仍满足小字 4.5:1 对比度）
ACCENT = "#e0af68"      # 唯一强调色：关键动作、焦点、高亮数值
ACCENT_HOVER = "#ecc67a"
ACCENT_SOFT = "#3b3248" # 强调色低饱和深底：标签 / 进度 / 辅助态
SUCCESS = "#9ece6a"
FULL = "#f2c57c"        # 满级/缺口高亮字：柔和琥珀金，三人统一
FULL_BG = "#3f3428"     # 满级单元格底色：深金，和亮字成对，一眼可辨
DANGER = "#f7768e"
GOLD = "#e0af68"
# clam 主题默认把按钮 hover 背景映射成近白色 (#eeebe7)，深色界面必须整体
# 覆盖状态映射；只 style.configure 改不掉 active 状态，会变成白底白字。
BTN_HOVER = "#2a2f44"
BTN_PRESSED = "#343b55"
BADGE_ALERT_BG = "#3a2430"     # 有新版本时徽章的暗红底
BADGE_ALERT_HOVER = "#4d2c3a"

# ================= 属性对比表（深色墨蓝主题 + 语义分带） =================
# 暗色界面下不再用官网白底表格：普通格与窗口统一为墨蓝深色面，
# 保留黄色 = 即时生效组、粉色 = 逐级成长组、橙色 = 额外技能点、绿色 = 满级 8。
SHEET_BG = BG                     # 窗口底（表格周围）
SHEET_CELL = PANEL                # 普通单元格 / 未加点：与主界面表格同款深墨蓝
SHEET_GRID = LINE                 # 1px 网格线
SHEET_TEXT = TEXT                 # 标题 / 主文字
SHEET_MUTED = MUTED               # 说明文字
SHEET_HEAD_NAME_BG = ACCENT_SOFT  # 「属性名称」表头深紫底
SHEET_HEAD_NAME_FG = ACCENT       # 表头琥珀字
SHEET_BAND_YELLOW_BG = "#3f3428"  # 即时生效组：深金底
SHEET_BAND_YELLOW_FG = "#f2c57c"
SHEET_BAND_PINK_BG = "#3a2430"    # 逐级成长组：暗玫红底
SHEET_BAND_PINK_FG = "#f5a9b8"
SHEET_BAND_ORANGE_BG = "#4a3324"  # 额外技能点：深橙底
SHEET_BAND_ORANGE_FG = "#e0af68"
SHEET_FULL_BG = "#2f4a34"         # 满级 8 的深绿底
SHEET_TOTAL_FG = DANGER           # 「合计：」红字
SHEET_BTN_BG = PANEL_SOFT
SHEET_BTN_HOVER = BTN_HOVER
# 三列数值各自的颜色（暗底亮色版）：SNiper 红 / 猪猪 紫 / 归海 蓝（按列顺序循环）
PERSON_COLORS = ("#f7768e", "#c792ea", "#82aaff")

# 排版与间距 token：统一字体族、3 级字号、8pt 基准网格
FONT_UI = "Microsoft YaHei UI"
FONT_NUM = "Consolas"          # 数字等宽，指标与表格对齐
S1, S2, S3, S4, S5 = 4, 8, 12, 16, 24  # spacing scale


def _divider(parent, side="top", color=LINE, pad=0):
    """1px 分隔线：tkinter 没有 border-color，用无子控件的 Frame 精确模拟。"""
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
