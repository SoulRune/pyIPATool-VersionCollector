"""Profile switcher for the top bar: one profile = one saved Apple sign-in
(~/.ipatool/collector/profiles/<name>). Selecting a profile makes it the one
the collector signs in with and collects through."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, List

import collector_core as core
import gui_dialogs as messagebox
from gui_prompts import ask


class ProfileBar(ttk.Frame):
    def __init__(self, parent, root, on_select: Callable[[str], None]) -> None:
        super().__init__(parent)
        self.root = root
        self.on_select = on_select
        self._labels: Dict[str, str] = {}  # shown label -> profile name
        ttk.Label(self, text="Профиль:").pack(side="left")
        self.choice = tk.StringVar()
        self.box = ttk.Combobox(self, textvariable=self.choice, state="readonly", width=34)
        self.box.pack(side="left", padx=(4, 4))
        self.box.bind("<<ComboboxSelected>>", lambda _e: self._selected())
        self.new_button = ttk.Button(self, text="+", style="Icon.TButton", width=2, command=self.new_profile)
        self.new_button.pack(side="left")
        self.delete_button = ttk.Button(self, text="Удалить", command=self.delete_profile)
        self.delete_button.pack(side="left", padx=(4, 0))
        self.current = ""

    def refresh(self, current: str) -> None:
        """Fill the list (with each profile's Apple ID) and select ``current``."""
        names: List[str] = core.list_profiles()
        current = core.clean_profile_name(current) or "default"
        if current not in names:
            names.append(current)
        self._labels = {}
        for name in sorted(names):
            email = core.profile_email(name)
            self._labels[f"{name} ({email})" if email else f"{name} (вход не выполнен)"] = name
        self.box.configure(values=list(self._labels))
        self.current = current
        for label, name in self._labels.items():
            if name == current:
                self.choice.set(label)

    def set_enabled(self, enabled: bool) -> None:
        self.box.configure(state="readonly" if enabled else "disabled")
        for button in (self.new_button, self.delete_button):
            button.configure(state="normal" if enabled else "disabled")

    def _selected(self) -> None:
        name = self._labels.get(self.choice.get(), "")
        if name and name != self.current:
            self.current = name
            self.on_select(name)

    def new_profile(self) -> None:
        raw = ask(self.root, "Новый профиль", "Имя профиля (латиница, цифры, - _ .):", "",
                  hint="Свой вход Apple на каждый профиль. Войти можно кнопкой \"Войти\" после выбора.")
        name = core.clean_profile_name(raw or "")
        if not name:
            return
        self.refresh(name)
        self.current = name
        self.on_select(name)

    def delete_profile(self) -> None:
        name = self.current
        if not name:
            return
        if not messagebox.askyesno("Удалить профиль",
                                   f"Удалить профиль \"{name}\": сохранённый вход, cookies Apple и идентификатор "
                                   "устройства? Каталог не затрагивается.", parent=self.root):
            return
        core.delete_profile(name)
        remaining = core.list_profiles()
        nxt = remaining[0] if remaining else "default"
        self.refresh(nxt)
        self.current = nxt
        self.on_select(nxt)
