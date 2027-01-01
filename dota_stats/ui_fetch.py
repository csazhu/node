"""App Mixin：可抢占取数线程组、结果轮询、自动刷新开关与按钮特效。"""

import json
import queue
import threading
import storage
from datetime import datetime
from .config import (
    FETCH_MAX_ATTEMPTS, FETCH_NOTICE_MS, FETCH_RETRY_INTERVAL_S, FETCH_SPIN_MS,
    PREF_AUTO_CHECKIN, PREF_AUTO_REFRESH,
)
from .domain import (
    MEMBER_DAILY_POINT, checkin_full, checkin_summary, checkin_today_gain,
    member_checkin_state, member_expire_text, pending_point_text, total_level,
)
from .network import AlreadyCheckedIn, FetchCancelled, fetch_with_retry


class UIFetchMixin:

    # ================= 手动刷新 / 自动刷新开关 =================
    def refresh(self):
        """手动刷新：立刻启动一组新线程抓数据；本组未结束前重复点击无效。

        不等待 5 秒定时器：若此刻有一组自动轮在途，新组会抢占它（旧组 cancel
        置位、旧结果按 seq 丢弃），保证点击后立刻重新取数。
        """
        if self._closed or self._manual_busy:
            return
        self._begin_fetch(manual=True)

    def _load_auto_refresh_pref(self):
        """读取自动刷新开关的持久化状态；库不可读或没记过则用 config 默认值。"""
        fallback = bool(int(self.cfg.get("autoRefresh", 0) or 0))
        try:
            saved = storage.get_meta(self.db_path, PREF_AUTO_REFRESH, None)
        except Exception:
            return fallback
        if saved in ("0", "1"):
            return saved == "1"
        return fallback

    def _save_auto_refresh_pref(self, enabled):
        """即时落盘：库不可写时静默跳过，不影响本次开关是否生效。"""
        try:
            storage.set_meta(self.db_path, PREF_AUTO_REFRESH, "1" if enabled else "0")
        except Exception:
            pass

    def _on_auto_toggle(self):
        """勾选才启用 5 秒自动刷新；取消勾选立即取消待触发的定时器，
        并把本次选择写进本地库，供下次启动沿用（R005）。"""
        if self._closed:
            return
        on = bool(self.auto_var.get())
        self.ctrl.set_enabled(on)
        self._save_auto_refresh_pref(on)

    # ================= 自动签到开关与执行 =================
    _NOTICE_SENTINEL = object()

    def _load_auto_checkin_pref(self):
        """自动签到默认开启；库里保存过开关就沿用，库不可读/无记录回落 config。"""
        raw = self.cfg.get("autoCheckin", 1)
        try:
            fallback = bool(int(raw))
        except (TypeError, ValueError):
            fallback = True
        try:
            saved = storage.get_meta(self.db_path, PREF_AUTO_CHECKIN, None)
        except Exception:
            return fallback
        if saved in ("0", "1"):
            return saved == "1"
        return fallback

    def _save_auto_checkin_pref(self, enabled):
        try:
            storage.set_meta(self.db_path, PREF_AUTO_CHECKIN, "1" if enabled else "0")
        except Exception:
            pass

    def _auto_checkin_enabled(self):
        """当前自动签到开关（读本地库，子线程与主线程都能安全调用）。"""
        return self._load_auto_checkin_pref()

    def _on_auto_checkin_toggle(self):
        """勾选/取消自动签到：即时落盘；重新勾上立刻取一轮，未签到就会补签。"""
        if self._closed:
            return
        on = bool(self.auto_checkin_var.get())
        self._save_auto_checkin_pref(on)
        if not on:
            return
        if self._fetch_busy:
            self._checkin_due = True
        else:
            self._begin_fetch()

    def _sync_member_checkin_record(self, uid, info, today=None):
        """把 info.checkIn.memberPoint 同步进本地会员签到表（只写库，不发请求）。

        返回本次是否新增/改变了领取状态（供取数线程决定要不要触发一次重绘）。
        """
        day = today or storage.utc_today()
        try:
            before = storage.get_member_checkin(self.db_path, uid, day)
            after = storage.sync_member_checkin(self.db_path, uid, info, day)
        except Exception:
            return False
        if after is None or not after.get("claimed"):
            return False        # 仅记录待领状态，不改变界面展示，无需触发重绘
        if before is None or not before.get("claimed"):
            return True
        return any(
            before.get(k) != after.get(k)
            for k in ("daily_point", "catchup_days", "catchup_point", "total_point")
        )

    def _auto_checkin_worker(self, uid, fetcher, info, cancel, max_attempts, retry_s):
        """取数子线程内执行：签到板同步入库；只对自己的账号自动签到/领会员积分。

        - 所有已导入成员的周年庆签到板状态都同步入库（被动展示，不代签）；
        - 普通签到（/check-in-board）与会员每日积分领取（/check-in）只对自己的
          账号（uid == self.uid）执行，绝不替其他成员做决定；
        - 会员每日领取没有开关：取到 info 就领，今日已领（本地库有记录）则跳过；
        - 只访问 SQLite 与网络，不碰任何 Tk 控件（R009）。
        返回 (最新 info, 是否有更新后的 info 需要覆盖快照)。
        """
        if not isinstance(info, dict):
            return info, False
        today = storage.utc_today()
        board = info.get("checkInBoard")
        try:
            storage.sync_checkin_board(self.db_path, uid, board, today)
        except Exception:
            pass
        if uid != getattr(self, "uid", None):
            return info, False        # 别人的账号只展示，不代签、不代领
        if cancel.is_set() or self._closed:
            return info, False
        # 自己的会员签到状态先入库（已领过时后续不会再请求会员签到接口）
        member_state_changed = self._sync_member_checkin_record(uid, info, today)
        cur, changed = self._anniversary_checkin_worker(
            uid, fetcher, info, today, cancel, max_attempts, retry_s)
        if cancel.is_set() or self._closed:
            return cur, bool(changed or member_state_changed)
        cur, member_posted = self._member_checkin_worker(
            uid, fetcher, cur, today, cancel, max_attempts, retry_s)
        return cur, bool(changed or member_posted or member_state_changed)

    def _anniversary_checkin_worker(self, uid, fetcher, info, today, cancel,
                                    max_attempts, retry_s):
        """周年庆签到板每日签到（仅自己的账号）：返回 (最新 info, 是否更新)。"""
        board = info.get("checkInBoard")
        try:
            if storage.is_checked_in(self.db_path, uid, today):
                return info, False
        except Exception:
            pass
        if not isinstance(board, dict) or board.get("checkedToday"):
            return info, False
        if checkin_full(board):
            return info, False        # 本期 28 天已翻满，不用再签
        if not self._auto_checkin_enabled():
            return info, False
        if cancel.is_set() or self._closed:
            return info, False

        def attempt():
            try:
                return fetcher.fetch_checkin()
            except AlreadyCheckedIn:
                return self._NOTICE_SENTINEL

        try:
            resp, err = fetch_with_retry(attempt, cancel, max_attempts, retry_s)
        except FetchCancelled:
            return info, False
        if err or resp is None:
            return info, False         # 签到失败：保持未签到，下一轮自动重试

        if resp is self._NOTICE_SENTINEL:
            # 409：别处已经签过，回查一次签到板补全状态与奖励
            try:
                fetched, err2 = fetch_with_retry(
                    fetcher.fetch_info, cancel, max_attempts, retry_s)
            except FetchCancelled:
                return info, False
            if err2 or not isinstance(fetched, dict):
                return info, False
            try:
                storage.sync_checkin_board(
                    self.db_path, uid, fetched.get("checkInBoard"), today)
            except Exception:
                pass
            return fetched, True

        new_info = None
        resp_has_board = (
            isinstance(resp, dict) and isinstance(resp.get("checkInBoard"), dict))
        if resp_has_board and "seasonLevel" in resp:
            new_info = resp  # 完整 info 响应
        else:
            # 响应不是完整 info（缺签到板或资料字段）：回查一次 info 拿最新签到文字
            try:
                fetched, err2 = fetch_with_retry(
                    fetcher.fetch_info, cancel, max_attempts, retry_s)
            except FetchCancelled:
                return info, False
            if not err2 and isinstance(fetched, dict):
                new_info = fetched
        if new_info is None and resp_has_board:
            # 回查失败时只把新签到板并进旧 info，别把其它资料字段冲掉
            merged = dict(info)
            merged["checkInBoard"] = resp["checkInBoard"]
            new_info = merged
        if new_info is not None:
            try:
                storage.sync_checkin_board(
                    self.db_path, uid, new_info.get("checkInBoard"), today,
                    source="auto")
                if not storage.is_checked_in(self.db_path, uid, today):
                    storage.mark_checkin(
                        self.db_path, uid, today, source="auto",
                        period=str(board.get("period") or ""))
            except Exception:
                pass
            return new_info, True
        # 签到成功但拿不到最新签到板：先记已签到防重复，下一轮刷新补奖励明细
        try:
            storage.mark_checkin(
                self.db_path, uid, today, source="auto",
                period=str(board.get("period") or ""))
        except Exception:
            pass
        return info, False

    @staticmethod
    def _merge_member_checkin_info(info, resp):
        """把会员签到响应（player + memberPoint）并回旧 info；无有效数据返回 None。"""
        player = resp.get("player") if isinstance(resp.get("player"), dict) else None
        mp = resp.get("memberPoint") if isinstance(resp.get("memberPoint"), dict) else None
        if player is None and mp is None:
            return None
        merged = dict(info)
        if player:
            for k, v in player.items():
                if k in ("checkInBoard", "properties") and not v:
                    continue
                merged[k] = v
        check_in = (
            dict(info.get("checkIn")) if isinstance(info.get("checkIn"), dict) else {}
        )
        if isinstance(player, dict) and isinstance(player.get("checkIn"), dict):
            check_in.update(player["checkIn"])
        if mp is not None:
            check_in["memberPoint"] = mp
        else:
            check_in["memberPoint"] = {
                "dailyPoint": 0, "catchUpDays": 0, "catchUpPoint": 0,
            }
        merged["checkIn"] = check_in
        return merged

    def _member_checkin_worker(self, uid, fetcher, info, today, cancel,
                               max_attempts, retry_s):
        """会员每日积分自动领取（无开关，仅自己的账号）：返回 (最新 info, 是否更新)。

        今日已领（本地库有 claimed=1 记录）直接跳过，不再请求会员签到接口；
        info 显示 dailyPoint<=0（未开通/已领）同样不请求。补签与今日签到是
        同一个无参数 POST，服务端一并处理并返回 memberPoint + player。
        """
        self._sync_member_checkin_record(uid, info, today)
        try:
            if storage.is_member_claimed(self.db_path, uid, today):
                return info, False
        except Exception:
            pass
        st = member_checkin_state(info)
        if not st or not st.get("claimable"):
            return info, False
        if cancel.is_set() or self._closed:
            return info, False
        try:
            resp, err = fetch_with_retry(
                fetcher.fetch_member_checkin, cancel, max_attempts, retry_s)
        except FetchCancelled:
            return info, False
        if err or not isinstance(resp, dict):
            return info, False
        # 领取成功（含补签）：先落库，防止本轮/下一轮重复请求
        try:
            storage.mark_member_claim(
                self.db_path, uid, today,
                daily_point=st.get("dailyPoint", 0),
                catchup_days=st.get("catchUpDays", 0),
                catchup_point=st.get("catchUpPoint", 0),
                source="auto",
                raw_json=json.dumps(resp, ensure_ascii=False, separators=(",", ":")),
            )
        except Exception:
            pass
        new_info = self._merge_member_checkin_info(info, resp)
        if new_info is None:
            # 409 空包等：回查完整 info 拿最新等级与签到状态
            try:
                fetched, err2 = fetch_with_retry(
                    fetcher.fetch_info, cancel, max_attempts, retry_s)
            except FetchCancelled:
                return info, False
            if not err2 and isinstance(fetched, dict):
                new_info = fetched
        if new_info is None:
            return info, False
        self._sync_member_checkin_record(uid, new_info, today)
        return new_info, True

    # ---------- 刷新中特效：只在手动刷新的那组线程在途时显示 ----------
    _SPIN_FRAMES = ("◐", "◓", "◑", "◒")

    def _set_refresh_label(self, text):
        btn = getattr(self, "btn_refresh", None)
        if btn is None or self._closed:
            return
        try:
            btn.config(text=text)
        except Exception:
            pass  # 窗口销毁过程中不再碰控件

    def _start_spin(self):
        self._stop_spin()
        self._spin_active = True
        self._spin_idx = 0
        self._tick_spin()

    def _tick_spin(self):
        if self._closed or not self._spin_active:
            return
        frame = self._SPIN_FRAMES[self._spin_idx % len(self._SPIN_FRAMES)]
        self._spin_idx += 1
        self._set_refresh_label(f"{frame} 刷新中")
        self._spin_timer = self.root.after(FETCH_SPIN_MS, self._tick_spin)

    def _stop_spin(self):
        self._spin_active = False
        if self._spin_timer is not None:
            try:
                self.root.after_cancel(self._spin_timer)
            except Exception:
                pass
            self._spin_timer = None
        self._set_refresh_label("刷新")

    # ---------- 按钮下方结果小字：刷新中… / 刷新完成 / 刷新失败 ----------
    def _set_refresh_notice(self, text, style="Muted.TLabel", keep_ms=None):
        """更新按钮下方小字；keep_ms 给定时到点自动清空（空格保行高）。

        只改文字与样式，不动状态栏、不碰鼠标光标（R034/R010）。
        """
        lbl = getattr(self, "lbl_refresh_state", None)
        if lbl is None or self._closed:
            return
        self._cancel_notice_timer()
        try:
            lbl.config(text=text, style=style)
        except Exception:
            return  # 窗口销毁过程中不再碰控件
        if keep_ms:
            self._notice_timer = self.root.after(keep_ms, self._clear_refresh_notice)

    def _clear_refresh_notice(self):
        self._notice_timer = None
        lbl = getattr(self, "lbl_refresh_state", None)
        if lbl is None or self._closed:
            return
        try:
            lbl.config(text=" ", style="Muted.TLabel")
        except Exception:
            pass

    def _cancel_notice_timer(self):
        if getattr(self, "_notice_timer", None) is not None:
            try:
                self.root.after_cancel(self._notice_timer)
            except Exception:
                pass
            self._notice_timer = None

    def _begin_fetch(self, manual=False):
        """启动一组取数线程：3 接口各一线程并行，成功即止，失败最多 5 次、间隔 0.5s。

        手动刷新会抢占上一组：旧组 cancel 置位后旧线程快速退出、旧结果按 seq 丢弃，
        新组立即开跑；自动轮若撞上在途的一组则跳过并重排定时器，保证不并发堆叠。
        子线程只入队结果，所有界面操作仍由主线程 _poll_results 完成（R009）。
        """
        if self._closed:
            return
        if manual:
            if self._manual_busy:
                return
        elif self._fetch_busy:
            # 有组在途（多为一组手动刷新）：自动轮不叠加，在途那轮收尾会重排
            self.ctrl.finished()
            return

        self._maybe_refresh_version()

        # 作废旧组，开新组：seq 用于丢弃旧结果，cancel 用于让旧线程立刻退出
        self._round_cancel.set()
        cancel = threading.Event()
        self._round_cancel = cancel
        self._fetch_seq += 1
        seq = self._fetch_seq
        self._fetch_busy = True
        if manual:
            self._manual_busy = True
            self._start_spin()
            self._set_refresh_notice("刷新中…")

        self._round = {
            "seq": seq, "ranking": None, "info": None, "recent": None,
            "warnings": [], "failed": set(), "done": 0, "changed": False,
            "total": 3 * len(self.identities),
        }
        if not self._rendered_once:
            if not str(self.lbl_status.cget("text")).startswith("用户"):
                self.lbl_status.config(text="正在加载数据...")

        max_attempts = int(self.cfg.get("fetchMaxAttempts", FETCH_MAX_ATTEMPTS))
        retry_s = float(self.cfg.get(
            "fetchRetryIntervalMs", FETCH_RETRY_INTERVAL_S * 1000)) / 1000
        specs = (
            ("ranking", "fetch_ranking", "排行榜"),
            ("info", "fetch_info", "会员/赛季资料"),
            ("recent", "fetch_recent", "近期战绩"),
        )
        threads = []
        self._round_threads = threads

        def worker(k, f, lab, uid, fetcher):
            """单接口线程：重试到成功或次数用尽；组结束/被抢占即 return，线程随之关闭。

            所有接口（排行榜 / 会员赛季资料 / 近期战绩）都在此线程里异步写入 SQLite，
            只把「是否变化(changed)/新增条数(inserted)」的轻量标记带回主线程，
            主线程据此决定是否重绘界面（详见 R060）。
            """
            try:
                try:
                    res, err = fetch_with_retry(f, cancel, max_attempts, retry_s)
                except FetchCancelled:
                    return
                if cancel.is_set() or self._closed:
                    return
                if err or res is None:
                    self._results.put((k, res, err, lab, seq, uid))
                    return
                try:
                    if k in ("ranking", "info"):
                        # 快照按 uid 分桶，三人各自独立比对变化
                        changed = storage.save_snapshot(
                            self.db_path, uid, k,
                            json.dumps(res, ensure_ascii=False, separators=(",", ":")),
                        )
                        if k == "info":
                            # 自动签到：签到板同步入库；未签到且开启自动签到就
                            # 去签到，拿到新签到板后覆盖快照并置 changed，让主线程
                            # 立即重绘界面上的签到积分 / 今日签到文字。
                            try:
                                after, posted = self._auto_checkin_worker(
                                    uid, fetcher, res, cancel, max_attempts, retry_s)
                            except Exception:
                                after, posted = res, False
                            if posted and isinstance(after, dict):
                                storage.save_snapshot(
                                    self.db_path, uid, k,
                                    json.dumps(after, ensure_ascii=False,
                                               separators=(",", ":")),
                                )
                                # 自动签到/会员领取已落地：即使快照未变也要重绘，
                                # 让界面的签到文字/今日100分立即更新（R076）
                                changed = True
                        res = {"__db_written__": True, "changed": changed}
                    elif k == "recent":
                        # 近期战绩：写库后只回新增条数，大对象留库里不回主线程
                        matches = res if isinstance(res, list) else (
                            res.get("matches") if isinstance(res, dict) else None) or []
                        inserted = storage.upsert_matches(
                            self.db_path, uid, matches,
                            self.tz_offset, self.day_start_hour,
                        )
                        res = {"__db_written__": True, "inserted": inserted}
                except Exception as e:
                    err = f"写库失败：{e}"
                self._results.put((k, res, err, lab, seq, uid))
            finally:
                try:
                    threads.remove(threading.current_thread())
                except ValueError:
                    pass

        for person in self.identities:
            uid = person["uid"]
            fetcher = self.fetchers.get(uid, self.fetcher)
            for key, fn_name, label in specs:
                t = threading.Thread(
                    target=worker,
                    args=(key, getattr(fetcher, fn_name), label, uid, fetcher),
                    daemon=True, name=f"fetch-{key}-{uid}-{seq}",
                )
                threads.append(t)
                t.start()
        # 首次轮询也交回事件循环：子线程只入队，主线程异步取回；顺带保证
        # 首轮「正在加载数据...」不会在 _begin_fetch 内被同步清掉。
        self.root.after(20, lambda s=seq: self._poll_results(s))

    def _poll_results(self, seq=None):
        """主线程轮询：一次排空队列，只认当前有效组 seq，旧组结果直接丢弃。"""
        if self._closed:
            return
        if seq is None:
            seq = self._fetch_seq
        if seq != self._fetch_seq or self._round is None:
            return  # 本组已被抢占：停掉这条轮询链，避免两条链重复计数
        while True:
            try:
                item = self._results.get_nowait()
            except queue.Empty:
                break
            key, res, err, label, rseq = item[:5]
            uid = item[5] if len(item) > 5 else self.uid
            if rseq != seq:
                continue  # 旧组残留结果，丢弃
            r = self._round
            r[key] = res
            if err:
                r["warnings"].append(f"{label} 请求失败（{err.split(':', 1)[0]}）")
                r["failed"].add(label)
            else:
                handler = getattr(self, f"_on_data_{key}", None)
                if handler:
                    handler(res, uid)
            r["done"] += 1
            if r["done"] >= r.get("total", 3):
                self._finish_round()
                return
        self.root.after(20, lambda s=seq: self._poll_results(s))

    # ---------- 各接口独立处理：读库 + 按变化重绘 ----------
    def _on_data_ranking(self, payload, uid=None):
        """排行榜：取数线程已写库；这里只按 changed 决定是否重绘。

        payload 为写库标记（含 changed）时从库读取最新排名；测试/兜底路径
        直接传入原始 dict，兼容 render() 旧调用。
        """
        if payload is None:
            return
        if isinstance(payload, dict) and payload.get("__db_written__"):
            if not payload.get("changed", True):
                return  # 库内容未变，不重绘（无感知刷新）
            raw = storage.load_snapshot(self.db_path, uid or self.uid, "ranking")
            if not raw:
                return
            try:
                ranking = json.loads(raw)
            except Exception:
                return
        else:
            ranking = payload  # 测试/兜底：直接给 dict
        if not isinstance(ranking, dict):
            return
        new_rank = ranking.get("rank", "-")
        profile = self.profiles.setdefault(uid or self.uid, {})
        if new_rank != profile.get("rank") or not self._rendered_once:
            profile["rank"] = new_rank
            if uid in (None, self.uid):
                self._last_rank = new_rank
            self._render_cards()
            if self._round is not None:
                self._round["changed"] = True

    def _info_fields(self, info):
        """从会员/赛季资料原始响应抽取需要展示与计算的字段（与接口字段一一对应）。

        info 通常是接口原始响应（带 checkInBoard）；render / collect 兜底路径传入
        的已是聚合后的 profile 字段，此时没有 checkInBoard，直接沿用其中的
        签到积分与签到状态，避免把真实积分误算成 0。
        """
        season_level = info.get("seasonLevel")
        member_level = info.get("memberLevel")
        if isinstance(info.get("checkInBoard"), dict):
            points, checked = checkin_summary(info["checkInBoard"])
            today_text, _ = checkin_today_gain(info["checkInBoard"])
            full = checkin_full(info["checkInBoard"])
        else:
            points, checked = info.get("checkinPoints"), info.get("checkinToday")
            today_text = info.get("checkinTodayText")
            full = info.get("checkinFull")
        member_st = member_checkin_state(info)
        if member_st is not None:
            _member_claimed = bool(
                member_st["active"] and member_st["dailyPoint"] <= 0)
            _member_point = (
                (member_st["dailyPoint"] or MEMBER_DAILY_POINT)
                if _member_claimed else 0
            )
            _member_pending = bool(
                member_st["active"] and member_st["dailyPoint"] > 0)
        else:
            _member_claimed = bool(info.get("memberClaimedToday"))
            _member_point = int(info.get("memberTodayPoint") or 0)
            _member_pending = bool(info.get("memberCheckinPending"))
        return {
            "seasonLevel": season_level,
            "seasonNeed": (
                (info.get("seasonNextLevelPoint") or 0) - (info.get("seasonCurrrentLevelPoint") or 0)
                if season_level is not None else None
            ),
            "memberLevel": member_level,
            "memberNeed": (
                (info.get("memberNextLevelPoint") or 0) - (info.get("memberCurrentLevelPoint") or 0)
                if member_level is not None else None
            ),
            # 个人等级 = 勇士 + 会员；周年庆签到积分、今日签到状态与今日奖励文案
            "totalLevel": total_level(season_level, member_level),
            # 属性未加点提示：聚合 profile 兜底沿用已有值，原始 info 按 useableLevel 计算
            "pendingPoint": (
                pending_point_text(info.get("useableLevel"))
                if "useableLevel" in info else info.get("pendingPoint")
            ),
            "checkinPoints": points,
            "checkinToday": checked,
            "checkinTodayText": today_text,
            # 本期签到板是否已翻满 28 天：满后不再提示「今日未签到」
            "checkinFull": full,
            # 会员每日积分签到：今日是否已领 + 今日奖励积分（自己的账号以本地库为准）
            "memberClaimedToday": _member_claimed,
            "memberTodayPoint": _member_point,
            # 会员有效且今日未领：缺口后提示「会员未签到」
            "memberCheckinPending": _member_pending,
            "matchCount": info.get("matchCount"),
            "winCount": info.get("winCount"),
            "memberPointTotal": info.get("memberPointTotal") or 0,
            "memberCurrPoint": info.get("memberCurrentLevelPoint") or 0,
            "memberNextPoint": info.get("memberNextLevelPoint") or 0,
            # 会员到期日：聚合后的 profile（测试/render 兜底）直接沿用已有值
            "memberExpire": (
                member_expire_text(info)
                if isinstance(info.get("member"), dict)
                else info.get("memberExpire")
            ),
            "seasonPointTotal": info.get("seasonPointTotal") or 0,
            "seasonCurrPoint": info.get("seasonCurrrentLevelPoint") or 0,
            "seasonNextPoint": info.get("seasonNextLevelPoint") or 0,
        }

    def _apply_member_claim_fields(self, fields, uid):
        """会员每日签到展示字段：自己的账号按本地库今日领取记录为准。

        其他成员不代领，但直接沿用接口给出的会员签到状态（已领显示
        「今日100分」、未领提示「会员未签到」），不改动本地库；自己的
        账号若本地库已有今日记录，以库为准（claimed / daily_point），
        避免旧 info 快照把已领状态冲掉。
        """
        if uid != getattr(self, "uid", None):
            return fields
        try:
            rec = storage.get_member_checkin(self.db_path, uid, storage.utc_today())
        except Exception:
            return fields
        if rec is not None:
            claimed = bool(rec.get("claimed"))
            fields["memberClaimedToday"] = claimed
            fields["memberTodayPoint"] = (
                int(rec.get("daily_point") or 0) if claimed else 0
            )
            if claimed:
                fields["memberCheckinPending"] = False
        else:
            # 本地库今日无记录就不显示「今日100分」：避免跨日后仍用昨天的旧快照
            # 误显示已领；「未签到」仍可按本次接口的 dailyPoint 提示
            fields["memberClaimedToday"] = False
            fields["memberTodayPoint"] = 0
        return fields

    def _on_data_info(self, payload, uid=None):
        """会员/赛季资料：取数线程已写库；这里只按 changed 决定是否重绘。

        读库拿到的原始响应字段保持 camelCase 口径不变；测试/兜底路径直接
        传入 profile dict（与 build_profile 输出字段同名）兼容 render()。
        """
        if payload is None:
            return
        if isinstance(payload, dict) and payload.get("__db_written__"):
            if not payload.get("changed", True):
                return  # 库内容未变，不重绘（无感知刷新）
            raw = storage.load_snapshot(self.db_path, uid or self.uid, "info")
            if not raw:
                return
            try:
                info = json.loads(raw)
            except Exception:
                return
        else:
            info = payload  # 测试/兜底：直接给 dict
        if not isinstance(info, dict):
            return
        fields = self._apply_member_claim_fields(
            self._info_fields(info), uid if uid is not None else self.uid)
        profile = self.profiles.setdefault(uid or self.uid, {})
        if fields != profile or not self._rendered_once:
            profile.update(fields)
            if uid in (None, self.uid):
                self._last_info_fields = fields
            self._render_cards()
            if uid in (None, self.uid):
                self._render_member_table()
                self._on_self_toggle(keep_manual=True)
            if self._round is not None:
                self._round["changed"] = True

    def _on_data_recent(self, recent, uid=None):
        """近期战绩写库后只回新增条数；这里按是否有新插入决定是否刷新界面。

        库内对局无新增/更新则不刷新（无感知刷新），只有插入条数 > 0 才从库重读重绘。
        """
        if not isinstance(recent, dict):
            return
        if recent.get("inserted", 0) == 0:
            return
        self._refresh_from_db()

    def _refresh_from_db(self, force=False):
        """界面唯一数据源：所有人的战绩 / 统计都按 uid 从库读取后合并。

        签名包含每个身份的场数与最新时间，任一人有新数据都会触发重绘。
        """
        if self._closed:
            return
        try:
            sig = tuple(storage.stats_signature(self.db_path, p["uid"])
                        for p in self.identities)
            if not force and sig == self._last_db_sig and self._rows_rendered:
                return
            self._last_db_sig = sig
            rows, days, months, avgs = [], [], [], []
            for person in self.identities:
                uid = person["uid"]
                who = person["name"]
                # 今日/昨日获得的勇士积分（按游戏日口径，界面只读库）
                self.today_points[uid] = storage.today_points(self.db_path, uid)
                self.yesterday_points[uid] = storage.yesterday_points(self.db_path, uid)
                self.today_tasks[uid] = storage.today_tasks(self.db_path, uid)
                self.yesterday_tasks[uid] = storage.yesterday_tasks(self.db_path, uid)
                matches = storage.fetch_matches(self.db_path, uid)
                part_rows, _, avg = self.fetcher.derive_rows_days({"matches": matches})
                for r in part_rows:
                    r["uid"] = uid
                    r["who"] = who
                    r["sort_time"] = r.get("time", "")
                rows.extend(part_rows)
                for d in storage.daily_stats(self.db_path, uid, days=None):
                    d["uid"], d["who"] = uid, who
                    days.append(d)
                for m in storage.monthly_stats(self.db_path, uid):
                    m["uid"], m["who"] = uid, who
                    months.append(m)
                avgs.append(avg)
            rows.sort(key=lambda r: r.get("sort_time", r["time"]), reverse=True)
            days.sort(key=lambda d: d["date"], reverse=True)
            months.sort(key=lambda m: m["date"], reverse=True)
            avg = avgs[0] if avgs else 0  # 勇士预测仍按自己场均口径
            self._render_cards()  # 今日积分变了才更新（签名比对，无变化不重绘）
        except Exception:
            return  # 读库失败保留上一轮内容，下一轮再试
        self._apply_recent_data(rows, days, avg, months)

    def _apply_recent_data(self, rows, days, avg, months=None):
        """库内聚合结果的统一落盘：独立比对后只重绘变动区块。"""
        rows_changed = (rows != self.rows)
        days_changed = (days != self.days)
        months_changed = months is not None and (months != self.months)
        if months is not None:
            self.months = months
        if (rows_changed or days_changed or months_changed
                or not self._days_rendered or not self._rows_rendered
                or not self._months_rendered):
            self.rows = rows
            self.days = days
            self.avg_duration = avg
            if days_changed or not self._days_rendered:
                self._render_days()
                self._days_rendered = True
            if months_changed or not self._months_rendered:
                self._render_months()
                self._months_rendered = True
            if rows_changed or not self._rows_rendered:
                self._refresh_hero_options()
                self.apply_filter()
                self._render_best()
                self._rows_rendered = True
            self._render_member_table()
            self._on_self_toggle(keep_manual=True)
            if self._round is not None:
                self._round["changed"] = True

    def _finish_round(self):
        """一组三接口收齐后的收尾：关掉这组线程状态、恢复按钮，再推进自动刷新。"""
        r = self._round
        self._round = None
        self._fetch_busy = False
        self._round_threads = []
        manual_done = self._manual_busy
        self._manual_busy = False
        if manual_done:
            self._stop_spin()  # 仅手动轮有特效；自动轮完全无感知，不碰按钮与状态栏
            self._settle_manual_notice(r)
        if r is None:
            return
        try:
            # 接口失败保持静默：失败接口保留上一轮旧内容（R034）；首轮清掉
            # 「正在加载数据...」，之后自动轮不动状态栏。
            if not self._rendered_once:
                if not str(self.lbl_status.cget("text")).startswith("用户"):
                    self.lbl_status.config(text="", style="Muted.TLabel")
            # 仅在有接口真正变动时才刷新「更新于」时间戳，避免无变化时跳动
            if r["changed"]:
                self.lbl_updated.config(
                    text=f"更新于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                )
        finally:
            self._rendered_once = True
            if not self._closed:
                self.ctrl.finished()  # 勾上自动刷新才会安排 5 秒后的下一轮
                if self._checkin_due and not self._fetch_busy:
                    self._checkin_due = False
                    self._begin_fetch()  # 刚勾上自动签到但上一轮已在途：补一轮

    def _settle_manual_notice(self, r):
        """手动轮收尾的结果小字：全部接口成功→「刷新完成 HH:MM」，有失败→「刷新失败」。"""
        if r is None:
            self._set_refresh_notice("刷新失败", "Error.TLabel", FETCH_NOTICE_MS)
            return
        if r.get("failed"):
            self._set_refresh_notice("刷新失败", "Error.TLabel", FETCH_NOTICE_MS)
        else:
            self._set_refresh_notice(
                f"刷新完成 {datetime.now().strftime('%H:%M')}",
                "Success.TLabel", FETCH_NOTICE_MS,
            )

    def _data_signature(self, data):
        """取展示内容相关的字段做比对；排除 updatedAt 等每次刷新都变的时间戳。"""
        return (
            data.get("profile"),
            data.get("rows"),
            data.get("days"),
            data.get("warnings") or [],
            data.get("failed") or [],
            data.get("avgDurationSec"),
        )

    def _data_unchanged(self, data):
        """所有接口数据与上次写入一致则视为未变：不重绘、不写入界面。"""
        sig = self._data_signature(data)
        if self._last_data_sig is not None and sig == self._last_data_sig:
            return True
        self._last_data_sig = sig
        return False

    def _finish(self, data, err):
        """刷新结束：比对后写入 / 兜底，然后安排下一轮。

        接口失败保持静默（详见 R034）：状态栏不显示失败提示、状态灯不转红，
        失败接口保留旧内容，由自动刷新下一轮重试。
        """
        if self._closed:
            return
        try:
            if data is not None:
                if self._data_unchanged(data):
                    # 数据一致：不重绘界面（不写入），仅清掉首轮加载提示
                    if not self._rendered_once:
                        self.lbl_status.config(text="")
                    self._rendered_once = True
                else:
                    self.render(data)
                    # 首轮渲染成功后清掉「正在加载数据...」提示，不显示失败信息
                    if not self._rendered_once:
                        self.lbl_status.config(text="")
                    self._rendered_once = True
            else:
                # 整轮取数失败：保持静默，状态栏不显示失败提示，等下一轮自动重试
                pass
        except Exception as e:
            self.lbl_status.config(text=f"渲染失败：{e}")
        finally:
            self.ctrl.finished()
