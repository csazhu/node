"""组队判定（勇士积分反推）与落库字段的回归测试。

判定依据不是助攻：源码 isTeamGame = 房间真人 ≥ 2，只有组队局才乘行为分
倍率 1.1/0.8/0.5，单排恒 1.0。所以「1.0 还原不出本场积分」就是组队的排除性证明。
"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import storage  # noqa: E402
from dota_stats import domain  # noqa: E402


def base_match(**kw):
    """score = round(sqrt(100)*1.6) = 16；time = round(sqrt(10)*3) = 9。"""
    m = {
        "kills": 100, "deaths": 0, "assists": 0, "heroDamage": 0, "damageTaken": 0,
        "healing": 0, "towerKills": 0, "stuns": 0, "difficulty": 8, "durationSec": 600,
        "win": True, "isDisconnected": False, "battlePoints": 60,
        "endedAt": "2026-12-01T00:00:00Z",
    }
    m.update(kw)
    return m


def points_for(m, cm=1.0, time_mult=1.0, bonus=0):
    """按源码顺序算 battlePoints：「难度 × 胜负」在同一次 round 里，别拆两次。"""
    score = domain.battle_score(m)
    tp = domain._js_round((m["durationSec"] / 60) ** 0.5 * 3)
    win_mult = 1.0 if m["win"] else 0.5
    base = domain._js_round((score + tp * time_mult)
                            * domain.DIFFICULTY_MULT[m["difficulty"]] * win_mult)
    return max(0, domain._js_round(max(0, base) * cm)) + bonus


class TestPartyOf(unittest.TestCase):
    def test_solo_when_only_one_multiplier_fits(self):
        """积分只能用 1.0 还原 → 单人，依据 bp。"""
        m = base_match(battlePoints=0)
        m["battlePoints"] = points_for(m, 1.0)
        is_party, src, cm = domain.party_of(m)
        self.assertFalse(is_party)
        self.assertEqual(src, "bp")
        self.assertEqual(cm, 1.0)

    def test_party_when_one_point_zero_cannot_fit(self):
        """1.0 还原不出、1.1 能还原 → 组队（确凿排除）。"""
        m = base_match(battlePoints=0)
        m["battlePoints"] = points_for(m, 1.1)
        is_party, src, cm = domain.party_of(m)
        self.assertTrue(is_party)
        self.assertEqual(src, "bp")
        self.assertEqual(cm, 1.1)

    def test_assists_alone_does_not_decide(self):
        """核心回归：assists>0 但积分只能用 1.0 还原时，必须判单人。

        塔杀等队友收益也会计入助攻，助攻不能当唯一依据。
        """
        m = base_match(battlePoints=0, assists=30)
        m["battlePoints"] = points_for(m, 1.0)
        is_party, src, _cm = domain.party_of(m)
        self.assertFalse(is_party, "assists>0 不应再直接判组队")
        self.assertEqual(src, "bp")

    def test_zero_assists_can_still_be_party(self):
        """assists=0 但积分吃组队倍率 → 组队，说明助攻不能反推单人。"""
        m = base_match(battlePoints=0, assists=0)
        m["battlePoints"] = points_for(m, 1.1)
        is_party, src, _cm = domain.party_of(m)
        self.assertTrue(is_party)
        self.assertEqual(src, "bp")

    def test_ambiguous_falls_back_to_assists(self):
        """组队/单人都能解释时退化为助攻兜底，依据标 assists、倍率留空。"""
        m = base_match(battlePoints=0, assists=5)
        # 找一组 1.0 与 0.5 都能还原的积分（构造不出来时跳过该断言）
        fitted = [bp for bp in range(1, 4000)
                  if _fits_both(m, bp)]
        if not fitted:
            self.skipTest("构造不出双解样本")
        m["battlePoints"] = fitted[0]
        is_party, src, cm = domain.party_of(m)
        self.assertEqual(src, "assists")
        self.assertTrue(is_party)
        self.assertIsNone(cm)

    def test_unknown_difficulty_marks_unknown(self):
        m = base_match(difficulty=None, assists=2)
        self.assertEqual(domain.party_of(m), (True, "unknown", None))

    def test_loss_rounding_still_solvable(self):
        """败局回归：难度×胜负必须落在同一次 round 里。

        源码是 points = basePoints * 难度; Math.round(points * 胜负)。
        若拆成两次 round（先 round 难度、再 round 胜负），败局会整体偏 1 分，
        表现为「本来能还原的败局变成无解」——旧库 409 场里丢了 4 场。
        """
        m = base_match(battlePoints=0, win=False, kills=11, deaths=10,
                       durationSec=1271, assists=0)
        m["battlePoints"] = points_for(m, 1.0)
        self.assertTrue(domain.party_solutions(m), "败局必须能还原出解")
        is_party, src, cm = domain.party_of(m)
        self.assertFalse(is_party)
        self.assertEqual((src, cm), ("bp", 1.0))

    def test_library_party_value_wins(self):
        """库内已落库的 party 优先，保证界面与库口径一致。"""
        m = base_match(battlePoints=0, party=False, assists=50)
        m["battlePoints"] = points_for(m, 1.1)
        self.assertFalse(domain.is_party(m))


def _fits_both(m, bp):
    m2 = dict(m, battlePoints=bp)
    cms = {cm for _tm, cm, _b in domain.party_solutions(m2)}
    return 1.0 in cms and bool(cms - {1.0})


class TestPartyStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "m.db")
        storage.init_db(self.db)

    def tearDown(self):
        try:
            os.remove(self.db)
        except OSError:
            pass

    def test_schema_has_party_columns(self):
        rows = storage.upsert_matches(self.db, "1", [base_match()])
        self.assertEqual(rows, 1)
        import sqlite3
        cols = {r[1] for r in sqlite3.connect(self.db).execute("PRAGMA table_info(matches)")}
        for name in ("party", "conduct_mult", "party_src"):
            self.assertIn(name, cols)

    def test_insert_writes_verdict(self):
        m = base_match(battlePoints=0)
        m["battlePoints"] = points_for(m, 1.1)
        storage.upsert_matches(self.db, "1", [m])
        import sqlite3
        party, cm, src = sqlite3.connect(self.db).execute(
            "SELECT party, conduct_mult, party_src FROM matches").fetchone()
        self.assertEqual(party, 1)
        self.assertAlmostEqual(cm, 1.1)
        self.assertEqual(src, "bp")

    def test_backfill_fixes_stale_rows(self):
        m = base_match(battlePoints=0)
        m["battlePoints"] = points_for(m, 1.1)
        storage.upsert_matches(self.db, "1", [m])
        import sqlite3
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE matches SET party=-1, conduct_mult=NULL, party_src=NULL")
        conn.commit()
        self.assertEqual(storage.backfill_party(self.db), 1)
        party, src = sqlite3.connect(self.db).execute(
            "SELECT party, party_src FROM matches").fetchone()
        self.assertEqual((party, src), (1, "bp"))

    def test_fetch_injects_party_back(self):
        m = base_match(battlePoints=0)
        m["battlePoints"] = points_for(m, 1.1)
        storage.upsert_matches(self.db, "1", [m])
        rows = storage.fetch_matches(self.db, "1")
        self.assertTrue(rows[0]["party"])
        self.assertEqual(rows[0]["party_src"], "bp")


if __name__ == "__main__":
    unittest.main()
