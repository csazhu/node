"""任务奖励识别（拆包勇士积分）与效率列的纯计算回归测试。"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dota_stats import domain  # noqa: E402
from dota_stats.network import DataFetcher  # noqa: E402


def match(**kw):
    base = {
        "kills": 100, "deaths": 0, "assists": 0, "heroDamage": 0, "damageTaken": 0,
        "healing": 0, "towerKills": 0, "stuns": 0, "difficulty": 8, "durationSec": 600,
        "win": True, "isDisconnected": False, "battlePoints": 60,
    }
    base.update(kw)
    return base


class TestTaskBonus(unittest.TestCase):
    def test_identifies_all_bonus_tiers(self):
        # score=round(10*1.6)=16, time=round(sqrt(10)*3)=9, N8 2.4 胜 → 60
        self.assertEqual(domain.task_bonus(match(), 600, 60), 0)
        self.assertEqual(domain.task_bonus(match(), 600, 120), 60)
        self.assertEqual(domain.task_bonus(match(), 600, 140), 80)
        self.assertEqual(domain.task_bonus(match(), 600, 160), 100)

    def test_loss_and_disconnect_never_have_bonus(self):
        self.assertEqual(domain.task_bonus(match(win=False), 600, 130), 0)
        self.assertEqual(domain.task_bonus(match(isDisconnected=True), 600, 160), 0)

    def test_team_conduct_multiplier_is_unwrapped(self):
        # 组队（assists>0）行为分 1.1：score=18, time=9 → raw=round(27*2.4)=65 → 72
        m = match(assists=1)
        raw = domain._js_round((domain.battle_score(m) + 9) * 2.4)
        mp = domain._js_round(raw * 1.1)
        self.assertEqual(domain.task_bonus(m, 600, mp + 100), 100)
        self.assertEqual(domain.task_bonus(m, 600, mp), 0)

    def test_unknown_inputs_fall_back_to_zero(self):
        self.assertEqual(domain.task_bonus(match(difficulty=None), 600, 160), 0)
        self.assertEqual(domain.task_bonus(match(), 600, 0), 0)
        self.assertEqual(domain.task_bonus(match(), 600, 77), 0)

    def test_daily_task_progress(self):
        self.assertEqual(domain.daily_task_progress(0), (0, 3, False))
        self.assertEqual(domain.daily_task_progress(1), (1, 2, False))
        self.assertEqual(domain.daily_task_progress(3), (3, 0, True))
        self.assertEqual(domain.daily_task_progress(4), (4, 0, True))

    def test_efficiency_deducts_task_bonus(self):
        self.assertAlmostEqual(domain.match_efficiency(160, 100, 600), 360.0)
        self.assertAlmostEqual(domain.match_efficiency(120, 60, 1800), 120.0)
        self.assertEqual(domain.match_efficiency(100, 0, 0), 0.0)

    def test_rows_carry_bonus_and_efficiency(self):
        f = DataFetcher({"userId": "1", "tzOffset": 8, "gameDayStartHour": 8}, {})
        raw = dict(match(endedAt="2026-12-01T00:00:00Z", heroName="npc_dota_hero_nevermore",
                         battlePoints=160, level=1, lastHits=1, totalGoldEarned=1,
                         awaken=0, version="v5.80"))
        rows, _, _ = f.derive_rows_days({"matches": [raw]})
        r = rows[0]
        self.assertEqual(r["taskBonus"], 100)
        self.assertAlmostEqual(r["eff"], 360.0)
        self.assertAlmostEqual(domain.SORT_KEYS["eff"](r), 360.0)

    def test_eff_sort_key_falls_back_when_missing(self):
        r = {"battlePoints": 120, "taskBonus": 60, "durationSec": 1800}
        self.assertAlmostEqual(domain.SORT_KEYS["eff"](r), 120.0)

    def test_days_efficiency_deducts_each_match_bonus(self):
        """每日统计效率与战绩表同口径：逐场扣实际任务奖励，不再扣固定 300。"""
        f = DataFetcher({"userId": "1", "tzOffset": 8, "gameDayStartHour": 8}, {})
        base = dict(match(heroName="npc_dota_hero_nevermore", level=1, lastHits=1,
                          totalGoldEarned=1, awaken=0, version="v5.80"),
                    endedAt="2026-12-01T00:00:00Z")
        with_bonus = dict(base, battlePoints=160)   # 60 + 100 任务
        no_bonus = dict(base, endedAt="2026-12-01T02:00:00Z", battlePoints=60)
        _, days, _ = f.derive_rows_days({"matches": [with_bonus, no_bonus]})
        d = days[0]
        self.assertEqual(d["count"], 2)
        self.assertEqual(d["points"], 220)
        self.assertAlmostEqual(d["eff"], 120 / (1200 / 3600), places=4)


if __name__ == "__main__":
    unittest.main()
