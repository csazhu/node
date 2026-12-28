"""库路径统一与旧分叉库迁移（R075）。

保证「双击 exe」与「run_py.bat 源码运行」读写同一个 matches.db，
并保证早期源码运行留下的 dota_stats/matches.db 会被并进主库留档。
"""

import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import storage  # noqa: E402
from dota_stats import config  # noqa: E402


def match(utc, bp=100):
    return {
        "matchId": "0", "endedAt": utc, "durationSec": 1200, "battlePoints": bp,
        "win": True, "heroName": "npc_dota_hero_phantom_assassin",
        "kills": 10, "difficulty": 3, "assists": 0,
    }


class TestDbPath(unittest.TestCase):
    def test_default_db_sits_in_base_dir(self):
        cfg = {"userId": "1"}
        self.assertEqual(storage.resolve_db_path(cfg, "/data"),
                         os.path.join("/data", storage.DB_FILE_NAME))

    def test_relative_dbpath_relative_to_base_dir(self):
        self.assertEqual(storage.resolve_db_path({"dbPath": "x.db"}, "/data"),
                         os.path.join("/data", "x.db"))

    def test_source_mode_base_dir_is_repo_root(self):
        """源码模式 BASE_DIR 必须是包目录的上一级，否则会再写一个分叉库。"""
        self.assertFalse(getattr(sys, "frozen", False))
        self.assertEqual(os.path.dirname(config.APP_DIR), config.BASE_DIR)
        self.assertEqual(config.BASE_DIR, ROOT)


class TestForkMerge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-fork-test-")
        self.main = os.path.join(self.tmp, "matches.db")
        os.makedirs(os.path.join(self.tmp, "dota_stats"))
        self.fork = os.path.join(self.tmp, "dota_stats", "matches.db")
        storage.init_db(self.main)
        storage.init_db(self.fork)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fork_found_only_when_exists(self):
        self.assertEqual(storage.fork_db_paths(self.main), [self.fork])
        os.remove(self.fork)
        self.assertEqual(storage.fork_db_paths(self.main), [])

    def test_merge_adds_rows_and_archives_source(self):
        storage.upsert_matches(self.fork, "u1", [
            match("2026-12-01T10:00:00.000Z"), match("2026-12-02T10:00:00.000Z")])
        added, renamed = storage.merge_fork_db(self.main, self.fork, "u1")
        self.assertEqual(added, 2)
        self.assertFalse(os.path.exists(self.fork), "源库必须改名留档，不能留在原地")
        self.assertTrue(os.path.isfile(renamed))
        self.assertEqual(storage.count_matches(self.main, "u1"), 2)
        # 留档后不再被当作分叉库，启动不会重复合并
        self.assertEqual(storage.fork_db_paths(self.main), [])

    def test_merge_keeps_existing_rows(self):
        storage.upsert_matches(self.main, "u1", [match("2026-12-01T10:00:00.000Z")])
        storage.upsert_matches(self.fork, "u1", [
            match("2026-12-01T10:00:00.000Z"), match("2026-12-03T10:00:00.000Z")])
        added, _ = storage.merge_fork_db(self.main, self.fork, "u1")
        self.assertEqual(added, 1, "重复行必须被唯一索引忽略")
        self.assertEqual(storage.count_matches(self.main, "u1"), 2)

    def test_merge_keeps_each_owner(self):
        """源库里别人的对局要归到别人名下，不能全算到当前 uid。"""
        storage.upsert_matches(self.fork, "u2", [match("2026-12-04T10:00:00.000Z")])
        storage.merge_fork_db(self.main, self.fork, "u1")
        self.assertEqual(storage.count_matches(self.main, "u1"), 0)
        self.assertEqual(storage.count_matches(self.main, "u2"), 1)

    def test_merge_rejects_non_db(self):
        with open(self.fork, "w", encoding="utf-8") as f:
            f.write("not a db")
        with self.assertRaises(Exception):
            storage.merge_fork_db(self.main, self.fork, "u1")
        self.assertTrue(os.path.exists(self.fork), "失败时不能动源文件")

    def test_merged_rows_get_party_fields(self):
        storage.upsert_matches(self.fork, "u1", [match("2026-12-05T10:00:00.000Z")])
        storage.merge_fork_db(self.main, self.fork, "u1")
        with storage.connect(self.main) as conn:
            party, src = conn.execute(
                "SELECT party, party_src FROM matches").fetchone()
        self.assertIn(party, (0, 1, -1))
        self.assertIsNotNone(src)


if __name__ == "__main__":
    unittest.main()
