"""Sign-in questions for the GUI: Apple ID, password, verification code."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Optional

import collector_core as core
from gui_bridge import UiBridge
from gui_place import center
from gui_secret import SecretEntry
from gui_theme import fg


class AskDialog(tk.Toplevel):
    """A small modal window with one text field. ``result`` is None on cancel."""

    def __init__(self, parent, title: str, label: str, initial: str = "", secret: bool = False,
                 hint: str = "") -> None:
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.result: Optional[str] = None

        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=label).pack(anchor="w")
        self.var = tk.StringVar(value=initial)
        if secret:
            entry = SecretEntry(frame, self.var, width=28)  # with a Показать/Скрыть button
        else:
            entry = ttk.Entry(frame, textvariable=self.var, width=36)
        entry.pack(fill="x", pady=(4, 2))
        if hint:
            ttk.Label(frame, text=hint, foreground=fg("#666"), wraplength=300).pack(anchor="w", pady=(2, 0))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Отмена", command=self._cancel).pack(side="right")
        ttk.Button(buttons, text="OK", command=self._ok).pack(side="right", padx=(0, 6))

        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        center(self, parent)  # over the main window, inside the screen
        entry.focus_set()
        entry.icursor("end")
        self.grab_set()

    def _ok(self) -> None:
        self.result = self.var.get()
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


def ask(parent, *args, **kwargs) -> Optional[str]:
    dialog = AskDialog(parent, *args, **kwargs)
    parent.wait_window(dialog)
    return dialog.result


class LicenseDialog(tk.Toplevel):
    """Apple: no license for the app on this Apple ID - get it? ``result``:
    "yes" / "all" / "no" / "none" (the last two also when closed)."""

    def __init__(self, parent, label: str, arcade: bool) -> None:
        super().__init__(parent)
        self.title("Нет лицензии")
        self.transient(parent)
        self.resizable(False, False)
        self.result = "no"
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        what = ("Это игра Apple Arcade: получить её можно бесплатно, пока подписка активна (без подписки Apple "
                "откажет).\n\nТак бывает и с играми, уже скачанными на iPhone / iPad: там Arcade-игры ставятся "
                "по подписке, а путь, которым скачивает сборщик (как Apple Configurator), смотрит на покупки "
                "Apple ID - а в них игры нет, пока её не \"получить\"." if arcade
                else "Получить можно только бесплатное приложение.")
        ttk.Label(frame, text=f"{label}\n\nНа этом Apple ID нет лицензии на приложение - Apple не отдаёт его "
                              f"версии. Получить его (как \"Получить\" в App Store)? {what} Оно появится в "
                              "покупках этого Apple ID.", wraplength=420, justify="left").pack(anchor="w")
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(14, 0))
        for text, value in (("Получить", "yes"), ("Получить для всех", "all"),
                            ("Пропустить", "no"), ("Пропустить все", "none")):
            ttk.Button(buttons, text=text, command=lambda v=value: self._done(v)).pack(side="left", padx=(0, 6))
        self.bind("<Return>", lambda _e: self._done("yes"))
        self.bind("<Escape>", lambda _e: self._done("no"))
        self.protocol("WM_DELETE_WINDOW", lambda: self._done("no"))
        center(self, parent)  # over the main window, inside the screen
        self.grab_set()

    def _done(self, value: str) -> None:
        self.result = value
        self.destroy()


def ask_license(parent, label: str, arcade: bool) -> str:
    dialog = LicenseDialog(parent, label, arcade)
    parent.wait_window(dialog)
    return dialog.result


class GuiPrompts(core.Prompts):
    """What the collector core calls (from its worker thread) when it
    needs something from the user."""

    def __init__(self, root, bridge: UiBridge, default_email: str = "") -> None:
        self.root = root
        self.bridge = bridge
        self.default_email = default_email

    def ask_email(self) -> Optional[str]:
        return self.bridge.call(ask, self.root, "Вход", "Apple ID (e-mail):", self.default_email)

    def ask_password(self, email: str) -> Optional[str]:
        return self.bridge.call(ask, self.root, "Вход", f"Пароль для {email}:", "", True)

    def ask_license(self, label: str, arcade: bool) -> str:
        return self.bridge.call(ask_license, self.root, label, arcade)

    def ask_code(self) -> Optional[str]:
        return self.bridge.call(
            ask, self.root, "Подтверждение входа", "Код подтверждения:", "", False,
            "Код из 6 цифр, пришедший на ваше доверенное устройство. Кода нет? Тогда, скорее всего, "
            "неверный пароль: Apple отвечает на неверный пароль так же, как на запрос кода.")
