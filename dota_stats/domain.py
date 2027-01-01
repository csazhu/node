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
# 每日任务奖励每天最多结算 3 场（与游戏每日任务上限一致，库内实测每天 ≤3 场）
TASK_DAILY_MAX = 3
# 组队行为分倍率：1.1 / 1.0 / 0.8 / 0.5（单排恒为 1.0）
CONDUCT_MULTS = (1.1, 1.0, 0.8, 0.5)


def daily_task_progress(count, max_count=TASK_DAILY_MAX):
    """按当日已拿任务奖励的场次算进度，返回 (已做次数, 还差次数, 是否做完)。"""
    n = max(0, int(count or 0))
    done = n >= max_count
    return n, (0 if done else max_count - n), done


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


def party_solutions(match, battle_points=None, duration_sec=None):
    """穷举能精确还原本场勇士积分的 (timeMult, conductMult, taskBonus) 组合。

    严格照 game-end-point.ts / game-end.ts，全程只有**两次**取整：
        score    = Math.round(数据分)                          // CalculatePlayerScore
        time     = Math.round(sqrt(分钟)*3) * timeMult          // GetGameTimePoints
        base     = Math.max(0, Math.round((score+time) * 难度 × 胜负))
                                                        // CalculatePlayerBattlePoints
        matchPt  = Math.max(0, Math.round(base * 行为分倍率))
        bp       = matchPt + 任务奖励
    注意「难度 × 胜负」在**同一次** round 里（源码先 points=basePoints*diff，
    再 Math.round(points*winMultiplier)），拆成两次 round 会让败局整体偏 1 分，
    表现为本来能还原的败局变成无解——回测 409 场里有 4 场就是这么丢的。
    timeMult 由参战率决定（1 / 0.5 / 0 三档），掉线恒为 0；
    行为分倍率：单排恒 1.0，组队按行为分取 1.1 / 1.0 / 0.8 / 0.5。
    battle_points / duration_sec 用于覆盖 dict 里的同名字段（库列优先）。
    返回 set，元素为 (time_mult, conduct_mult, task_bonus)；空集表示公式对不上。
    """
    diff = match.get("difficulty")
    if diff not in DIFFICULTY_MULT:
        return set()
    raw_bp = match.get("battlePoints") if battle_points is None else battle_points
    raw_sec = match.get("durationSec") if duration_sec is None else duration_sec
    bp = int(raw_bp or 0)
    sec = int(raw_sec or 0)
    if bp <= 0:
        return set()
    score = battle_score(match)
    time_points = _js_round(math.sqrt(sec / 60) * 3) if sec > 0 else 0
    win_mult = 1.0 if match.get("win") else 0.5
    # 掉线不给时间分（源码 CalculatePlayerBattlePoints）
    time_mults = (0.0,) if match.get("isDisconnected") else (1.0, 0.5, 0.0)
    # 只有获胜且未掉线才结算每日任务（源码 dailyTaskEligible）
    bonus_ok = bool(match.get("win")) and not match.get("isDisconnected")
    out = set()
    for time_mult in time_mults:
        base = max(0, _js_round((score + time_points * time_mult)
                                * DIFFICULTY_MULT[diff] * win_mult))
        for cm in CONDUCT_MULTS:
            rest = bp - max(0, _js_round(base * cm))
            if rest in TASK_BONUS_CHOICES and (rest == 0 or bonus_ok):
                out.add((time_mult, cm, rest))
    return out


def party_of(match):
    """判定这把是否组队，返回 (是否组队, 依据, 行为分倍率)。

    源码 isTeamGame = 房间内真人 ≥ 2，只有组队局才乘行为分倍率（1.1/0.8/0.5），
    单排恒 1.0。所以「单排倍率 1.0 无法还原本场勇士积分」就是组队的**排除性证明**，
    比助攻可靠——塔杀等队友收获也可能计入助攻，assists=0 并不等于单人。
    依据（第三项）：
      "bp"       只用积分反推即可确定，倍率唯一
      "bp_multi" 积分反推把候选缩到同一类（全组队或全单人），仍确定
      "assists"  积分反推出现「组队/单人都成立」，退化为助攻兜底
      "unknown"  公式对不上（老版本差异等），只能按助攻兜底
    第三项返回反推到的行为分倍率；歧义或无法判定时返回 None。
    """
    sols = party_solutions(match)
    cms = {cm for _tm, cm, _bonus in sols}
    if not cms:
        return _num(match, "assists") > 0, "unknown", None
    solo_ok = 1.0 in cms
    party_ok = bool(cms - {1.0})
    if party_ok and not solo_ok:
        # 1.0 还原不出来 ⇒ 必吃组队倍率 ⇒ 确凿组队
        return True, ("bp" if len(cms) == 1 else "bp_multi"), (cms.pop() if len(cms) == 1 else None)
    if solo_ok and not party_ok:
        return False, "bp", 1.0
    # 组队/单人都能解释：退化为助攻兜底（本机 74 场里仅 1 场）
    return _num(match, "assists") > 0, "assists", None


