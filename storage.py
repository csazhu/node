"""本地 SQLite 战绩库：接口只负责写库，界面只读库。

设计要点（见 AGENTS.md §6 规则）：
- 唯一键 (user_id, ended_at)：接口记录没有稳定的 matchId（多为 "0"），
  换成 ended_at 做复合唯一索引，重复插入由数据库兜住，绝不产生重复行。
- 派生列 game_date / game_month 在写入时按「游戏日」口径算好并建索引，
  每日/每月统计直接走 SQL 聚合，避免每轮把全部对局读回 Python。
- 每个线程各自建连接（sqlite3 连接不跨线程共享），配合 busy_timeout 串行写入。
"""

import json
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone

from dota_stats.domain import (
    MEMBER_DAILY_POINT,
    checkin_flip_for_day,
    checkin_reward,
    checkin_summary,
    member_checkin_state,
    party_of,
    task_bonus,
)

DB_FILE_NAME = "matches.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        TEXT    NOT NULL,
    ended_at       TEXT    NOT NULL,
    game_date      TEXT    NOT NULL,
    game_month     TEXT    NOT NULL,
    duration_sec   INTEGER NOT NULL DEFAULT 0,
    battle_points  INTEGER NOT NULL DEFAULT 0,
    win            INTEGER NOT NULL DEFAULT 0,
    -- 是否组队：1 组队 / 0 单人 / -1 无法判定。由勇士积分反推（domain.party_of），
    -- 不再单看助攻（塔杀等队友收益也会计入助攻，assists=0 不等于单人）。
    party          INTEGER NOT NULL DEFAULT -1,
    -- 反推出的行为分倍率；候选不唯一或无法判定时为 NULL
    conduct_mult   REAL,
    -- 判定依据：bp / bp_multi / assists / unknown，留痕便于复核
    party_src      TEXT,
    raw_json       TEXT    NOT NULL,
    UNIQUE (user_id, ended_at)
);
CREATE INDEX IF NOT EXISTS idx_matches_user_ended ON matches(user_id, ended_at DESC);
CREATE INDEX IF NOT EXISTS idx_matches_user_date  ON matches(user_id, game_date);
CREATE INDEX IF NOT EXISTS idx_matches_user_month ON matches(user_id, game_month);
CREATE TABLE IF NOT EXISTS sync_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- 接口快照：排行榜 / 会员赛季资料 / 版本号 的整包响应，取数线程异步写入，
-- 界面只读这里、按内容是否变化决定是否重绘。user_id 用 "*" 表示与应用实例
-- 绑定的全局键（如版本号），与按用户的战绩数据区分开。
CREATE TABLE IF NOT EXISTS api_snapshots (
    user_id   TEXT NOT NULL,
    kind      TEXT NOT NULL,
    payload   TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, kind)
);
-- 每日签到记录：按 (user_id, day) 唯一，day 为 UTC 日期（与签到板 day 同口径，
-- 签到板 00:00 UTC 重置）。用来避免重复签到，并留存是否签到 / 奖励 / 签到时间。
CREATE TABLE IF NOT EXISTS checkin_log (
    user_id       TEXT    NOT NULL,
    day           TEXT    NOT NULL,
    period        TEXT    NOT NULL DEFAULT '',
    checked       INTEGER NOT NULL DEFAULT 0,
    reward_type   TEXT    NOT NULL DEFAULT '',
    reward_amount INTEGER NOT NULL DEFAULT 0,
    reward_text   TEXT    NOT NULL DEFAULT '',
    points        INTEGER NOT NULL DEFAULT 0,
    total_points  INTEGER NOT NULL DEFAULT 0,
    source        TEXT    NOT NULL DEFAULT '',
    checked_at    TEXT    NOT NULL DEFAULT '',
    raw_json      TEXT    NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_checkin_user_day ON checkin_log(user_id, day);
-- 会员每日签到（积分自动领取）记录：与周年庆签到板分开存。
-- day 用 UTC 日期（与会员每日签到 00:00 UTC 重置同口径）；claimed 1=今日已领。
-- daily_point=今日基础奖励，catchup_days/catchup_point=本次一并补签的天数与积分，
-- total_point=本次实际领取合计；claimed_at 为本地时间，source=auto/sync。
CREATE TABLE IF NOT EXISTS member_checkin_log (
    user_id       TEXT    NOT NULL,
    day           TEXT    NOT NULL,
    claimed       INTEGER NOT NULL DEFAULT 0,
    daily_point   INTEGER NOT NULL DEFAULT 0,
    catchup_days  INTEGER NOT NULL DEFAULT 0,
    catchup_point INTEGER NOT NULL DEFAULT 0,
    total_point   INTEGER NOT NULL DEFAULT 0,
    source        TEXT    NOT NULL DEFAULT '',
    claimed_at    TEXT    NOT NULL DEFAULT '',
    raw_json      TEXT    NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_member_checkin_user_day
    ON member_checkin_log(user_id, day);
-- 每日任务奖励明细：每场对局反推出的任务分（0 / 60 / 80 / 100）落表，
-- 概览卡「任务 x 次」按 (user_id, game_date) 统计 task_bonus>0 的场次。
-- 主键 (user_id, ended_at) 与 matches 唯一键同口径，重复写入幂等。
CREATE TABLE IF NOT EXISTS task_bonus_log (
    user_id     TEXT    NOT NULL,
    ended_at    TEXT    NOT NULL,
    game_date   TEXT    NOT NULL,
    task_bonus  INTEGER NOT NULL DEFAULT 0,
    source      TEXT    NOT NULL DEFAULT '',
    computed_at TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, ended_at)
);
CREATE INDEX IF NOT EXISTS idx_task_bonus_user_date
    ON task_bonus_log(user_id, game_date);
"""


def resolve_db_path(cfg, app_dir):
    """config.json 的 dbPath 可覆盖默认位置；相对路径相对程序目录。

    默认库固定落在 app_dir（app_core 传 config.BASE_DIR：exe 模式是 exe 目录，
    源码模式是仓库根），保证两种启动方式读写同一个 matches.db。
    """
    p = (cfg or {}).get("dbPath") or os.path.join(app_dir, DB_FILE_NAME)
    if not os.path.isabs(p):
        p = os.path.join(app_dir, p)
    return p


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


# 旧库补列：SQLite 的 ALTER TABLE ADD COLUMN 不支持 IF NOT EXISTS，
# 只能先查 PRAGMA 再补。新增列一律带默认值，保证老数据可直接读。
MIGRATE_COLUMNS = (
    ("party", "INTEGER NOT NULL DEFAULT -1"),
    ("conduct_mult", "REAL"),
    ("party_src", "TEXT"),
)


def init_db(db_path):
    """建表 + 索引 + 旧库补列（幂等，可反复调用）。返回规范化后的路径。"""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        have = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
        for name, decl in MIGRATE_COLUMNS:
            if name not in have:
                conn.execute(f"ALTER TABLE matches ADD COLUMN {name} {decl}")
    return db_path


def _party_fields(match):
    """按 domain.party_of 算好三列：(party 整数, conduct_mult, party_src)。"""
    is_party_, src, cm = party_of(match)
    if src == "unknown":
        return -1, None, src
    # 歧义场（assists 兜底）倍率不唯一，不写实数，避免误导
    return (1 if is_party_ else 0), cm, src


def backfill_party(db_path):
    """把库内所有对局按勇士积分重推一遍组队判定，回填 party 三列。

    幂等：每次都全量重算（74 场量级、毫秒级），这样公式一改就能整体刷新，
    不会留下「上次算错、这次不修」的脏数据。返回更新行数。
    先跑 init_db 保证旧库已补上三列，单独调用也不炸。
    """
    init_db(db_path)
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, raw_json, duration_sec, battle_points FROM matches"
        ).fetchall()
        updated = 0
        for row_id, raw, sec, bp in rows:
            try:
                m = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(m, dict):
                continue
            party, cm, src = _party_fields(m)
            conn.execute(
                "UPDATE matches SET party=?, conduct_mult=?, party_src=? WHERE id=?",
                (party, cm, src, row_id),
            )
            updated += 1
    return updated


def _task_bonus_of(match, sec, bp):
    """按 domain.task_bonus 算单场任务奖励；异常数据保守按 0。"""
    try:
        return int(task_bonus(match, int(sec or 0), int(bp or 0)) or 0)
    except (TypeError, ValueError):
        return 0


def _write_task_bonus(conn, user_id, ended_at, game_date, bonus, source, stamp):
    conn.execute(
        "INSERT INTO task_bonus_log(user_id, ended_at, game_date, task_bonus, "
        "source, computed_at) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(user_id, ended_at) DO UPDATE SET game_date=excluded.game_date, "
        "task_bonus=excluded.task_bonus, source=excluded.source, "
        "computed_at=excluded.computed_at",
        (str(user_id), str(ended_at), str(game_date), int(bonus),
         str(source or ""), stamp),
    )


def backfill_task_bonus(db_path):
    """按最新公式把库内全部对局的任务分重算一遍，落到 task_bonus_log。

    幂等、毫秒级，启动时在 init_db 之后调用；公式一改重跑即可整体刷新。
    返回写入的行数。
    """
    init_db(db_path)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT user_id, ended_at, game_date, duration_sec, battle_points, raw_json "
            "FROM matches"
        ).fetchall()
        written = 0
        for uid, ended, date, sec, bp, raw in rows:
            try:
                m = json.loads(raw)
            except (TypeError, ValueError):
                m = {}
            if not isinstance(m, dict):
                m = {}
            bonus = _task_bonus_of(m, sec, bp)
            _write_task_bonus(conn, uid, ended, date, bonus, "backfill", stamp)
            written += 1
    return written


def game_date_of(utc_str, tz_offset=8, start_hour=8):
    """与 app.get_game_date 同口径：按 start_hour 点为界划分游戏日。"""
    dt = datetime.fromisoformat(str(utc_str).replace("Z", "+00:00")).astimezone(
        timezone(timedelta(hours=tz_offset))
    )
    if dt.hour < start_hour:
        dt -= timedelta(days=1)
    return dt.strftime("%Y-%m-%d")


def upsert_matches(db_path, user_id, matches, tz_offset=8, start_hour=8):
    """幂等写入一批原始对局；返回新增条数（重复记录被唯一索引忽略）。

    INSERT OR IGNORE 保证「相同数据不重复插入」，也保证全量同步与每轮
    recent 写库并发时不会互相干扰。raw_json 保留完整字段供战绩表复用
    DataFetcher.derive_rows_days（英雄映射/时间格式/效率口径不分叉）。
    """
    if not matches:
        return 0
    inserted = 0
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with connect(db_path) as conn:
        for m in matches:
            ended = m.get("endedAt")
            if not ended:
                continue
            date = game_date_of(ended, tz_offset, start_hour)
            party, cm, src = _party_fields(m)
            sec = int(m.get("durationSec") or 0)
            bp = int(m.get("battlePoints") or 0)
            cur = conn.execute(
                "INSERT OR IGNORE INTO matches "
                "(user_id, ended_at, game_date, game_month, duration_sec, "
                " battle_points, win, party, conduct_mult, party_src, raw_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    str(user_id), str(ended), date, date[:7],
                    sec, bp,
                    1 if m.get("win") else 0,
                    party, cm, src,
                    json.dumps(m, ensure_ascii=False, separators=(",", ":")),
                ),
            )
            row_added = max(0, cur.rowcount)
            inserted += row_added
            # 无论新插入还是已存在都同步回填任务分表：其他人的对局更新、历史库导入
            # 或旧库已有行缺日志时都能补齐（幂等 upsert）
            _write_task_bonus(
                conn, user_id, ended, date,
                _task_bonus_of(m, sec, bp), "sync", stamp,
            )
    return inserted


def import_matches_from_db(src_path, dst_path, user_id, tz_offset=8, start_hour=8):
    """从另一个 matches.db 合并对局到本库，按 (user_id, endedAt) 排重。

    源库可能已被导入过伙伴资料、含多个 uid（如猪猪库里同时有猪猪和归海）。
    必须按源行原始 user_id 各归各，不能把整库重键到本次 config 的 uid，
    否则别人的对局会被算到当前人名下（场次/积分翻倍）。老库无 user_id 列时
    回退到传入 uid。源文件只读、不改。

    同时纠正历史错账：若某些 endedAt 在源库明确属于他人 uid，却已被旧版本
    错误写到本次 uid 名下，则把这些错行移除，避免重复导入后仍然翻倍。
    返回真正新增的场数（重复导入返回 0）。
    """
    src = connect(src_path)
    try:
        cols = {r[1] for r in src.execute("PRAGMA table_info(matches)")}
        has_uid = "user_id" in cols
        if has_uid:
            rows = src.execute(
                "SELECT user_id, raw_json, ended_at FROM matches").fetchall()
        else:
            rows = [(None, raw, ended) for raw, ended in
                    src.execute("SELECT raw_json, ended_at FROM matches").fetchall()]
    finally:
        # 必须显式关闭：Windows 上不关连接就 rename 源文件会报 WinError 32
        src.close()

    # 先按源库真实归属分组；ended_at -> 源库 uid 用于纠正历史错账
    groups = {}
    ended_owner = {}
    for src_uid, raw, ended in rows:
        try:
            m = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(m, dict):
            continue
        real_uid = str(src_uid) if has_uid and src_uid else str(user_id)
        if not m.get("endedAt") and ended:
            m["endedAt"] = ended
        ended_at = m.get("endedAt")
        if not ended_at:
            continue
        groups.setdefault(real_uid, []).append(m)
        ended_owner[str(ended_at)] = real_uid

    inserted = 0
    for uid, matches in groups.items():
        inserted += upsert_matches(dst_path, uid, matches, tz_offset, start_hour)

    # 纠正旧版本把这批 endedAt 全重键到本次 uid 的错账：目标库里这些
    # endedAt 明确属于别人，却挂在本次 uid 名下，删掉避免重复计入。
    # 只处理本次导入涉及的 uid，不动无关数据。
    misowned = [e for e, owner in ended_owner.items()
                if owner != str(user_id)]
    if misowned:
        with connect(dst_path) as conn:
            for ended_at in misowned:
                conn.execute(
                    "DELETE FROM matches WHERE user_id=? AND ended_at=?",
                    (str(user_id), ended_at),
                )
    return inserted


def fork_db_paths(db_path):
    """可能存在的旧分叉库：早期版本源码运行时把库建在 dota_stats/ 包里。

    exe 模式的库在 exe 目录、包里不会再出现库文件，所以只查「库同级的
    dota_stats/matches.db」，绝不扫描别处，避免误吃别人的库。
    """
    base = os.path.dirname(os.path.abspath(db_path))
    cand = os.path.join(base, "dota_stats", DB_FILE_NAME)
    main = os.path.abspath(db_path)
    if os.path.abspath(cand) == main or not os.path.isfile(cand):
        return []
    return [cand]


def merge_fork_db(db_path, src_path, user_id="", tz_offset=8, start_hour=8):
    """把旧分叉库并进主库，成功后把源文件改名留档（不删除）。

    幂等：主库已含的行按 (user_id, ended_at) 被唯一索引忽略，重复调用只加新行。
    只读源库、合并后改名 <原名>.merged-YYYYmmdd，因此第二次启动不会再找到它。
    改名失败（源库被别的进程占用）不影响合并结果，返回 renamed=None，
    下次启动会再合并一次、仍然幂等。返回 (新增场数, 留档路径或 None)。
    """
    day = datetime.now().strftime("%Y%m%d")
    renamed = "%s.merged-%s" % (src_path, day)
    src = connect(src_path)
    try:
        exists = src.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='matches'"
        ).fetchone()
    finally:
        src.close()
    if not exists:
        raise ValueError("不是有效的战绩库：%s" % src_path)
    inserted = import_matches_from_db(src_path, db_path, user_id, tz_offset, start_hour)
    try:
        if os.path.exists(renamed):
            os.remove(renamed)
        os.replace(src_path, renamed)
    except OSError as exc:
        print("旧库已合并但改名失败（下次启动会重试）：%s" % exc)
        return inserted, None
    return inserted, renamed


def count_matches(db_path, user_id):
    with connect(db_path) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM matches WHERE user_id=?", (str(user_id),)
        ).fetchone()[0]


def stats_signature(db_path, user_id):
    """库内数据是否变化的轻量签名：场数 + 最新一场时间。"""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT COUNT(*), MAX(ended_at) FROM matches WHERE user_id=?",
            (str(user_id),),
        ).fetchone()
    return (row[0], row[1])


def today_points(db_path, user_id, game_date=None):
    """某玩家今日（按游戏日口径）获得的勇士积分合计；无对局返回 0。"""
    date = game_date or game_date_of(datetime.now(timezone.utc).isoformat())
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(battle_points), 0) FROM matches "
            "WHERE user_id=? AND game_date=?",
            (str(user_id), date),
        ).fetchone()
    return int(row[0] or 0)


def yesterday_points(db_path, user_id, game_date=None):
    """某玩家昨日（按游戏日口径）获得的勇士积分合计；无对局返回 0。"""
    today = game_date or game_date_of(datetime.now(timezone.utc).isoformat())
    y, m, d = (int(v) for v in today.split("-"))
    day = (date(y, m, d) - timedelta(days=1)).isoformat()
    return today_points(db_path, user_id, day)


def task_count_on(db_path, user_id, game_date):
    """某玩家某游戏日拿到每日任务奖励的场次（task_bonus_log 里 >0 的条数）。"""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM task_bonus_log "
            "WHERE user_id=? AND game_date=? AND task_bonus>0",
            (str(user_id), str(game_date)),
        ).fetchone()
    return int(row[0] or 0)


def task_counts_between(db_path, user_id, start_date, end_date):
    """按日期统计某玩家每日任务完成次数（task_bonus>0 的场次数），供任务日历使用。

    返回 {"YYYY-MM-DD": n}；没有记录的日期不出现在字典里，由调用方按 0 处理。
    """
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT game_date, COUNT(*) FROM task_bonus_log "
            "WHERE user_id=? AND task_bonus>0 AND game_date BETWEEN ? AND ? "
            "GROUP BY game_date",
            (str(user_id), str(start_date), str(end_date)),
        ).fetchall()
    return {str(d): int(n or 0) for d, n in rows}


def today_tasks(db_path, user_id, game_date=None):
    """某玩家今日（游戏日口径）完成每日任务的次数；无记录返回 0。"""
    day = game_date or game_date_of(datetime.now(timezone.utc).isoformat())
    return task_count_on(db_path, user_id, day)


def yesterday_tasks(db_path, user_id, game_date=None):
    """某玩家昨日（游戏日口径）完成每日任务的次数；无记录返回 0。"""
    today = game_date or game_date_of(datetime.now(timezone.utc).isoformat())
    y, m, d = (int(v) for v in today.split("-"))
    day = (date(y, m, d) - timedelta(days=1)).isoformat()
    return task_count_on(db_path, user_id, day)


def _range_start(db_path, user_id, days):
    """最近 N 个游戏日的起始日期；days=None 表示全部。"""
    if not days or days <= 0:
        return None
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT DISTINCT game_date FROM matches WHERE user_id=? "
            "ORDER BY game_date DESC LIMIT ?",
            (str(user_id), int(days)),
        ).fetchall()
    return rows[-1][0] if rows else None


def fetch_matches(db_path, user_id, days=None):
    """按 ended_at 倒序取回原始对局 dict 列表（供 derive_rows_days 复用）。

    连带把库里已落库的组队判定注入 raw dict（键 party / conduct_mult /
    party_src），界面因此直接读库、不再每次重算；库里为 -1（未判定）时
    不注入，交给 domain.party_of 现算，保证与库内口径一致。
    """
    start = _range_start(db_path, user_id, days)
    sql = ("SELECT raw_json, party, conduct_mult, party_src FROM matches "
           "WHERE user_id=?")
    args = [str(user_id)]
    if start:
        sql += " AND game_date>=?"
        args.append(start)
    sql += " ORDER BY ended_at DESC"
    with connect(db_path) as conn:
        rows = conn.execute(sql, args).fetchall()
    out = []
    for raw, party, cm, src in rows:
        try:
            m = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(m, dict):
            continue
        if party is not None and int(party) >= 0:
            m["party"] = bool(party)
            m["conduct_mult"] = cm
            m["party_src"] = src
        out.append(m)
    return out


def _fmt_time(sec):
    total_min = round((sec or 0) / 60)
    h, m = divmod(total_min, 60)
    return f"{h}时{m}分" if h else f"{m}分"


def _bonus_sums(db_path, user_id, key_col, start=None):
    """按 game_date / game_month 汇总每场反推出的每日任务奖励之和。

    任务奖励逐场不同（0 / 60 / 80 / 100），且要按对局原始字段走公式拆包，
    SQL 聚合算不了，只能把 raw_json 读回 Python 用 domain.task_bonus 算。
    """
    sql = f"SELECT {key_col}, duration_sec, battle_points, raw_json FROM matches WHERE user_id=?"
    args = [str(user_id)]
    if start:
        sql += " AND game_date>=?"
        args.append(start)
    with connect(db_path) as conn:
        rows = conn.execute(sql, args).fetchall()
    out = {}
    for key, sec, bp, raw in rows:
        try:
            m = json.loads(raw)
        except (TypeError, ValueError):
            m = {}
        if not isinstance(m, dict):
            m = {}
        out[key] = out.get(key, 0) + task_bonus(m, sec, bp)
    return out


def daily_stats(db_path, user_id, days=None):
    """每日统计：与 derive_rows_days 的 days 结构完全一致。

    eff = (当日积分 - 当日各场实际任务奖励之和) / 当日游戏小时数。
    """
    start = _range_start(db_path, user_id, days)
    sql = (
        "SELECT game_date, COUNT(*), SUM(battle_points), SUM(duration_sec) "
        "FROM matches WHERE user_id=?"
    )
    args = [str(user_id)]
    if start:
        sql += " AND game_date>=?"
        args.append(start)
    sql += " GROUP BY game_date ORDER BY game_date DESC"
    with connect(db_path) as conn:
        rows = conn.execute(sql, args).fetchall()
    bonuses = _bonus_sums(db_path, user_id, "game_date", start)
    out = []
    for date, count, points, sec in rows:
        points, sec = int(points or 0), sec or 0
        hours = sec / 3600
        out.append({
            "date": date,
            "count": count,
            "points": points,
            "time": _fmt_time(sec),
            "eff": (points - bonuses.get(date, 0)) / hours if hours else 0,
            "sec": sec,
        })
    return out


def monthly_stats(db_path, user_id):
    """每月统计：按自然月聚合；任务奖励同样按当月各场实际识别值累加。"""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT game_month, COUNT(*), SUM(battle_points), SUM(duration_sec) "
            "FROM matches WHERE user_id=? "
            "GROUP BY game_month ORDER BY game_month DESC",
            (str(user_id),),
        ).fetchall()
    bonuses = _bonus_sums(db_path, user_id, "game_month")
    out = []
    for month, count, points, sec in rows:
        points, sec = int(points or 0), sec or 0
        hours = sec / 3600
        out.append({
            "date": month,
            "count": count,
            "points": points,
            "time": _fmt_time(sec),
            "eff": (points - bonuses.get(month, 0)) / hours if hours else 0,
            "sec": sec,
        })
    return out


def set_meta(db_path, key, value):
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO sync_meta(key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(key), str(value)),
        )


def get_meta(db_path, key, default=""):
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT value FROM sync_meta WHERE key=?", (str(key),)
        ).fetchone()
    return row[0] if row else default


def save_snapshot(db_path, user_id, kind, payload_json):
    """幂等写入接口快照（排行榜 / 会员赛季资料 / 版本号）。

    返回 True 表示本次产生「插入/更新」（内容与上次不同），False 表示内容未变。
    取数线程据此判断是否需要重绘界面，实现「改一次库、有变化才更新」。
    """
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT payload FROM api_snapshots WHERE user_id=? AND kind=?",
            (str(user_id), kind),
        ).fetchone()
        if row is not None and row[0] == payload_json:
            return False
        conn.execute(
            "INSERT INTO api_snapshots(user_id, kind, payload, updated_at) "
            "VALUES (?,?,?,?) "
            "ON CONFLICT(user_id, kind) DO UPDATE SET payload=excluded.payload, "
            "updated_at=excluded.updated_at",
            (str(user_id), kind, payload_json, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        return True


def load_snapshot(db_path, user_id, kind):
    """读取接口快照的原始 JSON 字符串；不存在返回 None。"""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT payload FROM api_snapshots WHERE user_id=? AND kind=?",
            (str(user_id), kind),
        ).fetchone()
    return row[0] if row else None


# ================= 每日签到记录（checkin_log） =================
def utc_today(now=None):
    """签到日口径：签到板按 00:00 UTC 重置，day 就是 UTC 日期 YYYY-MM-DD。"""
    dt = now or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


def _local_stamp(now=None):
    """本地时间戳（签到时间用本地时间，方便直接看）。"""
    dt = now or datetime.now()
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _checkin_dict(row):
    if row is None:
        return None
    d = dict(row)
    d["checked"] = bool(int(d.get("checked") or 0))
    return d


def get_checkin(db_path, user_id, day):
    """读某人某天（UTC 日期）的签到记录；不存在返回 None。"""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM checkin_log WHERE user_id=? AND day=?",
            (str(user_id), str(day)),
        ).fetchone()
    return _checkin_dict(row)


def is_checked_in(db_path, user_id, day):
    """本地库是否已记录该日签到成功（避免重复签到的第一道闸）。"""
    row = get_checkin(db_path, user_id, day)
    return bool(row and row.get("checked"))


def list_checkins(db_path, user_id, limit=None):
    """按日期倒序取签到记录（排查 / 测试 / 回顾用）。"""
    sql = "SELECT * FROM checkin_log WHERE user_id=? ORDER BY day DESC"
    args = [str(user_id)]
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    with connect(db_path) as conn:
        rows = conn.execute(sql, args).fetchall()
    return [_checkin_dict(r) for r in rows]


def sync_checkin_board(db_path, user_id, board, today=None, now=None, source="sync"):
    """把签到板快照写入 checkin_log，返回今天那行记录（无签到板返回 None）。

    - 板上翻过的每一格都按 checked=1 入库（期号、奖励类型/数量/文案、积分、
      签到板累计积分）；今天（UTC）没翻则写 checked=0，供跨轮去重；
    - 已有 checked=1 的记录不会被「今日未签到」的旧快照降级回 0；
    - 只有首次从 0→1 才写签到时间与来源（自动签到传 source="auto"），
      后续每轮同步不会覆盖真实签到时间。
    """
    if not isinstance(board, dict):
        return None
    today = str(today or utc_today())
    period = str(board.get("period") or "")
    stamp = _local_stamp(now)
    total, _ = checkin_summary(board)
    total = int(total or 0)
    flips = [f for f in (board.get("flips") or [])
             if isinstance(f, dict) and f.get("day")]
    with connect(db_path) as conn:
        existing = {
            r["day"]: dict(r)
            for r in conn.execute(
                "SELECT * FROM checkin_log WHERE user_id=?", (str(user_id),)
            ).fetchall()
        }

        def put(day, checked, flip=None, is_today=False, src=None):
            day = str(day)
            old = existing.get(day) or {}
            was_checked = int(old.get("checked") or 0) == 1
            now_checked = bool(checked)
            if now_checked:
                if flip is not None:
                    rtype, ramt, rtext, pts = checkin_reward(flip)
                else:
                    rtype = old.get("reward_type", "")
                    ramt = old.get("reward_amount", 0)
                    rtext = old.get("reward_text", "")
                    pts = old.get("points", 0)
                checked_at = old.get("checked_at", "") or ""
                row_src = old.get("source", "") or ""
                if not was_checked:
                    row_src = src or source
                    checked_at = stamp if is_today else ""
                elif is_today and not checked_at:
                    checked_at = stamp
                raw = (json.dumps(flip, ensure_ascii=False, separators=(",", ":"))
                       if flip is not None else (old.get("raw_json") or "{}"))
            else:
                if was_checked:
                    return  # 已签到不降级
                rtype, ramt, rtext, pts = "", 0, "", 0
                checked_at = old.get("checked_at", "") or ""
                row_src = old.get("source", "") or ""
                raw = old.get("raw_json") or "{}"
            conn.execute(
                "INSERT INTO checkin_log(user_id, day, period, checked, "
                "reward_type, reward_amount, reward_text, points, total_points, "
                "source, checked_at, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(user_id, day) DO UPDATE SET period=excluded.period, "
                "checked=excluded.checked, reward_type=excluded.reward_type, "
                "reward_amount=excluded.reward_amount, reward_text=excluded.reward_text, "
                "points=excluded.points, total_points=excluded.total_points, "
                "source=excluded.source, checked_at=excluded.checked_at, "
                "raw_json=excluded.raw_json",
                (str(user_id), day, period, 1 if now_checked else 0,
                 rtype or "", int(ramt or 0), rtext or "", int(pts or 0),
                 total, row_src, checked_at, raw),
            )
            existing[day] = {
                "checked": 1 if now_checked else 0,
                "reward_type": rtype or "",
                "reward_amount": int(ramt or 0),
                "reward_text": rtext or "",
                "points": int(pts or 0),
                "source": row_src,
                "checked_at": checked_at,
                "raw_json": raw,
            }

        for flip in flips:
            day = str(flip.get("day"))
            put(day, True, flip, is_today=(day == today),
                src=source if day == today else "sync")

        if board.get("checkedToday"):
            flip = checkin_flip_for_day(board, today)
            if flip is None and flips:
                flip = max(flips, key=lambda f: str(f.get("day")))
            put(today, True, flip, is_today=True)
        elif today not in existing:
            put(today, False)

        row = conn.execute(
            "SELECT * FROM checkin_log WHERE user_id=? AND day=?",
            (str(user_id), today),
        ).fetchone()
    return _checkin_dict(row)


def mark_checkin(db_path, user_id, day, period="", source="auto", checked_at=None):
    """签到成功但暂时拿不到签到板明细时：先记一条已签到，防止重复签到。

    下一轮 info 快照同步会补全奖励与累计积分，且保留这里的签到时间/来源。
    """
    stamp = checked_at or _local_stamp()
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM checkin_log WHERE user_id=? AND day=?",
            (str(user_id), str(day)),
        ).fetchone()
        if row is not None and int(row["checked"] or 0) == 1:
            return _checkin_dict(row)
        conn.execute(
            "INSERT INTO checkin_log(user_id, day, period, checked, source, checked_at) "
            "VALUES (?,?,?,1,?,?) ON CONFLICT(user_id, day) DO UPDATE SET "
            "checked=1, period=CASE WHEN excluded.period!='' THEN excluded.period "
            "ELSE checkin_log.period END, source=excluded.source, "
            "checked_at=excluded.checked_at",
            (str(user_id), str(day), str(period or ""), str(source), stamp),
        )
        row = conn.execute(
            "SELECT * FROM checkin_log WHERE user_id=? AND day=?",
            (str(user_id), str(day)),
        ).fetchone()
    return _checkin_dict(row)


# ================= 会员每日签到自动领取记录（member_checkin_log） =================
def _member_checkin_dict(row):
    if row is None:
        return None
    d = dict(row)
    d["claimed"] = bool(int(d.get("claimed") or 0))
    return d


def get_member_checkin(db_path, user_id, day):
    """读某会员某天（UTC 日期）的积分领取记录；不存在返回 None。"""
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM member_checkin_log WHERE user_id=? AND day=?",
            (str(user_id), str(day)),
        ).fetchone()
    return _member_checkin_dict(row)


def is_member_claimed(db_path, user_id, day):
    """本地库是否已记录该日会员积分领取成功（今日领过就不再请求接口）。"""
    row = get_member_checkin(db_path, user_id, day)
    return bool(row and row.get("claimed"))


def list_member_checkins(db_path, user_id, limit=None):
    """按日期倒序取会员签到领取记录（排查 / 测试用）。"""
    sql = "SELECT * FROM member_checkin_log WHERE user_id=? ORDER BY day DESC"
    args = [str(user_id)]
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    with connect(db_path) as conn:
        rows = conn.execute(sql, args).fetchall()
    return [_member_checkin_dict(r) for r in rows]


def mark_member_claim(db_path, user_id, day, daily_point=0, catchup_days=0,
                      catchup_point=0, total_point=None, source="auto",
                      claimed_at=None, raw_json="", now=None):
    """记录会员每日签到已领取；同一天幂等，已有领取记录不覆盖时间与来源。

    返回该天最新记录。total_point 缺省按 daily_point + catchup_point 计算。
    """
    stamp = claimed_at or _local_stamp(now)
    existing = get_member_checkin(db_path, user_id, day)
    if existing and existing.get("claimed"):
        return existing
    daily = int(daily_point or 0)
    cdays = int(catchup_days or 0)
    cpoint = int(catchup_point or 0)
    total = (daily + cpoint) if total_point is None else int(total_point or 0)
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO member_checkin_log(user_id, day, claimed, daily_point, "
            "catchup_days, catchup_point, total_point, source, claimed_at, raw_json) "
            "VALUES (?,?,1,?,?,?,?,?,?,?) ON CONFLICT(user_id, day) DO UPDATE SET "
            "claimed=1, daily_point=excluded.daily_point, "
            "catchup_days=excluded.catchup_days, catchup_point=excluded.catchup_point, "
            "total_point=excluded.total_point, source=excluded.source, "
            "claimed_at=excluded.claimed_at, raw_json=excluded.raw_json",
            (str(user_id), str(day), daily, cdays, cpoint, total,
             str(source or ""), stamp, raw_json or ""),
        )
        row = conn.execute(
            "SELECT * FROM member_checkin_log WHERE user_id=? AND day=?",
            (str(user_id), str(day)),
        ).fetchone()
    return _member_checkin_dict(row)


def sync_member_checkin(db_path, user_id, info, today=None, now=None,
                        source="sync"):
    """把 info.checkIn.memberPoint 同步进 member_checkin_log（被动记录，不代签）。

    - 已领过的记录不降级、不覆盖领取时间；
    - 会员未开通/缺 memberPoint 不写记录；
    - dailyPoint>0 表示今日还未领：记一条 claimed=0 待领状态（供排查与去重）；
    - dailyPoint<=0 且会员有效：视为今日已领（可能已在别处领取），记 claimed=1；
      接口领完后不再给当日面额，按会员每日固定 100 分兜底入库。
    返回该天记录（未写返回 None）。
    """
    st = member_checkin_state(info)
    if st is None:
        return None
    today = str(today or utc_today())
    existing = get_member_checkin(db_path, user_id, today)
    if existing and existing.get("claimed"):
        return existing
    if not st.get("active"):
        return existing
    check_in = info.get("checkIn") if isinstance(info, dict) else {}
    raw = json.dumps(check_in or {}, ensure_ascii=False, separators=(",", ":"))
    if st.get("dailyPoint", 0) > 0:
        with connect(db_path) as conn:
            conn.execute(
                "INSERT INTO member_checkin_log(user_id, day, claimed, daily_point, "
                "catchup_days, catchup_point, total_point, source, claimed_at, raw_json) "
                "VALUES (?,?,0,?,?,?,0,?, '', ?) ON CONFLICT(user_id, day) DO UPDATE SET "
                "claimed=0, daily_point=excluded.daily_point, "
                "catchup_days=excluded.catchup_days, catchup_point=excluded.catchup_point, "
                "total_point=0, source=excluded.source, raw_json=excluded.raw_json",
                (str(user_id), today, int(st.get("dailyPoint") or 0),
                 int(st.get("catchUpDays") or 0), int(st.get("catchUpPoint") or 0),
                 str(source or ""), raw),
            )
            row = conn.execute(
                "SELECT * FROM member_checkin_log WHERE user_id=? AND day=?",
                (str(user_id), today),
            ).fetchone()
        return _member_checkin_dict(row)
    return mark_member_claim(
        db_path, user_id, today,
        daily_point=MEMBER_DAILY_POINT,
        catchup_days=int(st.get("catchUpDays") or 0),
        catchup_point=int(st.get("catchUpPoint") or 0),
        source=source, now=now, raw_json=raw,
    )


def indexes(db_path):
    """返回 (名称, 是否唯一, 列) 列表，供自测核对索引与唯一索引。"""
    with connect(db_path) as conn:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='matches'"
        ).fetchall()]
        out = []
        for name in names:
            info = conn.execute(
                "PRAGMA index_info('%s')" % name.replace("'", "''")
            ).fetchall()
            uniq = conn.execute("PRAGMA index_list(matches)").fetchall()
            is_unique = any(r[1] == name and r[2] for r in uniq)
            out.append((name, bool(is_unique), tuple(r[2] for r in info)))
        return out
