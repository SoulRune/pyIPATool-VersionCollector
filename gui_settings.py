"""Settings tab: every field of ``collector_core.Settings`` plus the tokens."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import collector_core as core
import gui_dialogs as filedialog
from gui_secret import SecretEntry
from gui_vault import VaultSection, guard_reveal

# (key, label, kind) - kind: text, int, float, bool, dir, choice:<a|b|c>
FIELDS = [
    ("theme", "Тема оформления", "choice:системная|светлая|тёмная"),
    ("project", "Папка pyIPATool", "dir"),
    ("repo", "Репозиторий каталога (owner/name)", "text"),
    ("branch", "Ветка", "text"),
    ("prefix", "Папка в репозитории", "text"),
    ("profile", "Профиль (одна сессия на аккаунт)", "text"),
    ("email", "Apple ID", "text"),
    ("proxy", "Прокси (host:port или URL)", "text"),
    ("proxy_type", "Тип прокси", "choice:http|https|socks5"),
    ("proxy_user", "Пользователь прокси", "text"),
    ("delay", "Пауза после ошибок Apple, с", "float"),
    ("probes", "Arcade: сколько старых версий пробовать", "int"),
    ("max_versions", "Не больше N версий за запуск (0 = все)", "int"),
    ("refresh", "Перепроверять версии со статусом ok", "bool"),
    ("recheck", "Перепроверять все версии со статусом lost", "bool"),
    ("recheck_after_days", "Перепроверять lost старше N дней (0 = никогда)", "int"),
    ("backfill_per_run", "Дозаполнять записи старого сборщика: версий за запуск (0 = нет)", "int"),
    ("include_community", "Проверять id из общих каталогов", "bool"),
    ("get_license", "Нет лицензии на Apple ID: получать игру", "choice:спрашивать|всегда|никогда"),
    ("dry_run", "Не писать в репозиторий, сохранять JSON локально", "bool"),
    ("output_dir", "Папка для локальных JSON", "dir"),
    ("sync_apps", "Хранить список приложений и в репозитории", "bool"),
    ("apps_path", "Файл списка в репозитории", "text"),
]


class SettingsTab(ttk.Frame):
    def __init__(self, parent, settings: core.Settings, on_theme=None) -> None:
        super().__init__(parent, padding=10)
        self.vars = {}
        self.columnconfigure(1, weight=1)
        row = 0
        for key, label, kind in FIELDS:
            value = getattr(settings, key)
            if kind == "bool":
                var = tk.BooleanVar(value=bool(value))
                ttk.Checkbutton(self, text=label, variable=var).grid(row=row, column=1, sticky="w", pady=1)
            else:
                var = tk.StringVar(value="" if value is None else str(value))
                ttk.Label(self, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)
                if kind.startswith("choice:"):
                    widget = ttk.Combobox(self, textvariable=var, values=kind[7:].split("|"), state="readonly")
                else:
                    widget = ttk.Entry(self, textvariable=var)
                widget.grid(row=row, column=1, sticky="ew", pady=2)
                if kind == "dir":
                    ttk.Button(self, text="...", style="Icon.TButton", width=2, command=lambda v=var: self._pick_dir(v)).grid(
                        row=row, column=2, padx=(4, 0))
            self.vars[key] = (var, kind)
            row += 1
        if on_theme is not None:  # applied at once, no restart
            theme = self.vars["theme"][0]
            theme.trace_add("write", lambda *_a: on_theme(theme.get()))

        ttk.Separator(self).grid(row=row, column=0, columnspan=3, sticky="ew", pady=8)
        row += 1
        # load_token() returns "" when nothing is saved or the project
        # isn't found, so it is safe to call without a saved folder.
        self.token = tk.StringVar(value=core.load_token())
        self.proxy_password = tk.StringVar()
        for label, var, guard in (
                ("GitHub-токен (запись)", self.token, lambda: guard_reveal(self.winfo_toplevel())),
                ("Пароль прокси", self.proxy_password, None)):
            ttk.Label(self, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)
            SecretEntry(self, var, reveal_guard=guard).grid(row=row, column=1, sticky="ew", pady=2)
            row += 1
        self.remember_token = tk.BooleanVar(value=bool(self.token.get()))
        ttk.Checkbutton(self, text="Запомнить токен (в защищённом хранилище)",
                        variable=self.remember_token).grid(row=row, column=1, sticky="w")
        row += 1
        # Master password (encryption of everything stored in ~/.ipatool).
        self.vault_section = VaultSection(self)
        self.vault_section.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(12, 0))

    def _pick_dir(self, var: tk.StringVar) -> None:
        path = filedialog.askdirectory(initialdir=var.get() or None, parent=self)
        if path:
            var.set(path)

    def read(self, settings: core.Settings) -> core.Settings:
        """Copy the form into ``settings``; raises ValueError on a bad number."""
        for key, (var, kind) in self.vars.items():
            raw = var.get()
            if kind == "int":
                value = int(raw or 0)
            elif kind == "float":
                value = float((raw or "0").replace(",", "."))
            elif kind == "bool":
                value = bool(raw)
            else:
                value = raw.strip()
            setattr(settings, key, value)
        return settings