def is_party(match):
    """这把是否组队；判定口径见 party_of。

    库里已落库的判定（fetch_matches 注入的 "party" 键）优先，保证界面
    与库内口径永远一致；没注入时才现算。
    """
    if isinstance(match.get("party"), bool):
        return match["party"]
    return party_of(match)[0]


def task_bonus(match, duration_sec, battle_points):
    """反推这把勇士积分里含的每日任务奖励：0 / 60 / 80 / 100。

    只有获胜且未掉线的对局才结算任务（源码 dailyTaskEligible）。
    行为分倍率按 party_of 的推导结果取，不再用助攻猜：
    能唯一确定倍率时直接用，歧义/无法判定时把 4 个倍率全试一遍（取首个命中，
    结果与旧口径一致但不再依赖助攻假设）。无法还原时保守返回 0。
    """
    if not match.get("win") or match.get("isDisconnected"):
        return 0
    bp = int(battle_points or 0)
    sec = int(duration_sec or 0)
    if bp <= 0:
        return 0
    sols = party_solutions(match, battle_points, sec)
    if sols:
        # 任务奖励在所有可行解里必须一致，否则说明反推不唯一，保守取 0
        bonuses = {bonus for _tm, _cm, bonus in sols}
        if len(bonuses) == 1:
            return bonuses.pop()
        return 0
    # 公式对不上（老版本差异）：退回旧的宽松尝试，避免整段效率统计塌成 0
    diff = match.get("difficulty")
    if diff not in DIFFICULTY_MULT:
        return 0
    score = battle_score(match)
    time_points = _js_round(math.sqrt(sec / 60) * 3) if sec > 0 else 0
    for time_mult in (1.0, 0.5, 0.0):
        base = max(0, _js_round((score + time_points * time_mult) * DIFFICULTY_MULT[diff]
                                * (1.0 if match.get("win") else 0.5)))
        for cm in CONDUCT_MULTS:
            rest = bp - max(0, _js_round(base * cm))
            if rest in TASK_BONUS_CHOICES:
                return rest
    return 0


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


# 会员每日签到固定奖励 100 积分（接口 checkIn.memberPoint.dailyPoint 领取前为 100，
# 领取后归 0）；仅在接口已领完不再给出当日面额时作入库/展示兜底。
MEMBER_DAILY_POINT = 100


def member_active(info):
    """会员是否有效：info.member.enable 为 False 表示未开通，缺 member 也按未知处理。"""
    if not isinstance(info, dict):
        return False
    member = info.get("member")
    if not isinstance(member, dict):
        return False
    return member.get("enable") is not False


def member_checkin_state(info):
    """info.checkIn.memberPoint → 会员每日签到待领/补签状态。

    接口字段：dailyPoint（今日可领积分，>0 表示今日未领；领取后为 0）、
    catchUpDays / catchUpPoint（漏签补领天数与积分，最多 7 天）。
    同一 POST /api/player/{uid}/check-in 同时完成今日领取与补签，无额外参数。
    缺失 checkIn.memberPoint 返回 None。
    """
    if not isinstance(info, dict):
        return None
    check_in = info.get("checkIn")
    if not isinstance(check_in, dict):
        return None
    mp = check_in.get("memberPoint")
    if not isinstance(mp, dict):
        return None

    def _int(v):
        try:
            return int(v or 0)
        except (TypeError, ValueError):
            return 0

    daily = _int(mp.get("dailyPoint"))
    active = member_active(info)
    return {
        "active": active,
        "dailyPoint": daily,
        "catchUpDays": _int(mp.get("catchUpDays")),
        "catchUpPoint": _int(mp.get("catchUpPoint")),
        "claimable": bool(active and daily > 0),
    }


