"""每日任务：接口响应整理、中文任务描述与任务日历周历。

接口 GET /api/daily-task/{uid} 返回：
  candidates      今日候选任务（含 star 1/2/3、metric、target、rewardSeasonPoint）
  completedTasks  今日已完成任务
  history         历史每天已完成任务与 seasonPoint（仅辅助展示）
  dayId           服务器游戏日 YYYYMMDD
任务奖励 60 / 80 / 100 对应 1 / 2 / 3 星；日历次数来自本地 task_bonus_log。
"""

import calendar


STAR_LABELS = {1: "★ 1 星", 2: "★★ 2 星", 3: "★★★ 3 星"}
_METRIC_LABELS = {
    "damage_taken": "承受伤害",
    "hero_damage": "英雄伤害",
    "roshan_kills": "击杀肉山",
    "total_gold_earned": "获得金币",
    "kills": "击杀英雄",
    "tower_kills": "摧毁防御塔",
    "stun_duration": "眩晕时长",
    "last_hits": "正补",
    "healing": "治疗量",
}


def _int(value, default=0):
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


def hero_display_name(task, heroes=None):
    """npc_dota_hero_arc_warden → 中文英雄名（优先用项目 heroes.json）。"""
    raw = str((task or {}).get("heroName") or "").strip()
    if not raw:
        return ""
    key = raw.replace("npc_dota_hero_", "")
    return (heroes or {}).get(key, key)


def star_label(star):
    return STAR_LABELS.get(_int(star), f"{_int(star)} 星")


def reward_text(task):
    return f"奖励 +{_int((task or {}).get('rewardSeasonPoint'))} 勇士积分"


def format_task_description(task, heroes=None):
    """把接口的 metric/target/heroName 转换成一句可读的中文任务描述。"""
    task = task or {}
    metric = str(task.get("metric") or "")
    target = _int(task.get("target"))
    hero = hero_display_name(task, heroes)
    scope = str(task.get("scope") or "")
    is_hero = scope == "personal_hero" or bool(hero)
    prefix = f"使用 {hero} " if is_hero else ""
    if metric == "damage_taken":
        body = f"承受 {target:,} 点伤害"
    elif metric == "hero_damage":
        body = f"造成 {target:,} 点英雄伤害"
    elif metric == "roshan_kills":
        body = f"击杀肉山 {target} 次"
    elif metric == "total_gold_earned":
        body = f"获得 {target:,} 金币"
    elif metric == "kills":
        body = f"击杀 {target} 名英雄"
    elif metric == "tower_kills":
        body = f"摧毁 {target} 座防御塔"
    elif metric == "stun_duration":
        body = f"眩晕敌方 {target} 秒"
    elif metric == "last_hits":
        body = f"正补 {target} 次"
    elif metric == "healing":
        body = f"治疗 {target:,} 点生命"
    else:
        label = _METRIC_LABELS.get(metric, metric or "完成任务")
        body = f"{label} 达到 {target:,}"
    return prefix + body


def candidate_tasks(payload):
    """今日候选任务按 1 星 → 3 星排序；返回副本列表，不改接口原对象。"""
    rows = [dict(t) for t in ((payload or {}).get("candidates") or [])
            if isinstance(t, dict)]
    return sorted(rows, key=lambda t: (_int(t.get("star"), 99),
                                       str(t.get("taskId") or "")))


def completed_tasks(payload):
    rows = [dict(t) for t in ((payload or {}).get("completedTasks") or [])
            if isinstance(t, dict)]
    return sorted(rows, key=lambda t: (_int(t.get("star"), 99),
                                       str(t.get("taskId") or "")))


def month_calendar(year, month):
    """返回周一开头的月历周列表；0 表示空位。"""
    return calendar.Calendar(firstweekday=0).monthdayscalendar(int(year), int(month))


def month_bounds(year, month):
    last = calendar.monthrange(int(year), int(month))[1]
    return f"{int(year):04d}-{int(month):02d}-01", f"{int(year):04d}-{int(month):02d}-{last:02d}"


def game_today_from(now_utc_iso, tz_offset=8, start_hour=8):
    """供测试/窗口复用：按游戏日口径把 UTC 时间换算成 YYYY-MM-DD。"""
    # 延迟导入避免循环：storage 已依赖 domain，这里直接自己算，不引 storage
    from datetime import datetime, timedelta, timezone
    dt = datetime.fromisoformat(str(now_utc_iso).replace("Z", "+00:00")).astimezone(
        timezone(timedelta(hours=int(tz_offset)))
    )
    if dt.hour < int(start_hour):
        dt -= timedelta(days=1)
    return dt.strftime("%Y-%m-%d")
