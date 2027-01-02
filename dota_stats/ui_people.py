"""App Mixin：成员身份、导入窗口与三人加点窗口。"""

from . import identity
from .windows import ImportWindow, PropertyWindow, TaskWindow


class UIPeopleMixin:

    # ---------- 身份名称 / 取数器 ----------
    def _person_name(self, uid):
        for p in self.identities:
            if p["uid"] == str(uid):
                return p["name"]
        return str(uid)

    def _person_uid(self, name):
        for p in self.identities:
            if p["name"] == name:
                return p["uid"]
        return None

    def _rebuild_fetchers(self):
        """自己沿用 app.fetcher（保留测试 patch），伙伴各自派生独立取数器。"""
        self.fetchers = {self.uid: self.fetcher}
        for p in self.identities:
            if p["is_self"]:
                continue
            self.fetchers[p["uid"]] = self.fetcher.for_identity(p)

    # ---------- 导入伙伴的 config.json + matches.db ----------
    def _show_import_window(self, name):
        if self._closed:
            return
        win = self._import_windows.get(name)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    return
            except Exception:
                pass
        self._import_windows[name] = ImportWindow(self.root, self, name)

    def import_person(self, name, config_file, db_file):
        """确认导入：两份文件都必须选，合并历史后重建身份/取数器并刷新界面。"""
        if not config_file or not db_file:
            return False, "需要先导入 config.json 和 matches.db 两份文件"
        try:
            people, msg = identity.import_person(
                self.identities, self.APP_DIR, self.db_path,
                self.tz_offset, self.day_start_hour, name, config_file, db_file,
            )
        except Exception as e:
            return False, f"导入失败：{e}"
        old_self = self.self_name
        self.identities = people
        self.self_name = next((p["name"] for p in people if p["is_self"]), "自己")
        if old_self != self.self_name:
            for key, who in list(self.who_selected.items()):
                if who == old_self:
                    self.who_selected[key] = self.self_name
        self._rebuild_fetchers()
        self._update_who_options()
        self._build_overview_rows()
        self._refresh_from_db(force=True)
        self._load_from_db()
        self._begin_fetch(manual=True)
        return True, msg

    # ---------- 三人最新加点 ----------
    def _show_property_window(self):
        if self._closed:
            return
        if self._property_window is not None:
            try:
                if self._property_window.winfo_exists():
                    self._property_window.lift()
                    self._property_window._reload()
                    return
            except Exception:
                pass
        self._property_window = PropertyWindow(self.root, self)

    # ---------- 每日任务窗口（今日 1/2/3 星任务 + 任务日历） ----------
    def _show_task_window(self, uid):
        if getattr(self, "_closed", False):
            return
        uid = str(uid)
        win = getattr(self, "_task_window", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    if str(getattr(win, "uid", "")) == uid:
                        win.lift()
                        win.focus_set()
                        return
                    win.destroy()
            except Exception:
                pass
        self._task_window = TaskWindow(self.root, self, uid)