def member_checkin_text(point):
    """会员每日签到已领文案：绿色小字「今日100分」，无积分返回 None。"""
    try:
        n = int(point or 0)
    except (TypeError, ValueError):
        n = 0
    return f"今日{n}分" if n > 0 else None


# 签到板上算作「积分」的奖励类型；memberDays / resetVoucher 是道具，不计入合计
CHECKIN_POINT_TYPES = ("season", "member")

# 本期签到板总格数：prizes.at 最大 28（4/12/20/28 是道具日），翻满 28 天即封顶
CHECKIN_FULL_DAYS = 28


def checkin_full(board):
    """本期签到板是否已翻满（28 天）。满后今日未签到不再算「待办」，界面改灰字。

    板子缺失返回 None（未知），由界面显示占位符；flips 按 day 去重计数，
    接口补数造成的重复日期不会虚增天数。
    """
    if not isinstance(board, dict):
        return None
    days = {
        str(flip.get("day"))
        for flip in (board.get("flips") or [])
        if isinstance(flip, dict) and flip.get("day")
    }
    return len(days) >= CHECKIN_FULL_DAYS


def _checkin_point_parts(flip):
    """积分格 → (season/member, 积分数量)；道具格 / 非积分格返回 None。

    接口有两种积分格结构：普通翻牌是顶层 {type, amount}；节日/元旦大奖
    是 {prize: {type: 'season' | 'member', amount}}（如 2027-01-01 的
    2000 勇士积分），后者也必须算作签到积分与今日奖励。
    """
    if not isinstance(flip, dict):
        return None
    ftype = flip.get("type")
    if ftype in CHECKIN_POINT_TYPES:
        raw = flip.get("amount")
        ptype = ftype
    else:
        prize = flip.get("prize")
        if not isinstance(prize, dict) or prize.get("type") not in CHECKIN_POINT_TYPES:
            return None
        raw = prize.get("amount")
        ptype = prize.get("type")
    try:
        amount = int(raw or 0)
    except (TypeError, ValueError):
        amount = 0
    return str(ptype), amount


def checkin_summary(board):
    """签到板（checkInBoard）→ (本期已签到积分合计, 今日是否已签到)。

    flips 是本期（当前自然月）逐日翻出的奖励：普通积分格与节日大奖的
    prize.type=season/member 都计入积分；会员天数 / 重置券等道具不计入。
    板子缺失或字段残缺时返回 (None, None)，由界面显示占位符而不是 0。
    """
    if not isinstance(board, dict):
        return None, None
    points = 0
    for flip in board.get("flips") or []:
        parts = _checkin_point_parts(flip)
        if parts is None:
            continue
        points += parts[1]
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
    parts = _checkin_point_parts(pick)
    if parts is not None:
        return f"{parts[1]:,} 分", True
    prize = pick.get("prize") or {}
    label = CHECKIN_PRIZE_TEXT.get(prize.get("type"))
    if not label:
        return None, False
    return label.format(n=prize.get("amount") or 1), False


def checkin_flip_for_day(board, day):
    """签到板上指定日期（YYYY-MM-DD）的格子；没有返回 None。"""
    if not isinstance(board, dict):
        return None
    for flip in reversed(board.get("flips") or []):
        if isinstance(flip, dict) and str(flip.get("day")) == str(day):
            return flip
    return None


def checkin_reward(flip):
    """签到板一格 → (奖励类型, 数量, 文案, 计入签到积分)。

    积分格（season / member）按 amount 计分并显示「N 分」；道具格
    （prize，如 memberDays / resetVoucher）不计入积分，显示「会员 N 天」
    「重置券 N 张」。空/非法格返回 ("", 0, "", 0)。
    """
    if not isinstance(flip, dict):
        return "", 0, "", 0
    parts = _checkin_point_parts(flip)
    if parts is not None:
        ptype, amount = parts
        return ptype, amount, f"{amount:,} 分", amount
    ftype = flip.get("type")
    prize = flip.get("prize") if isinstance(flip.get("prize"), dict) else {}
    ptype = str(prize.get("type") or ftype or "")
    try:
        amount = int(prize.get("amount") or flip.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    label = CHECKIN_PRIZE_TEXT.get(ptype)
    text = label.format(n=amount or 1) if label else ptype
    return ptype, amount, text, 0
