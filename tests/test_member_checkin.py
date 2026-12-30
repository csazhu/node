"""会员每日积分自动领取：仅自己的账号、无开关、落库去重、概览卡「今日100分」。

补签与今日签到是同一个无参数 POST /api/player/{uid}/check-in；领取前
info.checkIn.memberPoint 给出 dailyPoint/catchUpDays/catchUpPoint。
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import app as A  # noqa: E402
import storage as S  # noqa: E402
from dota_stats import domain, theme  # noqa: E402

CFG = {"userId": "129175832", "refreshToken": "RT", "tzOffset": 8,
       "gameDayStartHour": 8, "taskPoints": 300}
SELF_UID = "129175832"


def utc_day(offset=0):
    d = datetime.now(timezone.utc) + timedelta(days=offset)
    return d.strftime("%Y-%m-%d")


def make_board(checked=True):
    flips = [{"day": utc_day(-1), "type": "season", "amount": 50}]
    if checked:
        flips.append({"day": utc_day(), "type": "season", "amount": 100})
    return {
        "period": utc_day()[:7],
        "checkedToday": bool(checked),
        "flips": flips,
        "prizes": [{"at": 4, "type": "memberDays", "amount": 3}],
    }


def member_info(daily=100, catch_days=0, catch_point=0, enable=True,
                level=22, current=2000, next_point=2050, total=33500,
                board_checked=True):
    return {
        "seasonLevel": 78,
        "seasonNextLevelPoint": 1000,
        "seasonCurrrentLevelPoint": 0,
        "memberLevel": level,
        "memberCurrentLevelPoint": current,
        "memberNextLevelPoint": next_point,
        "memberPointTotal": total,
        "useableMemberPoint": 13950,
        "useableLevel": 0,
        "member": {"enable": enable, "expireDateString": "2027-01-21"},
        "checkIn": {"memberPoint": {
            "dailyPoint": daily,
            "catchUpDays": catch_days,
            "catchUpPoint": catch_point,
        }},
        "checkInBoard": make_board(checked=board_checked),
    }


MEMBER_RESP = {
    "memberPoint": {"dailyPoint": 0, "catchUpDays": 0, "catchUpPoint": 0},
    "player": {
        "seasonLevel": 78,
        "memberLevel": 23,
        "memberCurrentLevelPoint": 50,
        "memberNextLevelPoint": 2100,
        "memberPointTotal": 33600,
        "useableMemberPoint": 14050,
        "member": {"enable": True, "expireDateString": "2027-01-21"},
        "checkIn": {"memberPoint": {
            "dailyPoint": 0, "catchUpDays": 0, "catchUpPoint": 0}},
    },
}


class FakeMemberFetcher:
    def __init__(self, member_resp=None, info_resp=None, checkin_resp=None,
                 fail_times=0):
        self.member_resp = member_resp
        self.info_resp = info_resp
        self.checkin_resp = checkin_resp
        self.fail_times = fail_times
        self.calls = []

    def fetch_member_checkin(self):
        self.calls.append("member_checkin")
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("boom")
        return self.member_resp

    def fetch_info(self):
        self.calls.append("info")
        return self.info_resp

    def fetch_checkin(self):
        self.calls.append("checkin")
        return self.checkin_resp


class TestMemberCheckinPure(unittest.TestCase):
    def test_state_parse_and_claimable(self):
        st = domain.member_checkin_state(member_info(daily=100))
        self.assertIs(st["active"], True)
        self.assertIs(st["claimable"], True)
        self.assertEqual(st["dailyPoint"], 100)
        st2 = domain.member_checkin_state(member_info(daily=0))
        self.assertIs(st2["claimable"], False)
        st3 = domain.member_checkin_state(member_info(daily=100, enable=False))
        self.assertIs(st3["active"], False)
        self.assertIs(st3["claimable"], False)
        self.assertIsNone(domain.member_checkin_state({"seasonLevel": 1}))

    def test_catchup_fields_parsed_and_same_claim(self):
        st = domain.member_checkin_state(
            member_info(daily=100, catch_days=3, catch_point=300))
        self.assertIs(st["claimable"], True)
        self.assertEqual(st["catchUpDays"], 3)
        self.assertEqual(st["catchUpPoint"], 300,
                         "补签与今日签到同一个 POST，领取前一起给出待领积分")

    def test_reward_text(self):
        self.assertEqual(domain.member_checkin_text(100), "今日100分")
        self.assertIsNone(domain.member_checkin_text(0))
        self.assertIsNone(domain.member_checkin_text(None))

    def test_build_profile_fields(self):
        f = A.DataFetcher(CFG, {})
        p = f.build_profile({}, member_info(daily=100))
        self.assertIs(p["memberClaimedToday"], False)
        self.assertEqual(p["memberTodayPoint"], 0)
        self.assertIs(p["memberCheckinPending"], True)
        p2 = f.build_profile({}, member_info(daily=0, enable=True))
        self.assertIs(p2["memberClaimedToday"], True)
        self.assertEqual(p2["memberTodayPoint"], 100,
                         "已领且接口归零时按固定 100 分兜底展示")
        self.assertIs(p2["memberCheckinPending"], False)
        p3 = f.build_profile({}, member_info(daily=100, enable=False))
        self.assertIs(p3["memberClaimedToday"], False)
        self.assertIs(p3["memberCheckinPending"], False,
                      "会员未开通不提示会员未签到")


class TestMemberCheckinStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-member-db-")
        self.db = os.path.join(self.tmp, "t.db")
        S.init_db(self.db)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sync_pending_then_claimed(self):
        row = S.sync_member_checkin(self.db, "u1", member_info(daily=100))
        self.assertIs(row["claimed"], False)
        self.assertEqual(row["daily_point"], 100)
        self.assertFalse(S.is_member_claimed(self.db, "u1", utc_day()))
        # 服务端已领（dailyPoint=0）→ 被动记已领，不再发 POST
        row2 = S.sync_member_checkin(
            self.db, "u1", member_info(daily=0), now=datetime(2026, 12, 30, 9, 0, 0))
        self.assertIs(row2["claimed"], True)
        self.assertEqual(row2["daily_point"], 100)
        self.assertEqual(row2["source"], "sync")
        self.assertEqual(row2["claimed_at"], "2026-12-30 09:00:00")
        self.assertTrue(S.is_member_claimed(self.db, "u1", utc_day()))

    def test_mark_claim_records_reward_catchup_time_raw(self):
        row = S.mark_member_claim(
            self.db, "u1", "2026-12-30", daily_point=100,
            catchup_days=2, catchup_point=200, source="auto",
            claimed_at="2026-12-30 10:20:30", raw_json='{"memberPoint":{}}')
        self.assertIs(row["claimed"], True)
        self.assertEqual(row["daily_point"], 100)
        self.assertEqual(row["catchup_days"], 2)
        self.assertEqual(row["catchup_point"], 200)
        self.assertEqual(row["total_point"], 300)
        self.assertEqual(row["source"], "auto")
        self.assertEqual(row["claimed_at"], "2026-12-30 10:20:30")
        self.assertEqual(row["raw_json"], '{"memberPoint":{}}')
        # 同一天幂等：不覆盖首次领取时间/来源
        again = S.mark_member_claim(
            self.db, "u1", "2026-12-30", daily_point=100,
            source="sync", claimed_at="2026-12-30 23:59:59")
        self.assertEqual(again["claimed_at"], "2026-12-30 10:20:30")
        self.assertEqual(again["source"], "auto")

    def test_claimed_not_downgraded_by_stale_pending_or_disabled(self):
        S.mark_member_claim(self.db, "u1", utc_day(), daily_point=100,
                            source="auto", claimed_at="2026-12-30 08:00:00")
        S.sync_member_checkin(self.db, "u1", member_info(daily=100))
        S.sync_member_checkin(self.db, "u1", member_info(daily=0, enable=False))
        row = S.get_member_checkin(self.db, "u1", utc_day())
        self.assertIs(row["claimed"], True)
        self.assertEqual(row["claimed_at"], "2026-12-30 08:00:00")
        self.assertEqual(row["source"], "auto")

    def test_disabled_member_not_recorded(self):
        row = S.sync_member_checkin(
            self.db, "u1", member_info(daily=0, enable=False))
        self.assertIsNone(row)
        self.assertIsNone(S.get_member_checkin(self.db, "u1", utc_day()))

    def test_users_are_isolated(self):
        S.mark_member_claim(self.db, "u1", utc_day(), daily_point=100)
        self.assertIs(S.is_member_claimed(self.db, "u1", utc_day()), True)
        self.assertIs(S.is_member_claimed(self.db, "u2", utc_day()), False)
        self.assertEqual(len(S.list_member_checkins(self.db, "u2")), 0)


class TestMemberCheckinWorker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dota-member-worker-")
        self.db = os.path.join(self.tmp, "t.db")
        S.init_db(self.db)
        self.app = A.App.__new__(A.App)
        self.app.cfg = dict(CFG)
        self.app.db_path = self.db
        self.app.uid = SELF_UID
        self.app._closed = False
        self.cancel = threading.Event()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, fetcher, info, uid=SELF_UID, max_attempts=2):
        return self.app._auto_checkin_worker(
            uid, fetcher, info, self.cancel, max_attempts, 0)

    def test_auto_claims_member_once_and_updates_info(self):
        info = member_info(daily=100)
        f = FakeMemberFetcher(member_resp=MEMBER_RESP)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        self.assertEqual(f.calls, ["member_checkin"],
                         "签到板已签时不重复请求；会员签到自动领取一次")
        row = S.get_member_checkin(self.db, SELF_UID, utc_day())
        self.assertIs(row["claimed"], True)
        self.assertEqual(row["daily_point"], 100)
        self.assertEqual(row["total_point"], 100)
        self.assertEqual(row["source"], "auto")
        self.assertTrue(row["claimed_at"], "要记录领取时间")
        self.assertIn("memberPoint", row["raw_json"])
        self.assertEqual(after["memberLevel"], 23)
        self.assertEqual(after["memberNextLevelPoint"], 2100)
        self.assertEqual(after["checkIn"]["memberPoint"]["dailyPoint"], 0)
        self.assertEqual(after["checkInBoard"]["checkedToday"], True,
                         "合并响应不能冲掉签到板")

    def test_catchup_reward_recorded(self):
        info = member_info(daily=100, catch_days=2, catch_point=200)
        f = FakeMemberFetcher(member_resp=MEMBER_RESP)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        row = S.get_member_checkin(self.db, SELF_UID, utc_day())
        self.assertEqual(row["daily_point"], 100)
        self.assertEqual(row["catchup_days"], 2)
        self.assertEqual(row["catchup_point"], 200)
        self.assertEqual(row["total_point"], 300,
                         "补签与今日奖励一并入库")

    def test_already_claimed_in_db_skips_member_post(self):
        S.mark_member_claim(self.db, SELF_UID, utc_day(), daily_point=100,
                            source="auto", claimed_at="2026-12-30 08:00:00")
        info = member_info(daily=100)
        f = FakeMemberFetcher(member_resp=MEMBER_RESP)
        after, posted = self._run(f, info)
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [], "今日领过就不能再请求会员签到接口")
        self.assertIs(after, info)
        self.assertEqual(
            S.get_member_checkin(self.db, SELF_UID, utc_day())["claimed_at"],
            "2026-12-30 08:00:00")

    def test_info_daily_zero_records_claimed_without_post(self):
        info = member_info(daily=0)
        f = FakeMemberFetcher(member_resp=MEMBER_RESP)
        after, posted = self._run(f, info)
        self.assertIs(posted, True, "本地会员领取记录新增，要触发一次界面刷新")
        self.assertEqual(f.calls, [], "服务端显示今日已领就不请求接口")
        row = S.get_member_checkin(self.db, SELF_UID, utc_day())
        self.assertIs(row["claimed"], True)
        self.assertEqual(row["daily_point"], 100)
        self.assertEqual(row["source"], "sync")

    def test_disabled_member_skips_claim(self):
        info = member_info(daily=100, enable=False)
        f = FakeMemberFetcher(member_resp=MEMBER_RESP)
        after, posted = self._run(f, info)
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [])
        self.assertIsNone(S.get_member_checkin(self.db, SELF_UID, utc_day()))

    def test_failure_retries_and_leaves_unclaimed(self):
        info = member_info(daily=100)
        f = FakeMemberFetcher(member_resp=MEMBER_RESP, fail_times=2)
        after, posted = self._run(f, info, max_attempts=2)
        self.assertIs(posted, False)
        self.assertEqual(f.calls, ["member_checkin", "member_checkin"])
        self.assertIs(S.is_member_claimed(self.db, SELF_UID, utc_day()), False)

    def test_409_empty_resp_refetches_info_and_records(self):
        info = member_info(daily=100)
        fetched = member_info(daily=0, level=23, current=50, next_point=2100,
                              total=33600)
        f = FakeMemberFetcher(member_resp={}, info_resp=fetched)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        self.assertEqual(f.calls, ["member_checkin", "info"])
        self.assertIs(S.is_member_claimed(self.db, SELF_UID, utc_day()), True)
        self.assertEqual(after["memberLevel"], 23)

    def test_non_self_never_posts_checkin_or_member_claim(self):
        info = member_info(daily=100, board_checked=False)
        f = FakeMemberFetcher(
            member_resp=MEMBER_RESP,
            checkin_resp=member_info(daily=100, board_checked=True))
        after, posted = self._run(f, info, uid="1890745992")
        self.assertIs(posted, False)
        self.assertEqual(f.calls, [],
                         "其他成员的账号绝不代签普通签到/会员签到")
        self.assertIsNone(S.get_member_checkin(self.db, "1890745992", utc_day()))
        self.assertIs(S.is_checked_in(self.db, "1890745992", utc_day()), False)
        self.assertIs(S.get_checkin(
            self.db, "1890745992", utc_day())["checked"], False,
            "只被动同步签到板状态用于展示")

    def test_self_runs_anniversary_then_member_claim(self):
        info = member_info(daily=100, board_checked=False)
        ann_info = member_info(daily=100, board_checked=True)
        f = FakeMemberFetcher(member_resp=MEMBER_RESP, checkin_resp=ann_info)
        after, posted = self._run(f, info)
        self.assertIs(posted, True)
        self.assertEqual(f.calls, ["checkin", "member_checkin"])
        self.assertIs(S.is_checked_in(self.db, SELF_UID, utc_day()), True)
        self.assertIs(S.is_member_claimed(self.db, SELF_UID, utc_day()), True)
        self.assertEqual(after["memberLevel"], 23)
        self.assertEqual(after["checkInBoard"]["checkedToday"], True)


class TestMemberCheckinCard(unittest.TestCase):
    def setUp(self):
        self.root = A.tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="dota-member-ui-")
        cfg = dict(CFG, dbPath=os.path.join(self.tmp, "ui.db"))
        with mock.patch.object(A, "load_json", side_effect=lambda n: dict(cfg)
                               if n == "config.json" else {"nevermore": "影魔"}):
            self.app = A.App(self.root)
        self.app.identities = [
            {"uid": SELF_UID, "name": "猪猪", "is_self": True},
            {"uid": "u2", "name": "归海碧空", "is_self": False},
        ]
        self.app.uid = SELF_UID
        self.app.self_name = "猪猪"
        self.app.profiles = {
            p["uid"]: dict(self.app.profile) for p in self.app.identities}
        self.app.today_points = {SELF_UID: 0, "u2": 0}
        self.app._build_overview_rows()

    def tearDown(self):
        self.app._on_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _reward(self, row=0):
        return self.app._card_slots[row][3][4]

    def test_member_cell_shows_green_today_100_after_claim(self):
        info = member_info(daily=100, level=22, current=2000, next_point=2050)
        self.app._on_data_info(info)
        cells = self.app._card_slots[0][3]
        self.assertEqual(cells[4].cget("text"), "会员未签到")
        self.assertEqual(cells[4].cget("style"), "CardWarn.TLabel")
        style = A.ttk.Style(self.root)
        self.assertEqual(
            str(style.lookup("CardWarn.TLabel", "foreground")), theme.ACCENT)
        # 自动领取成功落库后再推送最新资料，界面立即更新会员相关文字
        S.mark_member_claim(self.app.db_path, SELF_UID, utc_day(),
                            daily_point=100, source="auto")
        claimed = member_info(daily=0, level=22, current=2000, next_point=2050)
        self.app._on_data_info(claimed)
        cells = self.app._card_slots[0][3]
        self.assertEqual(cells[1].cget("text"), "距 23 级还差")
        self.assertEqual(cells[2].cget("text"), "50")
        self.assertEqual(cells[4].cget("text"), "今日100分")
        self.assertEqual(cells[4].cget("style"), "CardDone.TLabel")
        self.assertEqual(
            str(style.lookup("CardDone.TLabel", "foreground")), theme.SUCCESS)
        self.assertEqual(
            str(style.lookup("CardDone.TLabel", "background")),
            theme.PANEL, "顶部概览矩阵不再高亮自己的行")

    def test_snapshot_changed_notice_refreshes_member_reward(self):
        info = member_info(daily=100, level=22, current=2000, next_point=2050)
        S.save_snapshot(self.app.db_path, SELF_UID, "info",
                        json.dumps(info, ensure_ascii=False))
        self.app._on_data_info(info)
        self.assertEqual(self._reward().cget("text"), "会员未签到")
        S.mark_member_claim(self.app.db_path, SELF_UID, utc_day(),
                            daily_point=100, source="auto")
        self.app._on_data_info({"__db_written__": True, "changed": True},
                               SELF_UID)
        self.assertEqual(self._reward().cget("text"), "今日100分")

    def test_other_member_shows_claimed_status_without_local_claim(self):
        """其他成员接口显示已领时展示今日100分，但不写入本地/不代领。"""
        info = member_info(daily=0)
        self.app._on_data_info(info, "u2")
        reward = self._reward(row=1)
        self.assertEqual(reward.cget("text"), "今日100分")
        self.assertEqual(reward.cget("style"), "CardDone.TLabel")
        self.assertEqual(self._reward(row=0).cget("text").strip(), "")
        self.assertIsNone(S.get_member_checkin(self.app.db_path, "u2", utc_day()))
        self.assertIs(self.app.profiles["u2"].get("memberClaimedToday"), True)

    def test_other_member_unclaimed_prompts_pending_without_claiming(self):
        """其他成员今日未领只提示会员未签到，不代领。"""
        info = member_info(daily=100)
        self.app._on_data_info(info, "u2")
        reward = self._reward(row=1)
        self.assertEqual(reward.cget("text"), "会员未签到")
        self.assertEqual(reward.cget("style"), "CardWarn.TLabel")
        self.assertIsNone(S.get_member_checkin(self.app.db_path, "u2", utc_day()))
        self.assertIs(self.app.profiles["u2"].get("memberClaimedToday"), False)

    def test_inactive_member_does_not_show_pending(self):
        info = member_info(daily=100, enable=False)
        self.app._on_data_info(info)
        self.assertEqual(self._reward().cget("text").strip(), "")
        self.assertIs(
            self.app.profiles[SELF_UID].get("memberCheckinPending"), False)

    def test_stale_claimed_snapshot_hidden_when_today_not_in_db(self):
        """跨日后旧快照仍写着昨天已领：本地库今天无记录就不显示今日100分。"""
        info = member_info(daily=0)
        self.app._on_data_info(info)
        self.assertEqual(self._reward().cget("text").strip(), "")
        self.assertIs(
            self.app.profiles[SELF_UID].get("memberClaimedToday"), False)
        self.assertIs(
            self.app.profiles[SELF_UID].get("memberCheckinPending"), False)


if __name__ == "__main__":
    unittest.main()