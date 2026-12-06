#!/usr/bin/env python3
"""Version collector window (Tkinter): ``python collector_gui.py``.

Same work as collect_versions.py; the logic is in collector_core.py.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import ttk
except ImportError:  # Python built/installed without Tcl/Tk
    sys.exit(
        "Окно сборщика не может открыться: в этом Python нет модуля tkinter.\n"
        f"Python: {sys.executable}\n"
        "Windows (python.org): Параметры -> Приложения -> Python -> Изменить -> Modify -> "
        "галочка 'tcl/tk and IDLE'. Embeddable-архив Python tkinter не содержит - нужен обычный установщик.\n"
        "Linux: пакет python3-tk. Если запуск из venv - пересоздайте его после исправления.\n"
        "Консольный сборщик работает и без tkinter: python collect_versions.py --help"
    )

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collector_core as core  # noqa: E402
from gui_apps import AppsTab  # noqa: E402
from gui_bridge import UiBridge, run_in_thread  # noqa: E402
import gui_clipboard  # noqa: E402
import gui_dialogs as messagebox  # noqa: E402 - themed (gui_dialogs.py)
import gui_theme  # noqa: E402
import gui_vault  # noqa: E402
from gui_log import LogView  # noqa: E402
from gui_profiles import ProfileBar  # noqa: E402
from gui_prompts import GuiPrompts  # noqa: E402
from gui_scroll import ScrollFrame  # noqa: E402
from gui_search import SearchTab  # noqa: E402
from gui_settings import SettingsTab  # noqa: E402
from gui_versions import VersionsTab  # noqa: E402
from gui_theme import fg  # noqa: E402

EXIT_TEXT = {
    core.EXIT_OK: "Готово",
    core.EXIT_CONFIG: "Ошибка настроек",
    core.EXIT_NO_SUBSCRIPTION: "Нет активной подписки Apple Arcade на аккаунте",
    core.EXIT_AUTH: "Ошибка входа",
    core.EXIT_PARTIAL: "Завершено частично (см. журнал)",
}


class LogHandler(logging.Handler):
    """Sends log lines to the journal widget (from any thread)."""

    def __init__(self, bridge: UiBridge, widget: LogView) -> None:
        super().__init__()
        self.bridge = bridge
        self.widget = widget
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record) + "\n"
        except Exception:  # noqa: BLE001
            return
        tag = "error" if record.levelno >= logging.ERROR else "warn" if record.levelno >= logging.WARNING else ""
        if not tag and record.name.startswith("ipatool_api"):
            tag = "detail"  # the server code's own lines (ent/download, catalog API, ...) - dimmed
        try:
            self.bridge.post(self.widget.append, line, tag)
        except tk.TclError:  # the window is gone: logging must never break the caller
            pass


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        gui_clipboard.install(root)  # Ctrl+C/V/X/A in any layout + right-click menus, everywhere
        self.bridge = UiBridge(root)
        self.settings = core.load_settings()
        self.collector = None
        self._collecting = False
        root.title("pyIPATool - Version Collector")
        root.geometry("980x700")
        root.minsize(760, 480)
        gui_theme.apply(root, self.settings.theme)  # before the first dialog (master password)
        # The token store is in the project's code; import_project also finds
        # the project without a saved folder (PYIPATOOL_DIR or next to the collector).
        try:
            core.import_project(self.settings.project)
            self.project_found = True
        except core.SignInError:
            self.project_found = False
        # Master password: before anything reads the stored sign-ins / token.
        self.cancelled = False
        if self.project_found:
            root.withdraw()
            if not gui_vault.at_start(root):
                self.cancelled = True
                root.destroy()
                return
            root.deiconify()

        bar = ttk.Frame(root, padding=(10, 8))
        bar.pack(fill="x")
        self.buttons = {}
        for key, text, command in (("signin", "Войти", self.sign_in), ("signout", "Выйти", self.sign_out),
                                   ("run_sel", "Собрать выбранные", lambda: self.start(True)),
                                   ("run_all", "Собрать все", lambda: self.start(False))):
            self.buttons[key] = ttk.Button(bar, text=text, command=command)
            self.buttons[key].pack(side="left", padx=(0, 6))
        self.stop_button = ttk.Button(bar, text="Стоп", command=self.stop, state="disabled")
        self.stop_button.pack(side="left")
        self.account_label = ttk.Label(bar, text="Аккаунт: не проверен", foreground=fg("#555"))
        self.account_label.pack(side="right")
        # Several Apple IDs: one profile each (gui_profiles.py).
        profile_row = ttk.Frame(root, padding=(10, 0, 10, 6))
        profile_row.pack(fill="x")
        self.profile_bar = ProfileBar(profile_row, root, self.select_profile)
        self.profile_bar.pack(side="left")

        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=10)
        self.search_tab = SearchTab(self.tabs, self.bridge, self.settings_for_search, self.add_app, self.view_app)
        self.apps_tab = AppsTab(self.tabs, self.bridge, self.settings.apps, self.search_by_name, self.view_app,
                                self.counts_reader, self.apps_changed, self.settings.app_profiles,
                                lambda: self.settings_tab.vars["profile"][0].get().strip(),
                                auto_counts=False)
        self._upload_job = None
        self.versions_tab = VersionsTab(self.tabs, self.load_versions, self.collect_one)
        # Scrolls when the window is too small for all the settings.
        self.settings_scroll = ScrollFrame(self.tabs)
        self.settings_tab = SettingsTab(self.settings_scroll.body, self.settings, self.set_theme)
        self.settings_tab.pack(fill="both", expand=True)
        # What the token store holds now: (remember, token).
        self._saved_token_state = (bool(self.settings_tab.remember_token.get()),
                                   self.settings_tab.token.get().strip())
        self.log_frame = log_frame = LogView(self.tabs)  # copy / save / clear: gui_log.py
        self.log = log_frame.text
        for frame, title in ((self.search_tab, "Поиск"), (self.apps_tab, "Приложения"), (self.versions_tab, "Версии"),
                             (self.settings_scroll, "Настройки"), (log_frame, "Журнал")):
            self.tabs.add(frame, text=title)

        status = ttk.Frame(root, padding=(10, 6))
        status.pack(fill="x", side="bottom", before=self.tabs)  # always visible
        self.progress = ttk.Progressbar(status, length=220)
        self.progress.pack(side="right")
        self.status = ttk.Label(status, text="")
        self.status.pack(side="left", fill="x", expand=True)

        handler = LogHandler(self.bridge, self.log_frame)
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
        # The server code's INFO lines say which route Apple answered on (ent/download,
        # App Store catalog API, rate limits) - needed to tell why a list was refused.
        logging.getLogger("ipatool_api").setLevel(logging.INFO)
        gui_theme.recolor(root)  # the widgets made above
        root.protocol("WM_DELETE_WINDOW", self.close)
        # The repository's list first (it may replace the local one), then the
        # counts - once, for the list that stays.
        root.after(300, self.sync_apps_from_repo)
        self.profile_bar.refresh(self.settings.profile)
        if self.project_found:
            self.check_account()

    # -- helpers ---------------------------------------------------------------

    def read_form(self):
        """Settings + token from the form (saved to disk), or None on error."""
        try:
            settings = self.settings_tab.read(core.Settings())
        except ValueError:
            messagebox.showerror("Настройки", "Числовые поля заполнены неверно.", parent=self.root)
            return None
        settings.apps = self.apps_tab.apps()
        settings.app_profiles = self.apps_tab.profiles_map()
        try:
            core.import_project(settings.project)
        except core.SignInError:
            self.tabs.select(self.settings_scroll)
            messagebox.showerror("Настройки", "Укажите папку проекта pyIPATool (в ней должна быть папка "
                                 "ipatool_api).", parent=self.root)
            return None
        core.save_settings(settings)
        self.settings = settings
        token = self.settings_tab.token.get().strip()
        remember = bool(self.settings_tab.remember_token.get())
        # Write the token store only when the token or the checkbox actually
        # changed - not on every search / view (that used to wipe it).
        state = (remember, token if remember else "")
        if state != self._saved_token_state:
            try:
                core.save_token(state[1])
                self._saved_token_state = state
            except Exception as exc:  # noqa: BLE001
                logging.warning("token not saved: %s", exc)
        if not token:  # as the console version: the environment variable
            token = os.environ.get("CATALOG_RW_TOKEN", "").strip()
        password = self.settings_tab.proxy_password.get()
        if settings.proxy and settings.proxy_user and password:
            os.environ["IPATOOL_PROXY_PASSWORD"] = password
        return settings, token

    def set_busy(self, busy: bool, text: str = "") -> None:
        for button in self.buttons.values():
            button.configure(state="disabled" if busy else "normal")
        self.profile_bar.set_enabled(not busy)
        self.stop_button.configure(state="normal" if busy and self._collecting else "disabled")
        self.status.configure(text=text)
        if busy:
            self.progress.configure(mode="indeterminate")
            self.progress.start(15)
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)

    def on_progress(self, label: str, done: int, total: int) -> None:
        def update() -> None:
            if total:
                self.progress.stop()
                self.progress.configure(mode="determinate", maximum=total, value=done)
                self.status.configure(text=f"{label}: {done} / {total}")
            else:
                self.status.configure(text=label)
        self.bridge.post(update)

    def select_profile(self, name: str) -> None:
        """Profile chosen in the top bar: its Apple ID goes into the settings
        (one Apple ID field, filled per profile) and its sign-in is checked."""
        self.settings_tab.vars["profile"][0].set(name)
        self.settings_tab.vars["email"][0].set(core.profile_email(name))
        if self.read_form():
            logging.info("profile: %s", name)
            self.check_account()

    def set_theme(self, mode: str) -> None:
        """Тема chosen in Settings: applied now and remembered at once."""
        gui_theme.apply(self.root, mode)
        self.settings.theme = mode
        try:  # only the theme: the rest of the form is saved when used, as before
            saved = core.load_settings()
            saved.theme = mode
            core.save_settings(saved)
        except OSError as exc:
            logging.warning("could not save the theme: %s", exc)

    def show_account(self, account) -> None:
        text = f"Аккаунт: {account.email}" if account else "Аккаунт: вход не выполнен"
        self.account_label.configure(text=text, foreground=fg("#1b5e20" if account else "#555"))

    def prompts(self) -> GuiPrompts:
        return GuiPrompts(self.root, self.bridge, self.settings.email)

    # -- search ----------------------------------------------------------------

    def settings_for_search(self):
        form = self.read_form()
        if form:
            self.search_tab.refresh_regions()
        return form[0] if form else None

    def search_by_name(self, term: str) -> None:
        self.tabs.select(self.search_tab)
        self.search_tab.set_term(term)
        self.search_tab.run()

    def add_app(self, app_id: str, name: str = "") -> None:
        self.apps_tab.add_spec(app_id, name)

    def view_app(self, app_id: str) -> None:
        self.tabs.select(self.versions_tab)
        self.versions_tab.spec.set(app_id)
        self.load_versions(app_id)

    # -- account ---------------------------------------------------------------

    def check_account(self) -> None:
        settings = self.settings
        # Buttons stay off until the check is done, so that "Войти" / "Собрать"
        # can't use the same profile files at the same time.
        self.set_busy(True, "Проверка сессии...")

        def work() -> None:
            try:
                core.import_project(settings.project)
                account = core.Session(settings.profile, settings.email, self.prompts()).signed_in()
            except Exception as exc:  # noqa: BLE001
                logging.warning("session check failed: %s", exc)
                account = None
            self.bridge.post(self.show_account, account)
            self.bridge.post(self.set_busy, False, "")

        run_in_thread(work, "check")

    def sign_in(self) -> None:
        form = self.read_form()
        if not form:
            return
        settings = form[0]
        self.set_busy(True, "Вход...")

        def work() -> None:
            account = None
            try:
                session = core.Session(settings.profile, settings.email, self.prompts())
                account = session.login()
                logging.info("signed in as %s (profile %s)", account.email, settings.profile)
                self.bridge.post(self.settings_tab.vars["email"][0].set, account.email)
                self.bridge.post(self.read_form)
            except Exception as exc:  # noqa: BLE001
                logging.error("%s", exc)
                self.bridge.post(messagebox.showerror, "Вход", str(exc))
            self.bridge.post(self.show_account, account)
            self.bridge.post(self.set_busy, False, "")
            self.bridge.post(self.profile_bar.refresh, settings.profile)

        run_in_thread(work, "sign-in")

    def sign_out(self) -> None:
        form = self.read_form()
        if not form or not messagebox.askyesno("Выход", "Удалить сохранённую сессию этого профиля?",
                                               parent=self.root):
            return
        try:
            core.Session(form[0].profile, form[0].email, self.prompts()).sign_out()
            logging.info("signed out (profile %s)", form[0].profile)
        except Exception as exc:  # noqa: BLE001
            logging.error("sign-out: %s", exc)
        self.show_account(None)
        self.profile_bar.refresh(form[0].profile)

    # -- collecting ------------------------------------------------------------

    def collect_one(self, spec: str) -> None:
        """From the Versions tab: collect just this app (also added to the list)."""
        spec = spec.split("#", 1)[0].strip()
        if spec:
            self.apps_tab.add_spec(spec)
            self.start(False, [spec])

    def start(self, selected_only: bool, apps=None) -> None:
        if apps is None:
            apps = self.apps_tab.selected() if selected_only else self.apps_tab.apps()
        if not apps:
            messagebox.showinfo("Сбор", "Выберите приложения в списке." if selected_only else
                                "Список приложений пуст.", parent=self.root)
            return
        form = self.read_form()
        if not form:
            return
        settings, token = form
        if not settings.dry_run and not token:
            self.tabs.select(self.settings_scroll)
            messagebox.showerror("Сбор", "Нужен GitHub-токен с правом записи, или включите локальное "
                                 "сохранение JSON.", parent=self.root)
            return
        self.collector = None
        self._collecting = True
        self._stop_requested = False
        self.set_busy(True, "Подготовка...")
        self.tabs.select(self.log_frame)

        def started(collector) -> None:  # one per profile (core.run_profiles)
            self.collector = collector
            if self._stop_requested:
                collector.stop()

        def work() -> None:
            code = core.EXIT_CONFIG
            try:
                code = core.run_profiles(settings, token, lambda email: GuiPrompts(self.root, self.bridge, email),
                                         apps, self.on_progress, started,
                                         lambda account: self.bridge.post(self.show_account, account))
            except core.SignInError as exc:
                logging.error("%s", exc)
                code = core.EXIT_AUTH
            except Exception as exc:  # noqa: BLE001
                logging.error("%s", exc)
            self.bridge.post(self.finished, code, apps)

        run_in_thread(work, "collect")

    def stop(self) -> None:
        self._stop_requested = True
        if self.collector:
            self.collector.stop()
            self.status.configure(text="Остановка... (текущая версия будет дописана)")
            self.stop_button.configure(state="disabled")

    def finished(self, code: int, apps) -> None:
        self.apps_tab.refresh_names()  # names learned while collecting
        self.apps_tab.fill_counts()  # and the new ok / lost / unknown counts
        self.collector = None
        self._collecting = False
        self.set_busy(False, EXIT_TEXT.get(code, f"Код {code}"))
        logging.info("== %s", EXIT_TEXT.get(code, code))
        if code == core.EXIT_NO_SUBSCRIPTION:
            messagebox.showwarning("Apple Arcade", EXIT_TEXT[code], parent=self.root)
        shown = self.versions_tab.spec.get().strip()
        if shown:
            self.load_versions(shown)
        elif len(apps) == 1:
            self.versions_tab.spec.set(apps[0])
            self.load_versions(apps[0])

    # -- viewing ---------------------------------------------------------------

    def load_versions(self, spec: str) -> None:
        spec = spec.split("#", 1)[0].strip()
        if not spec:
            return
        form = self.read_form()
        if not form:
            return
        settings, token = form
        self.versions_tab.header.configure(text="Загрузка...")

        def work() -> None:
            try:
                document, source = self._fetch_document(settings, token, spec)
                if document is None:
                    logging.info("versions of %s: not in the catalog yet (looked in: %s)", spec, source)
                else:
                    logging.info("versions of %s: %d from %s", spec, len(document.get("versions") or {}), source)
                self.bridge.post(self.versions_tab.show, document, source)
            except Exception as exc:  # noqa: BLE001
                logging.error("versions of %s: %s", spec, exc)
                self.bridge.post(self.versions_tab.header.configure, {"text": f"Ошибка: {exc}"})

        run_in_thread(work, "view")

    # -- the app list: saved at once; optionally kept in the repository -----------

    def _list_sync_form(self):
        """(settings, token) when the list is kept in the repository, else None.
        Read quietly from the form (no dialogs)."""
        if not getattr(self, "project_found", False):
            return None
        try:
            settings = self.settings_tab.read(core.Settings())
        except ValueError:
            return None
        token = self.settings_tab.token.get().strip() or os.environ.get("CATALOG_RW_TOKEN", "").strip()
        if not (settings.sync_apps and settings.repo and token and settings.apps_path.strip()):
            return None
        return settings, token

    def apps_changed(self) -> None:
        """The Apps tab list changed: saved to settings.json now; sent to the
        repository two seconds after the last change (one commit for a burst)."""
        try:
            core.save_app_list(self.apps_tab.apps(), self.apps_tab.profiles_map())
        except OSError as exc:
            logging.warning("app list not saved: %s", exc)
        if self._upload_job is not None:
            self.root.after_cancel(self._upload_job)
            self._upload_job = None
        if self._list_sync_form() is not None:
            self._upload_job = self.root.after(2000, self.upload_app_list)

    def upload_app_list(self, wait: bool = False) -> None:
        self._upload_job = None
        form = self._list_sync_form()
        if form is None:
            return
        settings, token = form
        apps, names, profiles = self.apps_tab.apps(), dict(self.apps_tab.names), self.apps_tab.profiles_map()

        def work() -> None:
            try:
                core.write_repo_app_list(settings, token, apps, names, profiles)
                logging.info("app list sent to %s:%s (%d)", settings.repo, settings.apps_path, len(apps))
            except Exception as exc:  # noqa: BLE001
                logging.warning("app list not sent to the repository: %s", exc)

        if wait:
            work()
        else:
            run_in_thread(work, "app-list-upload")

    def sync_apps_from_repo(self) -> None:
        """At start: the repository's list replaces the local one (none there
        yet: the local one is sent)."""
        form = self._list_sync_form()
        if form is None:
            self.apps_tab.fill_counts()
            return
        settings, token = form

        def work() -> None:
            try:
                items = core.read_repo_app_list(settings, token)
            except Exception as exc:  # noqa: BLE001
                logging.warning("app list not read from the repository: %s", exc)
                self.bridge.post(self.apps_tab.fill_counts)
                return
            self.bridge.post(self._apps_from_repo, items, settings)

        run_in_thread(work, "app-list-download")

    def _apps_from_repo(self, items, settings) -> None:
        if items is None:
            logging.info("no app list in %s:%s yet - sending this one", settings.repo, settings.apps_path)
            self.upload_app_list()
            self.apps_tab.fill_counts()
            return
        repo_specs = [item[0] for item in items]
        if repo_specs == self.apps_tab.apps():
            # Same apps, same order: names / profiles in place, rows kept.
            if self.apps_tab.update_entries(items):
                core.save_app_list(self.apps_tab.apps(), self.apps_tab.profiles_map())
                logging.info("app profiles taken from %s:%s", settings.repo, settings.apps_path)
            self.apps_tab.fill_counts()
            return
        local = self.apps_tab.apps()
        added = len([s for s in repo_specs if s not in local])
        removed = len([s for s in local if s not in repo_specs])
        self.apps_tab.set_apps(items)  # counts read once, for this list
        core.save_app_list(self.apps_tab.apps(), self.apps_tab.profiles_map())
        logging.info("app list taken from %s:%s (%d: %s)", settings.repo, settings.apps_path, len(items),
                     f"+{added} / -{removed}" if added or removed else "another order")

    def counts_reader(self):
        """For the Apps tab (called on the UI thread): a function that reads
        one app's catalog file - repository or local JSON, as the Versions tab
        - and returns its (ok, lost, unknown) counts, None if there is none."""
        if not getattr(self, "project_found", False):
            return None
        form = self.read_form()
        if not form:
            return None
        settings, token = form

        def read(spec: str):
            try:
                document, _source = self._fetch_document(settings, token, spec)
            except Exception as exc:  # noqa: BLE001
                logging.info("version counts of %s: %s", spec, str(exc)[:160])
                raise
            if document is None:
                return None
            totals = core._status_totals(document)
            return totals["ok"], totals["lost"], totals["unknown"]

        return read

    @staticmethod
    def _fetch_document(settings: core.Settings, token: str, spec: str):
        app_id = spec
        if not spec.isdigit():  # bundle id -> app id
            # The project's lookup: configured proxy, account region (US if signed out).
            from gui_search import apply_proxy
            from ipatool_api.services import constants
            from ipatool_api.services.models import Account

            apply_proxy(settings)
            session = core.Session(settings.profile, settings.email, core.Prompts())
            account = session.signed_in() or Account(
                email="", password_token="", directory_services_id="", name="",
                store_front=constants.STORE_FRONTS["US"])
            app = core.resolve_app(session.service, account, spec)
            if not app.id:
                raise RuntimeError("приложение не найдено в App Store")
            app_id = str(app.id)
        local = (Path(settings.output_dir or ".") / f"{app_id}.json").resolve()
        looked = []  # regions tried, for the "not found" message
        # The repository is read whenever there is one and a token - also
        # with "save JSON locally" on (that only affects writing).
        if settings.repo and token:
            from ipatool_api.services import catalog

            repo = catalog.GitHubCatalog(settings.repo, token, settings.branch, settings.prefix)
            document, _sha = repo.read(int(app_id))
            if document is not None:
                return document, settings.repo
            looked.append(f"{settings.repo}@{repo.branch}: {repo.prefix}/{app_id}.json")
        elif settings.repo:
            looked.append(f"{settings.repo} - не проверен: нет токена")
        if local.exists():
            return json.loads(local.read_text(encoding="utf-8")), str(local)
        looked.append(str(local))
        return None, "; ".join(looked)

    def close(self) -> None:
        if self.collector and not messagebox.askyesno("Выход", "Сбор ещё идёт. Остановить и закрыть?",
                                                      parent=self.root):
            return
        if self.collector:
            self.collector.stop()
        try:
            settings = self.settings_tab.read(core.Settings())
            settings.apps = self.apps_tab.apps()
            settings.app_profiles = self.apps_tab.profiles_map()  # used to be lost here
            core.save_settings(settings)
        except (ValueError, OSError):
            pass
        if self._upload_job is not None:  # a list change not sent yet: send it now
            self.root.after_cancel(self._upload_job)
            self._upload_job = None
            self.upload_app_list(wait=True)
        self.root.destroy()


def main() -> None:
    # The worker sometimes computes for seconds (signature emulator); with the
    # default 5 ms GIL interval the window lags up to ~100 ms per event.
    sys.setswitchinterval(0.001)
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("vista" if sys.platform == "win32" else "clam")
    except tk.TclError:
        pass
    window = MainWindow(root)
    if window.cancelled:  # no master password given
        return
    root.mainloop()


if __name__ == "__main__":
    main()
