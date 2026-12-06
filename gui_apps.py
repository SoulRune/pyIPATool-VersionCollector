"""Apps tab: apps to collect with their names (cached in app_names.json), the
profile (Apple ID) each one is collected with, and the catalog's ok / lost /
unknown counts."""
from __future__ import annotations

import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk
from tkinter import font as tkfont
from typing import Callable, Dict, List, Optional, Tuple

import collector_core as core
import gui_dialogs as filedialog
import gui_dialogs as messagebox
from gui_bridge import UiBridge, run_in_thread
from gui_sort import TreeSorter
from gui_theme import fg

PENDING = "..."
NOT_FOUND = "(не найдено)"
NOT_IN_CATALOG = "-"
CURRENT_PROFILE = "(текущий)"
OTHER_COMPUTER = "(не на этом ПК)"  # an account from the repository's list that no profile here has


def profile_text(profile: str) -> str:
    if not profile:
        return CURRENT_PROFILE
    return OTHER_COMPUTER if profile.startswith(core.UNKNOWN_PROFILE) else profile
COUNT_COLUMNS = (("ok", "Собрано"), ("lost", "Потеряно"), ("unknown", "Неизвестно"))
# spec -> (ok, lost, unknown), or None when the catalog has no file for it.
CountsReader = Callable[[str], Optional[Tuple[int, int, int]]]


