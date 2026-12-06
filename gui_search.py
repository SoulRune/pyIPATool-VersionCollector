"""Search tab - the same search as the web UI (AppStoreService.search):
your account's App Store region by default, or another region; platform
filter; through the configured proxy."""
from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import Callable, List

import collector_core as core
from gui_bridge import UiBridge, run_in_thread
from gui_sort import TreeSorter
from gui_theme import fg

PLATFORMS = (("", "iPhone + iPad"), ("iphone", "Только iPhone"), ("ipad", "Только iPad"),
             ("appletv", "Apple TV"), ("visionos", "Apple Vision Pro"), ("watch", "С приложением для Watch"))
MY_REGION = "Мой аккаунт"


def apply_proxy(settings: core.Settings) -> None:
    """Same proxy set-up as Collector.setup()."""
    if settings.proxy:
        from ipatool_api.services import netconfig

        netconfig.configure(netconfig.build_proxy_url(
            settings.proxy, settings.proxy_type, settings.proxy_user or None, netconfig.resolve_password(None)))


def regions() -> List[str]:
    try:
        from ipatool_api.services.constants import STORE_FRONTS

        return [MY_REGION] + sorted(STORE_FRONTS)
    except ImportError:  # project folder not chosen yet
        return [MY_REGION, "US", "RU", "GB", "DE", "JP", "CN"]


def search(settings: core.Settings, term: str, limit: int, platform: str, country: str):
    """(results, account_email) - results are ipatool_api App objects."""
    core.import_project(settings.project)
    apply_proxy(settings)
    from ipatool_api.services.models import Account

    session = core.Session(settings.profile, settings.email, core.Prompts())
    account = session.signed_in()
    if account is None:  # search itself needs no sign-in, only a region
        account = Account(email="", password_token="", directory_services_id="", name="", store_front="")
        country = country or "US"
    output = session.service.search(account, term, limit, platform=platform, country=country)
    return output.results, account.email


