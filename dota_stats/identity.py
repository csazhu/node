"""多人身份与本地库导入：一个客户端查看自己 + 已导入伙伴的数据。

身份文件 identities.json 与 config.json 同级、同样含 refreshToken，
只放本机、不入库。外部 matches.db 只读取、不修改，对局按
(uid, endedAt) 唯一键合并进自己的库，重复导入自动排重。
"""

import json
import os

import storage

SELF_NAME = "自己"
KNOWN_NAMES = ("猪猪", "归海碧空", "Sniper")
ALL_PEOPLE = "全部玩家"
# 每日/每月统计的「按日期前缀过滤」里那一项「全部」：与玩家筛选无关，
# 不能复用 ALL_PEOPLE——改名成「全部玩家」后拿它做 startswith 会匹配不到任何日期。
ALL_DATES = "全部"
FILE_NAME = "identities.json"


def identities_path(app_dir):
    return os.path.join(app_dir, FILE_NAME)


def _self_identity(cfg):
    return {
        "uid": str(cfg["userId"]),
        "name": SELF_NAME,
        "is_self": True,
        "refresh_token": cfg.get("refreshToken", ""),
        "config_path": "",
        "db_path": "",
        "has_config": True,
        "has_db": True,
        "imported_at": "",
    }


def load(cfg, app_dir):
    """读回已导入身份；自己的 userId / refreshToken 永远以 config.json 为准。"""
    me = _self_identity(cfg)
    people = [me]
    path = identities_path(app_dir)
    if not os.path.isfile(path):
        return people
    try:
        with open(path, "r", encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return people
    for item in saved if isinstance(saved, list) else []:
        if not isinstance(item, dict):
            continue
        uid = str(item.get("uid") or "")
        if not uid:
            continue
        if uid == me["uid"]:
            # 导入的 config.json 就是自己：把「自己」显示成对方的名字，
            # 不再重复占一个身份位（总数保持 3 人）。
            if item.get("name") in KNOWN_NAMES:
                me["name"] = item["name"]
            me["has_config"] = bool(item.get("has_config", True))
            me["has_db"] = bool(item.get("has_db", True))
            continue
        if len(people) >= 3:
            break
        people.append({
            "uid": uid,
            "name": item.get("name") if item.get("name") in KNOWN_NAMES else SELF_NAME,
            "is_self": False,
            "refresh_token": item.get("refresh_token", ""),
            "config_path": item.get("config_path", ""),
            "db_path": item.get("db_path", ""),
            "has_config": bool(item.get("has_config")),
            "has_db": bool(item.get("has_db")),
            "imported_at": item.get("imported_at", ""),
        })
    return people


def save(people, app_dir):
    """写回身份（含密钥）；调用方保证该文件已在 .gitignore 中。"""
    path = identities_path(app_dir)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(people, f, ensure_ascii=False, indent=2)


def read_config(path):
    """校验外部 config.json：必须能拿到 userId 与 refreshToken。"""
    with open(path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    uid = str(cfg.get("userId") or "").strip()
    token = str(cfg.get("refreshToken") or "").strip()
    if not uid or not token:
        raise ValueError("config.json 缺少 userId 或 refreshToken")
    return {"uid": uid, "refresh_token": token}


def read_db_count(path):
    """校验外部 matches.db 并给出对局数；不是库或没表直接报错。"""
    if not os.path.isfile(path):
        raise ValueError("未找到 matches.db")
    try:
        with storage.connect(path) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='matches'"
            ).fetchone()
            if row is None:
                raise ValueError("所选文件不是战绩库（缺少 matches 表）")
            return conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"无法读取战绩库：{e}") from e


def import_person(people, app_dir, db_path, tz_offset, start_hour,
                  name, config_file, matches_file):
    """导入某人的两份文件并合并对局；返回 (people, 结果提示)。

    可重复导入：合并按 (uid, endedAt) 唯一键 INSERT OR IGNORE，新增数会归零。
    """
    from datetime import datetime

    info = read_config(config_file)
    count = read_db_count(matches_file)
    inserted = storage.import_matches_from_db(
        matches_file, db_path, info["uid"], tz_offset, start_hour
    )
    me = next((p for p in people if p["is_self"]), None)
    if me is not None and info["uid"] == me["uid"]:
        me["name"] = name
        me["has_config"] = True
        me["has_db"] = True
    else:
        person = next((p for p in people if p["uid"] == info["uid"]), None)
        if person is None:
            person = next((p for p in people if p["name"] == name), None)
        if person is None:
            person = {
                "uid": info["uid"], "name": name, "is_self": False,
                "refresh_token": "", "config_path": "", "db_path": "",
                "has_config": False, "has_db": False, "imported_at": "",
            }
            if len(people) < 3:
                people.append(person)
        person.update({
            "uid": info["uid"], "name": name,
            "refresh_token": info["refresh_token"],
            "config_path": config_file, "db_path": matches_file,
            "has_config": True, "has_db": True,
            "imported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
    save(people, app_dir)
    return people, f"导入成功 · 源文件 {count} 场 · 新增 {inserted} 场（重复已跳过）"
