"""纯业务计算：游戏日、时长、战绩排序键与会员/勇士等级公式。"""

import math
from datetime import datetime, timedelta, timezone


# ================= 数据处理 =================
def get_game_date(utc_str, tz, start_hour):
    """按 start_hour 点为界划分游戏日，返回 YYYY-MM-DD"""
    dt = datetime.fromisoformat(utc_str.replace("Z", "+00:00")).astimezone(tz)
    if dt.hour < start_hour:
        dt -= timedelta(days=1)
    return dt.strftime("%Y-%m-%d")


def local_time_str(utc_str, tz):
    dt = datetime.fromisoformat(utc_str.replace("Z", "+00:00")).astimezone(tz)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def fmt_duration(sec):
    m, s = divmod(int(sec or 0), 60)
    return f"{m}:{s:02d}"


def fmt_gap(value):
    """概览卡「距 N 级还差」的缺口数值：4 位及以上不带千分位逗号。

    这个数字已经在 18 号大字号里，逗号会挤占宽度、也割裂数字本身；
    1000 以上统一写成 6642 / 52000 这样连写。
    """
    try:
        n = int(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{n:,}" if abs(n) < 1000 else str(n)


# ================= 战绩表排序键 =================
def _difficulty_sort_key(r):
    """N1~N8 按难度数字排，「自定义」排在数字难度之后。"""
    d = r.get("difficulty", "")
    if d.startswith("N") and d[1:].isdigit():
        return (0, int(d[1:]))
    return (1, 0)


# 用原始数值排序，不用带千分位/单位的显示字符串
SORT_KEYS = {
    "time": lambda r: r.get("time", ""),
    "who": lambda r: r.get("who", ""),
    "difficulty": _difficulty_sort_key,
    "party": lambda r: 1 if r.get("party") else 0,
    "hero": lambda r: r.get("hero", ""),
    "duration": lambda r: r.get("durationSec", 0),
    "bp": lambda r: r.get("battlePoints", 0),
    "level": lambda r: r.get("level", 0),
    "kda": lambda r: (r.get("kills", 0) + r.get("assists", 0)) / max(r.get("deaths", 0), 1),
    "lh": lambda r: r.get("lastHits", 0),
    "gold": lambda r: r.get("gold", 0),
    "hdmg": lambda r: r.get("heroDamage", 0),
    "tdmg": lambda r: r.get("damageTaken", 0),
    "tower": lambda r: r.get("towerKills", 0),
    "eff": lambda r: r["eff"] if r.get("eff") is not None
    else match_efficiency(r.get("battlePoints"), r.get("taskBonus"), r.get("durationSec")),
}


# ================= 勇士积分拆包（每日任务奖励识别） =================
# 公式来自游戏源码 game-end-point.ts：单场战斗分 score + 时间分 timePoints，
# 先乘难度倍率与胜负倍率、四舍五入得 baseBattlePoints，再乘组队行为分倍率
# 得 matchPoints；每日任务奖励（60 / 80 / 100）在其后直接相加，不参与倍率。
# 所以 battlePoints = matchPoints + taskBonus，taskBonus ∈ {0, 60, 80, 100}。
DIFFICULTY_MULT = {1: 1.2, 2: 1.4, 3: 1.6, 4: 1.8, 5: 2.0, 6: 2.2, 7: 2.3, 8: 2.4}
TASK_BONUS_CHOICES = (0, 60, 80, 100)
# 组队行为分倍率：1.1 / 1.0 / 0.8 / 0.5（单排恒为 1.0）
CONDUCT_MULTS = (1.1, 1.0, 0.8, 0.5)


def _js_round(x):
    """对齐 JS Math.round（.5 向正无穷进位），Python 的 round 是银行家舍入。"""
    return math.floor(x + 0.5)


def _num(m, key):
    try:
        return float(m.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def battle_score(match):
    """单场战斗分（game-end-point.ts CalculatePlayerScore 的四舍五入结果）。"""
    return _js_round(
        math.sqrt(_num(match, "kills")) * 1.6
        - math.sqrt(_num(match, "deaths")) * 0.6
        + math.sqrt(_num(match, "assists")) * 1.6
        + min(30, math.sqrt(_num(match, "heroDamage")) / 200)
        + min(30, math.sqrt(_num(match, "damageTaken")) / 80)
        + min(30, math.sqrt(_num(match, "healing")) / 60)
        + math.sqrt(_num(match, "towerKills")) * 3
        + min(25, math.sqrt(_num(match, "stuns")) / 3)
    )


def task_bonus(match, duration_sec, battle_points):
    """反推这把勇士积分里含的每日任务奖励：0 / 60 / 80 / 100。

    只有获胜且未掉线的对局才结算任务（源码 dailyTaskEligible）；
    组队局（assists > 0 视为组队）行为分倍率可能吃 1.1/0.8/0.5，单排恒为 1.0。
    无法还原（早期版本公式差异等）时保守返回 0。
    """
    if not match.get("win") or match.get("isDisconnected"):
        return 0
    diff = match.get("difficulty")
    if diff not in DIFFICULTY_MULT:
        return 0
    bp = int(battle_points or 0)
    sec = int(duration_sec or 0)
    if bp <= 0:
        return 0
    score = battle_score(match)
    time_points = _js_round(math.sqrt(sec / 60) * 3) if sec > 0 else 0
    cms = CONDUCT_MULTS if _num(match, "assists") > 0 else (1.0,)
    for time_mult in (1.0, 0.5, 0.0):
        raw = max(0, _js_round((score + time_points * time_mult) * DIFFICULTY_MULT[diff]))
        for cm in cms:
            match_points = max(0, _js_round(raw * cm))
            rest = bp - match_points
            if rest in TASK_BONUS_CHOICES:
                return rest
    return 0


def is_party(match):
    """这把是否组队（多人房）。

    接口不返回房间人数，只能用助攻反推：源码里 isTeamGame = 房间内真人 ≥ 2，
    只有组队局才乘行为分倍率（1.1 / 0.8 / 0.5），单排恒为 1.0。
    实测本机 50 场：assists=0 的 20 场勇士积分全部能用「单排 1.0」精确还原；
    assists>0 的 30 场没有任何一场能用 1.0 还原（必吃 1.1/0.8/0.5），
    所以 assists>0 ⇒ 组队、assists=0 ⇒ 单人，口径与 task_bonus 一致。
    """
    return _num(match, "assists") > 0


def match_efficiency(battle_points, bonus, duration_sec):
    """单场效率 = 扣掉任务奖励后的勇士积分 / 小时；时长为 0 时返回 0。"""
    sec = int(duration_sec or 0)
    if sec <= 0:
        return 0.0
    return (int(battle_points or 0) - int(bonus or 0)) / (sec / 3600)


# ================= 等级经验规则 =================
# 首个升级需 1000 经验，之后每升一级所需经验递增 step。
# base 是「游戏显示等级」里对应 1000 经验的那一级起点，用于和网站接口对齐：
#   会员 step=50  base=1  → 20→21 需 1950（接口 memberNextLevelPoint）
#   勇士 step=100 base=10 → 71→72 需 7100（接口 seasonNextLevelPoint）
MEMBER_STEP, MEMBER_BASE = 50, 1
WARRIOR_STEP, WARRIOR_BASE = 100, 10


def level_need(level, step, base):
    """level → level+1 所需经验"""
    return 1000 + step * (level - base)


def level_cum(level, step, base):
    """1 级 0 经验 → level 级 的累计经验"""
    n = max(0, level - 1)
    return 1000 * n + step * (n * (n + 1) // 2 - base * n)


def level_from_exp(total, step, base):
    """由累计经验反推当前等级（游戏显示口径）"""
    lv = 1
    while lv < 100000 and level_cum(lv + 1, step, base) <= total:
        lv += 1
    return lv


# ================= 个人等级 / 周年庆签到 =================
def total_level(season_level, member_level):
    """个人等级 = 勇士等级 + 会员等级；任一项缺失则视为未知（返回 None）。"""
    if season_level is None or member_level is None:
        return None
    try:
        return int(season_level) + int(member_level)
    except (TypeError, ValueError):
        return None


def pending_point_text(useable_level):
    """属性未加点提示：info.useableLevel ≥ 1 → 「（N 点还没加）」。

    0 / 缺失 / 非法值返回 None（界面不显示，保持占位行高）。
    """
    if useable_level is None:
        return None
    try:
        n = int(useable_level)
    except (TypeError, ValueError):
        return None
    return f"（{n} 点还没加）" if n > 0 else None


def member_expire_text(info):
    """会员到期日：info.member.expireDateString → YYYY-MM-DD（原样截取）。

    接口 member.enable=False 表示会员未开通，返回空串；enable 缺省视为启用；
    没有 member / expireDateString 时返回 None（界面显示占位符）。
    """
    if not isinstance(info, dict):
        return None
    member = info.get("member")
    if not isinstance(member, dict):
        return None
    if member.get("enable") is False:
        return ""
    raw = member.get("expireDateString")
    if not raw:
        return None
    return str(raw).strip()[:10]


# 签到板上算作「积分」的奖励类型；memberDays / resetVoucher 是道具，不计入合计
CHECKIN_POINT_TYPES = ("season", "member")


def checkin_summary(board):
    """周年庆签到板（checkInBoard）→ (本期已签到积分合计, 今日是否已签到)。

    flips 是本期（当前自然月）逐日翻出的奖励：type=season/member 的 amount 是
    积分，prize 里是会员天数 / 重置券等非积分奖励，不参与相加。板子缺失或字段
    残缺时返回 (None, None)，由界面显示占位符而不是 0。
    """
    if not isinstance(board, dict):
        return None, None
    points = 0
    for flip in board.get("flips") or []:
        if not isinstance(flip, dict) or flip.get("type") not in CHECKIN_POINT_TYPES:
            continue
        try:
            points += int(flip.get("amount") or 0)
        except (TypeError, ValueError):
            continue
    checked = board.get("checkedToday")
    return points, (bool(checked) if checked is not None else None)


# 今日这一格翻到道具时（4/12/20/28 等日子）显示什么，避免「今日 0 分」
CHECKIN_PRIZE_TEXT = {"memberDays": "会员 {n} 天", "resetVoucher": "重置券 {n} 张"}


def checkin_today_gain(board, today=None):
    """「今天」这一格翻出的奖励 → (文案, 是否积分)，文案不含「今日」前缀。

    签到板按 00:00 UTC 重置，day 就是 UTC 日期；today 缺省取当前 UTC 日期。
    找不到今天的格子时（时区边界 / 接口补数）退回板上最后一格，保证已签到时
    一定有内容可显示。今天还没签到或板子缺失返回 (None, False)。
    """
    if not isinstance(board, dict) or not board.get("checkedToday"):
        return None, False
    flips = [f for f in (board.get("flips") or [])
             if isinstance(f, dict) and f.get("day")]
    if not flips:
        return None, False
    if today is None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    pick = next((f for f in reversed(flips) if str(f.get("day")) == str(today)), None)
    if pick is None:
        pick = max(flips, key=lambda f: str(f.get("day")))
    if pick.get("type") in CHECKIN_POINT_TYPES:
        try:
            return f"{int(pick.get('amount') or 0):,} 分", True
        except (TypeError, ValueError):
            return None, False
    prize = pick.get("prize") or {}
    label = CHECKIN_PRIZE_TEXT.get(prize.get("type"))
    if not label:
        return None, False
    return label.format(n=prize.get("amount") or 1), False