class AppsTab(ttk.Frame):
    def __init__(self, parent, bridge: UiBridge, apps: List[str], on_search: Callable[[str], None],
                 on_view: Optional[Callable[[str], None]] = None,
                 counts_reader: Optional[Callable[[], Optional[CountsReader]]] = None,
                 on_change: Optional[Callable[[], None]] = None,
                 profiles: Optional[Dict[str, str]] = None,
                 current_profile: Optional[Callable[[], str]] = None, auto_counts: bool = True) -> None:
        super().__init__(parent, padding=10)
        self.bridge = bridge
        self.on_search = on_search
        self.on_view = on_view
        self.counts_reader = counts_reader  # called on the UI thread, returns a reader for the worker
        self.on_change = on_change or (lambda: None)  # the list changed: saved right away
        self._counting = False
        self._generation = 0  # bumped when the rows are rebuilt: older count results are dropped
        self.names: Dict[str, str] = core.load_app_names()
        self._looking_up = False
        self._missed: set = set()  # looked up this session, Apple had no name
        # spec -> profile that collects it ("" = the profile chosen at the top).
        self.profiles: Dict[str, str] = dict(profiles or {})
        self.current_profile = current_profile or (lambda: "")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        top.columnconfigure(0, weight=1)
        self.entry = tk.StringVar()
        field = ttk.Entry(top, textvariable=self.entry)
        field.grid(row=0, column=0, sticky="ew")
        field.bind("<Return>", lambda _e: self.add())
        ttk.Button(top, text="Добавить", command=self.add).grid(row=0, column=1, padx=(6, 0))
        ttk.Button(top, text="Найти по названию", command=self.search).grid(row=0, column=2, padx=(6, 0))
        ttk.Label(top, text="App id (цифры), bundle id или название для поиска",
                  foreground=fg("#666")).grid(row=1, column=0, sticky="w")
        # Search within the list: id, bundle id, name or profile; rows that
        # don't match are only hidden (still saved and collected by "Собрать все").
        find = ttk.Frame(top)
        find.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        find.columnconfigure(1, weight=1)
        ttk.Label(find, text="Найти в списке:").grid(row=0, column=0, padx=(0, 6))
        self.filter_text = tk.StringVar()
        ttk.Entry(find, textvariable=self.filter_text).grid(row=0, column=1, sticky="ew")
        ttk.Button(find, text="Сбросить", command=lambda: self.filter_text.set("")).grid(row=0, column=2, padx=(6, 0))
        self.found_label = ttk.Label(find, text="", foreground=fg("#666"))
        self.found_label.grid(row=0, column=3, padx=(6, 0))
        self.filter_text.trace_add("write", lambda *_a: self.apply_filter())

        columns = ("spec", "name", "profile") + tuple(key for key, _ in COUNT_COLUMNS)
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="extended")
        self.tree.heading("spec", text="App id / bundle id")
        self.tree.heading("name", text="Название")
        self.tree.column("spec", width=190, anchor="w", stretch=False)
        self.tree.column("name", width=300, anchor="w", stretch=True)
        self.tree.heading("profile", text="Профиль")
        self.tree.column("profile", width=110, anchor="w", stretch=False)
        try:  # wide enough for the heading in whatever font the system uses
            heading_font = tkfont.nametofont("TkHeadingFont")
        except tk.TclError:
            heading_font = None
        for key, title in COUNT_COLUMNS:
            self.tree.heading(key, text=title)
            width = heading_font.measure(title) + 24 if heading_font else 100
            self.tree.column(key, width=max(80, width), minwidth=60, anchor="center", stretch=False)
        self.tree.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=1, column=1, sticky="ns", pady=(8, 0))
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<Delete>", lambda _e: self.remove())
        # Heading click sorts the view (▲ / ▼ / your order); the list itself -
        # what is saved and collected - keeps your order, changed with Вверх / Вниз.
        self.sorter = TreeSorter(self.tree)
        self.tree.bind("<Control-Up>", lambda _e: (self.move(-1), "break")[1])
        self.tree.bind("<Control-Down>", lambda _e: (self.move(1), "break")[1])
        self.tree.bind("<Double-1>", lambda _e: self.view())

        side = ttk.Frame(self)
        side.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        # Words, not ▲ / ▼: those depend on the font (Ctrl+Up / Ctrl+Down do the same).
        ttk.Button(side, text="Вверх", command=lambda: self.move(-1)).pack(side="left")
        ttk.Button(side, text="Вниз", command=lambda: self.move(1)).pack(side="left", padx=(2, 8))
        ttk.Button(side, text="Удалить", command=self.remove).pack(side="left")
        ttk.Button(side, text="Из файла...", command=self.load_file).pack(side="left", padx=6)
        ttk.Button(side, text="Очистить", command=self.clear).pack(side="left")
        if on_view is not None:
            ttk.Button(side, text="Показать версии", command=self.view).pack(side="left", padx=6)
        ttk.Button(side, text="App Store", command=self.open_store).pack(side="left")
        ttk.Button(side, text="Текущему профилю", command=self.assign_profile).pack(side="left", padx=6)
        ttk.Button(side, text="Обновить", command=self.refresh_all).pack(side="right")
        for spec in apps:
            self._insert(spec)
        self.tree.bind("<Escape>", lambda _e: self.filter_text.set(""))
        self.fill_names()
        if auto_counts:  # otherwise the window asks once the repository's list is in (no double pass)
            self.after(300, self.fill_counts)

    # -- list ------------------------------------------------------------------

    def _insert(self, spec: str, name: str = "") -> bool:
        spec = spec.strip()
        if not spec or self.tree.exists(spec):
            return False
        self.tree.insert("", "end", iid=spec, values=(spec, name or self.names.get(spec) or PENDING,
                                                      profile_text(self.profiles.get(spec, "")))
                         + ("",) * len(COUNT_COLUMNS))
        return True

    def profiles_map(self) -> Dict[str, str]:
        """spec -> profile for the apps in the list that have one."""
        return {spec: self.profiles[spec] for spec in self.apps() if self.profiles.get(spec)}

    def assign_profile(self) -> None:
        """The selected apps are collected with the profile chosen at the top."""
        chosen = self.selected()
        profile = self.current_profile()
        if not chosen or not profile:
            return
        for spec in chosen:
            self.profiles[spec] = profile
            self.tree.set(spec, "profile", profile)
        self.sorter.refresh()
        self.on_change()

    def open_store(self) -> None:
        """Selected apps (up to 3) in the App Store; a bundle id is looked up first."""
        chosen = self.selected()[:3] or ([self.tree.focus()] if self.tree.focus() else [])

        def work() -> None:
            for spec in chosen:
                url = core.app_store_url(spec)
                if url:
                    self.bridge.post(webbrowser.open, url)
                else:
                    self.bridge.post(messagebox.showinfo, "App Store", f"{spec}: Apple не знает такое приложение.")

        if chosen:
            run_in_thread(work, "app-store")

    def apply_filter(self) -> None:
        words = self.filter_text.get().casefold().split()
        if not words:
            self.sorter.set_filter(None)
            self.found_label.configure(text="")
            return

        def match(spec: str) -> bool:
            text = " ".join(str(self.tree.set(spec, key)) for key in ("spec", "name", "profile")).casefold()
            return all(word in text for word in words)

        self.sorter.set_filter(match)
        self.found_label.configure(text=f"{len(self.sorter.visible())} из {len(self.apps())}")

    def apps(self) -> List[str]:
        """Your order (saved and collected in it), whatever the view is sorted by."""
        return self.sorter.default_order()

    def move(self, delta: int) -> None:
        """Move the selected apps up (-1) or down (1) in your order."""
        chosen = self.selected()
        if chosen:
            before = self.apps()
            self.sorter.move(chosen, delta)
            if self.apps() != before:
                self.on_change()

    def selected(self) -> List[str]:
        """Selected rows that are shown (not hidden by the search)."""
        shown = set(self.sorter.visible())
        return [spec for spec in self.tree.selection() if spec in shown]

    def add_spec(self, spec: str, name: str = "") -> None:
        spec = spec.strip()
        if name:
            self.names[spec] = name
            core.remember_app_names({spec: name})
        if spec and not self.tree.exists(spec) and not self.profiles.get(spec) and self.current_profile():
            self.profiles[spec] = self.current_profile()  # added with this profile chosen
        inserted = self._insert(spec, name)
        if inserted and not name:
            self.fill_names()
        if inserted:
            if self.filter_text.get():
                self.filter_text.set("")  # show the new row
            self.fill_counts([spec])
            self.on_change()
        elif name and self.tree.exists(spec):
            self.tree.set(spec, "name", name)

    def add(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        if text.isdigit() or ("." in text and " " not in text):
            self.add_spec(text)
            self.entry.set("")
        else:
            self.search()

    def remove(self) -> None:
        chosen = self.selected()
        if chosen:
            self.tree.delete(*chosen)
            self.on_change()

    def clear(self) -> None:
        if not self.apps() or not messagebox.askyesno(
                "Очистить список", f"Убрать из списка все приложения ({len(self.apps())})? Каталог не затрагивается.",
                parent=self):
            return
        self.tree.delete(*self.apps())
        self.on_change()

    def set_apps(self, items) -> None:
        """Replace the whole list ([(spec, name[, profile])], e.g. from the
        repository); an app without a profile there keeps the local one."""
        self._generation += 1
        self.tree.delete(*self.apps())
        found = {item[0]: item[1] for item in items if item[1]}
        if found:
            self.names.update(found)
            core.remember_app_names(found)
        for item in items:
            if len(item) > 2 and item[2]:
                self.profiles[item[0]] = item[2]
            self._insert(item[0], item[1])
        self.fill_names()
        self.fill_counts()

    def view(self) -> None:
        chosen = self.selected() or ((self.tree.focus(),) if self.tree.focus() else ())
        if chosen and self.on_view is not None:
            self.on_view(chosen[0])

    def load_file(self) -> None:
        path = filedialog.askopenfilename(parent=self, filetypes=[("Текст", "*.txt"), ("Все", "*.*")])
        if not path:
            return
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line and not self.tree.exists(line) and self.current_profile():
                self.profiles.setdefault(line, self.current_profile())
            if line:
                self._insert(line)
        self.fill_names()
        self.fill_counts()
        self.on_change()

    def search(self) -> None:
        term = self.entry.get().strip()
        if term:
            self.on_search(term)

    # -- names -----------------------------------------------------------------

    def fill_names(self, force: bool = False) -> None:
        """Look up names that aren't known yet (all of them with ``force``),
        in the background."""
        if self._looking_up:
            return
        if force:
            self._missed.clear()
        specs = [s for s in self.apps() if force or (not self.names.get(s) and s not in self._missed)]
        for spec in specs:
            self.tree.set(spec, "name", PENDING)
        if not specs:
            return
        self._looking_up = True

        def work() -> None:
            try:
                found = core.lookup_app_names(specs)
            except Exception:  # noqa: BLE001 - names are only a convenience
                found = {}
            self.bridge.post(self._names_found, specs, found)

        run_in_thread(work, "app-names")

    def _names_found(self, specs: List[str], found: Dict[str, str]) -> None:
        self._looking_up = False
        if found:
            self.names.update(found)
            core.remember_app_names(found)
        for spec in specs:
            if not self.names.get(spec):
                self._missed.add(spec)
            if self.tree.exists(spec):
                self.tree.set(spec, "name", self.names.get(spec) or NOT_FOUND)
        self.sorter.refresh()
        # Added while the lookup ran.
        if any(self.tree.set(s, "name") == PENDING for s in self.apps()):
            self.fill_names()

    def refresh_all(self) -> None:
        """The "Обновить" button: names asked again, counts read again."""
        self.fill_names(force=True)
        self.fill_counts()

    # -- version counts (from the catalog) -------------------------------------

    def fill_counts(self, specs: Optional[List[str]] = None) -> None:
        """Read ok / lost / unknown counts from the catalog in the background."""
        if self.counts_reader is None:
            return
        specs = [s for s in (specs or self.apps()) if self.tree.exists(s)]
        if not specs:
            return
        if self._counting:  # one pass at a time; ask again when it ends
            self.after(500, lambda: self.fill_counts(specs))
            return
        reader = self.counts_reader()
        if reader is None:  # settings incomplete (project folder not found...)
            return
        self._counting = True
        generation = self._generation
        for spec in specs:
            for key, _ in COUNT_COLUMNS:
                self.tree.set(spec, key, PENDING)

        def work() -> None:
            for spec in specs:
                try:
                    counts = reader(spec)
                except Exception as exc:  # noqa: BLE001 - shown in the row, the rest go on
                    counts = exc
                self.bridge.post(self._counts_found, spec, counts, generation)
            self.bridge.post(self._counts_done)

        run_in_thread(work, "app-counts")

    def update_entries(self, items) -> bool:
        """Same apps in the same order: take names and profiles from
        [(spec, name[, profile])] in place, without rebuilding the rows."""
        changed = False
        for item in items:
            spec, name = item[0], item[1]
            profile = item[2] if len(item) > 2 else ""
            if name and self.names.get(spec) != name:
                self.names[spec] = name
                core.remember_app_names({spec: name})
                self.tree.set(spec, "name", name)
            if profile and self.profiles.get(spec) != profile:
                self.profiles[spec] = profile
                self.tree.set(spec, "profile", profile_text(profile))
                changed = True
        return changed

    def _counts_found(self, spec: str, counts, generation: int = 0) -> None:
        if generation != self._generation or not self.tree.exists(spec):
            return
        if isinstance(counts, Exception):
            values = ("ошибка", "", "")
        elif counts is None:
            values = (NOT_IN_CATALOG,) * len(COUNT_COLUMNS)
        else:
            values = tuple(str(n) for n in counts)
        for (key, _), value in zip(COUNT_COLUMNS, values):
            self.tree.set(spec, key, value)

    def _counts_done(self) -> None:
        self._counting = False
        self.sorter.refresh()

    def refresh_names(self) -> None:
        """Re-read saved names (e.g. after collecting) and show them."""
        self.names.update(core.load_app_names())
        for spec in self.apps():
            if self.names.get(spec):
                self.tree.set(spec, "name", self.names[spec])