class SearchTab(ttk.Frame):
    COLUMNS = (("name", "Название", 280), ("id", "App id", 105), ("bundle", "Bundle id", 230),
               ("version", "Версия", 80), ("price", "Цена", 95))

    def __init__(self, parent, bridge: UiBridge, get_settings: Callable[[], core.Settings],
                 on_add: Callable[[str, str], None], on_versions: Callable[[str], None]) -> None:
        super().__init__(parent, padding=10)
        self.bridge = bridge
        self.get_settings = get_settings
        self.on_add = on_add
        self.on_versions = on_versions
        self.country_used = ""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        form = ttk.Frame(self)
        form.grid(row=0, column=0, columnspan=2, sticky="ew")
        form.columnconfigure(0, weight=1)
        self.term = tk.StringVar()
        entry = ttk.Entry(form, textvariable=self.term)
        entry.grid(row=0, column=0, sticky="ew")
        entry.bind("<Return>", lambda _e: self.run())
        ttk.Label(form, text="Лимит").grid(row=0, column=1, padx=(8, 2))
        self.limit = tk.StringVar(value="10")
        ttk.Spinbox(form, from_=1, to=50, textvariable=self.limit, width=4).grid(row=0, column=2)
        ttk.Label(form, text="Платформа").grid(row=0, column=3, padx=(8, 2))
        self.platform = tk.StringVar(value=PLATFORMS[0][1])
        ttk.Combobox(form, textvariable=self.platform, values=[p[1] for p in PLATFORMS], state="readonly",
                     width=22).grid(row=0, column=4)
        ttk.Label(form, text="Регион").grid(row=0, column=5, padx=(8, 2))
        self.region = tk.StringVar(value=MY_REGION)
        self.region_box = ttk.Combobox(form, textvariable=self.region, values=regions(), state="readonly", width=12)
        self.region_box.grid(row=0, column=6)
        self.search_button = ttk.Button(form, text="Искать", command=self.run)
        self.search_button.grid(row=0, column=7, padx=(8, 0))
        ttk.Label(form, text="Поиск по названию, как в веб-интерфейсе. Двойной щелчок показывает версии.",
                  foreground=fg("#666")).grid(row=1, column=0, columnspan=8, sticky="w", pady=(2, 0))

        self.tree = ttk.Treeview(self, columns=[c[0] for c in self.COLUMNS], show="headings", selectmode="extended")
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w", stretch=key == "name")
        self.tree.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns", pady=(8, 0))
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<Double-1>", lambda _e: self.show_versions())
        self.sorter = TreeSorter(self.tree, decimal=("price",))  # heading click: ▲ / ▼ / Apple's relevance order

        actions = ttk.Frame(self)
        actions.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(actions, text="Добавить в список", command=self.add_selected).pack(side="left")
        ttk.Button(actions, text="Показать версии", command=self.show_versions).pack(side="left", padx=6)
        ttk.Button(actions, text="Копировать id", command=self.copy_ids).pack(side="left")
        ttk.Button(actions, text="Открыть в App Store", command=self.open_store).pack(side="left", padx=6)
        self.status = ttk.Label(actions, text="", foreground=fg("#555"))
        self.status.pack(side="right")

    def set_term(self, term: str) -> None:
        self.term.set(term)

    def refresh_regions(self) -> None:
        self.region_box.configure(values=regions())

    def run(self) -> None:
        term = self.term.get().strip()
        settings = self.get_settings()
        if not term or settings is None:
            return
        try:
            limit = max(1, min(int(self.limit.get()), 50))
        except ValueError:
            limit = 10
        platform = next((key for key, title in PLATFORMS if title == self.platform.get()), "")
        country = "" if self.region.get() == MY_REGION else self.region.get()
        self.status.configure(text="Поиск...")
        self.search_button.configure(state="disabled")
        self.tree.delete(*self.tree.get_children())

        def work() -> None:
            try:
                results, email = search(settings, term, limit, platform, country)
                self.bridge.post(self.show, results, email, country, None)
            except Exception as exc:  # noqa: BLE001
                self.bridge.post(self.show, [], "", country, exc)

        run_in_thread(work, "search")

    def show(self, results, email: str, country: str, error) -> None:
        self.search_button.configure(state="normal")
        if error is not None:
            self.status.configure(text=f"Ошибка: {error}")
            return
        self.country_used = country.lower()
        for app in results:
            price = f"{app.price:g}" if app.price else "бесплатно"
            values = (app.name, app.id, app.bundle_id, app.version, price)
            if not self.tree.exists(str(app.id)):
                self.tree.insert("", "end", iid=str(app.id), values=values)
        where = country or ("регион аккаунта" if email else "US, вход не выполнен")
        self.status.configure(text=f"Найдено: {len(results)} ({where})")

    def _selected(self) -> List[str]:
        chosen = list(self.tree.selection())
        if not chosen and self.tree.focus():
            chosen = [self.tree.focus()]
        if not chosen:
            self.status.configure(text="Выберите строку в таблице")
        return chosen

    def add_selected(self) -> None:
        chosen = self._selected()
        for app_id in chosen:
            self.on_add(app_id, str(self.tree.set(app_id, "name")))
        if chosen:
            self.status.configure(text=f"Добавлено в список: {len(chosen)}")

    def show_versions(self) -> None:
        chosen = self._selected()
        if chosen:
            self.on_versions(chosen[0])

    def copy_ids(self) -> None:
        chosen = self._selected()
        if chosen:
            self.clipboard_clear()
            self.clipboard_append("\n".join(chosen))
            self.status.configure(text=f"Скопировано: {', '.join(chosen)}")

    def open_store(self) -> None:
        for app_id in self._selected()[:3]:
            region = f"{self.country_used}/" if self.country_used else ""
            webbrowser.open(f"https://apps.apple.com/{region}app/id{app_id}")
