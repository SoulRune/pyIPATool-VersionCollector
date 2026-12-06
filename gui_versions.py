"""Versions tab: shows one catalog document (``apps/<appId>.json``) as a table."""
from __future__ import annotations

import csv
import json
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Optional

import gui_dialogs as filedialog
from gui_sort import TreeSorter
from gui_theme import fg

COLUMNS = (
    ("id", "External id", 110), ("version", "Версия", 90), ("storeVersion", "В App Store", 90),
    ("build", "Сборка", 110),
    ("releaseDate", "Дата выхода", 150), ("size", "Размер, МБ", 85), ("minOs", "Мин. ОС", 70),
    ("status", "Статус", 70),
    ("listed", "В списке Apple", 105), ("checkedAt", "Проверено", 150), ("error", "Ответ Apple / ошибка", 480),
)
STATUS_TEXT = {"ok": "ok", "lost": "lost", "unknown": "?"}


def _size(value) -> str:
    try:
        return f"{int(value) / 1048576:.1f}"
    except (TypeError, ValueError):
        return ""


def _min_os(info: dict) -> str:
    """Minimum OS of the version ("15.0"; another OS named: "7.0 watchOS")."""
    version = str(info.get("minimumOs") or "").strip()
    name = str(info.get("minimumOsName") or "").strip()
    if not version:
        return ""
    return version if not name or name == "iOS" else f"{version} {name}"


def _rows(document: dict):
    items = [(vid, info) for vid, info in (document.get("versions") or {}).items() if str(vid).isdigit()]
    for index, (vid, info) in enumerate(sorted(items, key=lambda item: int(item[0]), reverse=True)):
        yield {
            # The App Store's label, recorded while the version was the current one.
            "id": vid, "version": info.get("version") or "", "storeVersion": info.get("storeLabel") or "",
            "build": info.get("build") or "",
            "releaseDate": (info.get("releaseDate") or "").replace("T", " ")[:16],
            "size": _size(info.get("size")), "minOs": _min_os(info),
            "status": info.get("status") or "unknown",
            "listed": "да" if info.get("listedByApple") else "",
            "checkedAt": (info.get("checkedAt") or "").replace("T", " ")[:16],
            "error": info.get("error") or info.get("lastError") or "",
        }


class VersionsTab(ttk.Frame):
    """``on_load(spec)`` is called by the "Показать" button; the main
    window fetches the document and calls ``show``."""

    def __init__(self, parent, on_load, on_collect=None) -> None:
        super().__init__(parent, padding=10)
        self.document: Optional[dict] = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text="Приложение (app id или bundle id):").pack(side="left")
        self.spec = tk.StringVar()
        field = ttk.Entry(top, textvariable=self.spec, width=30)
        field.pack(side="left", padx=6)
        field.bind("<Return>", lambda _e: on_load(self.spec.get().strip()))
        ttk.Button(top, text="Показать", command=lambda: on_load(self.spec.get().strip())).pack(side="left")
        if on_collect is not None:  # this tab only shows the catalog; filling it is "Собрать"
            ttk.Button(top, text="Собрать это приложение",
                       command=lambda: on_collect(self.spec.get().strip())).pack(side="left", padx=(6, 0))
        ttk.Button(top, text="Открыть JSON...", command=self.open_file).pack(side="left", padx=6)
        ttk.Button(top, text="Экспорт CSV...", command=self.export_csv).pack(side="right")

        self.header = ttk.Label(self, text="Выберите приложение", font=("TkDefaultFont", 10, "bold"))
        self.header.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 4))

        self.tree = ttk.Treeview(self, columns=[c[0] for c in COLUMNS], show="headings")
        for key, title, width in COLUMNS:
            self.tree.heading(key, text=title, anchor="w")  # over the values (left-aligned), not centred
            # Fixed widths: wider than the window, the table scrolls sideways
            # (a stretching column would be squeezed to fit and cut off instead).
            self.tree.column(key, width=width, minwidth=40, anchor="w", stretch=False)
        self.sorter = TreeSorter(self.tree, decimal=("size",))  # heading click: ▲ / ▼ / the catalog's order
        self.tree.tag_configure("lost", foreground=fg("#b00020"))
        self.tree.tag_configure("unknown", foreground=fg("#8a6d00"))
        self.tree.grid(row=2, column=0, sticky="nsew")
        yscroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        yscroll.grid(row=2, column=1, sticky="ns")
        xscroll = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        xscroll.grid(row=3, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)

        self.summary = ttk.Label(self, text="", foreground=fg("#555"))
        self.summary.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        # The selected version's full answer from Apple (long ones don't fit the column).
        self.detail = ttk.Label(self, text="", foreground=fg("#555"), justify="left")
        self.detail.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        self.bind("<Configure>", lambda e: self.detail.configure(wraplength=max(200, e.width - 30)))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())

    def _show_detail(self) -> None:
        selected = self.tree.selection()
        text = ""
        if selected:
            error = self.tree.set(selected[0], "error")
            if error:
                text = f"{self.tree.set(selected[0], 'id')}: {error}"
        self.detail.configure(text=text)

    def show(self, document: Optional[dict], source: str = "") -> None:
        self.document = document
        self.detail.configure(text="")
        self.tree.delete(*self.tree.get_children())
        if not document:
            self.header.configure(text="Этого приложения пока нет в каталоге. Нажмите \"Собрать это приложение\"")
            # ``source`` here lists the places that were checked.
            self.summary.configure(text=f"Искал: {source}" if source else "")
            return
        title = document.get("name") or f"App {document.get('appId')}"
        extra = [str(document.get("appId") or ""), document.get("bundleId") or ""]
        if document.get("arcade"):
            extra.append("Apple Arcade")
        self.header.configure(text=f"{title}  ({', '.join(e for e in extra if e)})")
        counts = {"ok": 0, "lost": 0, "unknown": 0}
        for row in _rows(document):
            counts[row["status"]] = counts.get(row["status"], 0) + 1
            values = [row[c[0]] if c[0] != "status" else STATUS_TEXT.get(row["status"], row["status"])
                      for c in COLUMNS]
            self.tree.insert("", "end", values=values, tags=(row["status"],))
        latest = document.get("latestExternalVersionId") or "-"
        updated = (document.get("updatedAt") or "-").replace("T", " ").rstrip("Z")
        self.summary.configure(text=(
            f"Всего: {sum(counts.values())}   ok: {counts['ok']}   lost: {counts['lost']}   "
            f"не проверено: {counts['unknown']}   последняя: {latest}   обновлено: {updated}"
            + (f"   источник: {source}" if source else "")))

    def open_file(self) -> None:
        path = filedialog.askopenfilename(parent=self, filetypes=[("JSON", "*.json"), ("Все", "*.*")])
        if path:
            self.show(json.loads(Path(path).read_text(encoding="utf-8")), Path(path).name)

    def export_csv(self) -> None:
        if not self.document:
            return
        name = f"{self.document.get('appId', 'versions')}.csv"
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", initialfile=name,
                                            filetypes=[("CSV", "*.csv")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=[c[0] for c in COLUMNS])
            writer.writerow({c[0]: c[1] for c in COLUMNS})
            writer.writerows(_rows(self.document))
