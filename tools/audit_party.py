"""逐场回测组队判定：把库里每一场都拿出来，按源码公式重算一遍并核对落库值。

用法：
    python tools/audit_party.py                # 回测默认库 dota_stats/matches.db
    python tools/audit_party.py --db x.db      # 指定库
    python tools/audit_party.py --csv out.csv  # 同时导出逐场结果

输出三类信息：
1. 逐场明细：助攻 / 塔杀 / 击杀 / 积分 / 候选行为分倍率 / 判定 / 依据 / 复核结果
2. 汇总：依据分布、唯一解占比、按版本分布
3. 疑点：库值与现算不一致、公式无解、候选含 1.0 又含组队倍率的真歧义场

判定唯一性口径（源码 isTeamGame = 房间真人 ≥ 2，只有组队局乘 1.1/0.8/0.5）：
- 候选集合 == {1.0}          → 单人，唯一解（组队倍率全部还原不出积分）
- 候选集合不含 1.0            → 组队，唯一解（单排倍率还原不出积分）
- 候选集合同时含 1.0 与组队倍率 → 数学上真歧义，只能用次要依据

退出码：0 全部正常；1 存在异常（无解 / 库值不一致）。
"""

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dota_stats.domain import party_of, party_solutions  # noqa: E402

DEFAULT_DB = ROOT / "dota_stats" / "matches.db"


def _verdict(match):
    """返回 (是否组队, 依据, 倍率, 候选倍率列表, 唯一性)。"""
    sols = party_solutions(match)
    cms = sorted({cm for _tm, cm, _bonus in sols})
    party, src, cm = party_of(match)
    if not sols:
        uniq = "无解"
    elif cms == [1.0]:
        uniq = "唯一-单人"
    elif 1.0 not in cms:
        uniq = "唯一-组队"
    else:
        uniq = "真歧义"
    return party, src, cm, cms, uniq


def _consistent(party, cm, cms):
    """落库判定与自己反推出的候选集合是否自洽。"""
    if not cms:
        return False
    if party:
        return True if cm is not None and cm != 1.0 and cm in cms else (cm is None and 1.0 not in cms)
    return 1.0 in cms


def audit(db_path):
    conn = sqlite3.connect(str(db_path))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
    has_party = "party" in cols
    sql = ("SELECT id, user_id, ended_at, " +
           ("party, conduct_mult, party_src" if has_party else "-1, NULL, NULL") +
           ", raw_json FROM matches ORDER BY ended_at")
    rows = conn.execute(sql).fetchall()
    recs, problems = [], []
    for row_id, uid, ended, p_db, cm_db, src_db, raw in rows:
        try:
            m = json.loads(raw)
        except (TypeError, ValueError):
            problems.append((row_id, ended, "raw_json 解析失败"))
            continue
        party, src, cm, cms, uniq = _verdict(m)
        if not _consistent(party, cm, cms):
            problems.append((row_id, ended, "复核不自洽 候选=%s 判定=%s" % (cms, party)))
        if not has_party:
            pass  # 旧库没有判定三列，只回测公式本身
        elif (p_db, cm_db, src_db) != ((-1 if src == "unknown" else int(party)), cm, src):
            problems.append(
                (row_id, ended, "库值不一致 库=%s 现算=%s" % ((p_db, cm_db, src_db), (int(party), cm, src)))
            )
        if uniq == "无解":
            problems.append((row_id, ended, "公式无解，只能按助攻兜底"))
        recs.append({
            "id": row_id, "user_id": uid, "ended_at": ended, "version": m.get("version"),
            "assists": m.get("assists") or 0, "towerKills": m.get("towerKills") or 0,
            "kills": m.get("kills") or 0, "deaths": m.get("deaths") or 0,
            "win": bool(m.get("win")), "battlePoints": m.get("battlePoints") or 0,
            "difficulty": m.get("difficulty"), "candidates": cms,
            "party": bool(party), "src": src, "conduct_mult": cm, "uniq": uniq,
            "agree_assists": ((m.get("assists") or 0) > 0) == bool(party),
        })
    return recs, problems


def _print_table(recs):
    head = "%4s %-16s %-6s %3s %3s %4s %3s %5s %-14s %-4s %-9s %s" % (
        "id", "时间", "版本", "助", "塔", "杀/死", "胜", "积分", "候选倍率", "判定", "依据", "唯一性")
    print(head)
    print("-" * len(head))
    for r in recs:
        print("%4d %-16s %-6s %3d %3d %2d/%-2d %3s %5d %-14s %-4s %-9s %s" % (
            r["id"], r["ended_at"][:16].replace("T", " "), r["version"] or "-",
            r["assists"], r["towerKills"], r["kills"], r["deaths"],
            "胜" if r["win"] else "负", r["battlePoints"],
            str(r["candidates"]), "组队" if r["party"] else "单人",
            r["src"], r["uniq"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description="逐场回测组队判定")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--csv", default="")
    args = ap.parse_args(argv)
    if not Path(args.db).exists():
        print("库不存在：%s" % args.db)
        return 2
    recs, problems = audit(args.db)
    print("== 逐场明细（%d 场）" % len(recs))
    _print_table(recs)

    print("\n== 汇总")
    print("  判定：组队 %d / 单人 %d" % (
        sum(1 for r in recs if r["party"]), sum(1 for r in recs if not r["party"])))
    print("  依据：%s" % dict(Counter(r["src"] for r in recs)))
    print("  唯一性：%s" % dict(Counter(r["uniq"] for r in recs)))
    print("  与助攻口径一致：%d / %d" % (
        sum(1 for r in recs if r["agree_assists"]), len(recs)))
    by_ver = defaultdict(Counter)
    for r in recs:
        by_ver[r["version"] or "-"]["组队" if r["party"] else "单人"] += 1
    for ver in sorted(by_ver):
        print("  版本 %-6s %s" % (ver, dict(by_ver[ver])))

    print("\n== 疑点（%d）" % len(problems))
    for row_id, ended, why in problems:
        print("  #%s %s %s" % (row_id, ended, why))
    if not problems:
        print("  无：全部场次判定自洽且与库值一致")

    if args.csv:
        import csv
        with open(args.csv, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(recs[0].keys()))
            w.writeheader()
            for r in recs:
                row = dict(r)
                row["candidates"] = ",".join(str(x) for x in r["candidates"])
                row["party"] = "组队" if r["party"] else "单人"
                w.writerow(row)
        print("\n已导出 %s" % args.csv)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
