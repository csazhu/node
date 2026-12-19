"""属性加点表：与网站 / 游戏同一套 26 项属性，按官网表格顺序展示。

接口 /api/player/{uid}/info?include=member,property 返回
properties: [{"name": ..., "level": ...}]，只列 level>0 的属性。
"""

PROPERTY_MAX_LEVEL = 8

# (接口属性名, 中文名, 分组, 每级数值, 单位, 是否一次点满)
# 顺序与官网「存档属性」表一致：先移动/免疫等即时块，再逐级成长块，最后额外技能点。
PROPERTY_ROWS = (
    ("property_cooldown_percentage", "冷却时间", "即时", 4, "%", False),
    ("property_movespeed_bonus_constant", "移动速度", "即时", 25, "", False),
    ("property_ignore_movespeed_limit", "无视移速上限", "即时", 1, "", True),
    ("property_slow_immune", "减速免疫", "即时", 1, "", True),
    ("property_cannot_miss", "克敌机先", "即时", 1, "", True),
    ("property_flying", "飞行状态", "即时", 1, "", True),
    ("property_bonus_vision", "额外视野", "即时", 50, "", False),
    ("property_aoe_bonus_constant_stacking", "作用范围", "即时", 15, "", False),
    ("property_health_regen_percentage", "最大生命回复", "即时", 0.3, "%", False),
    ("property_mana_regen_total_percentage", "最大魔法回复", "即时", 0.3, "%", False),
    ("property_cast_range_bonus_stacking", "施法距离", "逐级", 25, "", False),
    ("property_spell_amplify_percentage", "技能增强", "逐级", 5, "%", False),
    ("property_status_resistance_stacking", "状态抗性", "逐级", 4, "%", False),
    ("property_evasion_constant", "闪避", "逐级", 4, "%", False),
    ("property_magical_resistance_bonus", "魔法抗性", "逐级", 4, "%", False),
    ("property_incoming_damage_percentage", "伤害减免", "逐级", 4, "%", False),
    ("property_attack_range_bonus", "攻击距离（仅远程英雄）", "逐级", 25, "", False),
    ("property_physical_armor_bonus", "物理护甲", "逐级", 5, "", False),
    ("property_preattack_bonus_damage", "攻击力", "逐级", 15, "", False),
    ("property_attackspeed_bonus_constant", "攻击速度", "逐级", 15, "", False),
    ("property_stats_strength_bonus", "力量", "逐级", 10, "", False),
    ("property_stats_agility_bonus", "敏捷", "逐级", 10, "", False),
    ("property_stats_intellect_bonus", "智力", "逐级", 15, "", False),
    ("property_lifesteal", "攻击吸血", "逐级", 10, "%", False),
    ("property_spell_lifesteal", "技能吸血", "逐级", 8, "%", False),
    ("property_skill_points_bonus", "额外技能点", "逐级", 0.5, "", False),
)


# 加点窗口按三类展示：即时生效 / 逐级成长 / 一次点满的特殊能力。
PROPERTY_GROUPS = ("即时生效", "逐级成长", "特殊能力")

# 参考表（官网存档属性）的底色分带：即时块黄、逐级块粉、额外技能点橙。
# 满级 8 的数值格另用绿色，与分带无关，见 theme.SHEET_FULL_BG。
BAND_YELLOW, BAND_PINK, BAND_ORANGE = "yellow", "pink", "orange"


def band_of(row):
    """属性行 → 底色分带（yellow / pink / orange），用于还原官网表格配色。"""
    key = row[0]
    if key == "property_skill_points_bonus":
        return BAND_ORANGE
    return BAND_YELLOW if row[2] == "即时" else BAND_PINK


def property_group(row):
    """按属性行（PROPERTY_ROWS 的一项）归类，供分组展示使用。"""
    _key, _label, group, _value, _unit, one_shot = row
    return "特殊能力" if one_shot else ("即时生效" if group == "即时" else "逐级成长")


def grouped_rows():
    """返回 [(组名, 该组属性行)]，保持 PROPERTY_ROWS 原始顺序。"""
    return [(g, [r for r in PROPERTY_ROWS if property_group(r) == g])
            for g in PROPERTY_GROUPS]


def level_map(info):
    """把 info 快照里的 properties 数组整理成 name -> level。"""
    out = {}
    for item in (info or {}).get("properties") or []:
        if isinstance(item, dict) and item.get("name"):
            try:
                out[str(item["name"])] = int(item.get("level") or 0)
            except (TypeError, ValueError):
                continue
    return out


def display_level(key, level, one_shot):
    """展示等级：一次点满的属性只有「已激活 / —」两态。"""
    if one_shot:
        return "已激活" if level >= PROPERTY_MAX_LEVEL else "—"
    return str(level)
