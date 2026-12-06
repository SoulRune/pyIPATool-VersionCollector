"""Master password in the window: unlock at start, first-start offer, and
on / off / change in Settings. The vault itself is the project's vault.py,
shared with the web server."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import List, Optional

import gui_dialogs as messagebox
from gui_place import center
from gui_secret import SecretEntry
from gui_theme import fg

TITLE = "Мастер-пароль"
WHAT = ("входы Apple (профили), cookies Apple, GitHub-токен сборщика, а также входы и ключ сессий "
        "веб-сервера в ~/.ipatool")


def _vault():
    from ipatool_api.services import vault

    return vault


class PasswordDialog(tk.Toplevel):
    """One field (unlock / current password) or two (a new password and its
    repetition, with the strength check). ``result``: the password or None."""

    def __init__(self, parent, title: str, text: str, labels: List[str], check_new: bool = False,
                 error: str = "", forgot: bool = False) -> None:
        super().__init__(parent)
        self.title(title)
        if parent.winfo_viewable() or parent.winfo_toplevel().state() == "iconic":
            self.transient(parent)
        self.resizable(False, False)
        self.result: Optional[str] = None
        self.check_new = check_new
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=text, wraplength=360, justify="left").pack(anchor="w", pady=(0, 8))
        self.vars = []
        first = None
        for label in labels:
            ttk.Label(frame, text=label).pack(anchor="w")
            var = tk.StringVar()
            entry = SecretEntry(frame, var, width=30)
            entry.pack(fill="x", pady=(2, 6))
            self.vars.append(var)
            first = first or entry
        self.error = ttk.Label(frame, text=error, foreground=fg("#b00020"), wraplength=360)
        self.error.pack(anchor="w")
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Отмена", command=self._cancel).pack(side="right")
        ttk.Button(buttons, text="OK", command=self._ok).pack(side="right", padx=(0, 6))
        self.forgot = False
        if forgot:
            ttk.Button(buttons, text="Забыл пароль...", command=self._forgot).pack(side="left")
        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        center(self, parent)
        first.focus_set()
        self.grab_set()

    def _ok(self) -> None:
        values = [v.get() for v in self.vars]
        if self.check_new:
            weak = _vault().check_password_strength(values[0])
            if weak:
                self.error.configure(text=f"Слишком простой пароль: {weak}.")
                return
            if len(values) > 1 and values[1] != values[0]:
                self.error.configure(text="Пароли не совпадают.")
                return
        self.result = values[0]
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()

    def _forgot(self) -> None:
        self.forgot = True
        self.result = None
        self.destroy()


def _show(dialog: PasswordDialog) -> Optional[str]:
    dialog.wait_window()
    return dialog.result


def ask_new_password(parent, title: str = TITLE, text: str = "") -> Optional[str]:
    return _show(PasswordDialog(parent, title, text or (
        f"Новый мастер-пароль. Им шифруются {WHAT}. Восстановить его нельзя: забытый пароль - это "
        "удалить зашифрованное (кнопка \"Забыл пароль...\"), заново войти в Apple ID и сохранить токен."),
        ["Мастер-пароль:", "Ещё раз:"], check_new=True))


def unlock(parent) -> bool:
    """Ask until the right password or Cancel."""
    vault = _vault()
    error = ""
    while True:
        dialog = PasswordDialog(parent, TITLE, f"Сохранённые данные зашифрованы ({WHAT}). "
                                "Введите мастер-пароль.", ["Мастер-пароль:"], error=error, forgot=True)
        password = _show(dialog)
        if dialog.forgot:
            if messagebox.askyesno(
                    TITLE, "Забытый пароль не восстановить. Удалить зашифрованные данные (входы Apple, cookies, "
                    "токен, а также входы веб-сервера)? Потом нужно будет заново войти и сохранить токен. "
                    "Каталог и настройки не затрагиваются.", icon="warning", parent=parent):
                files = vault.reset()
                messagebox.showinfo(TITLE, f"Удалено зашифрованных файлов: {len(files)}. Шифрование выключено - "
                                           "его можно снова включить в \"Настройках\".", parent=parent)
                return True
            continue
        if password is None:
            return False
        try:
            vault.unlock(password)
            return True
        except vault.VaultError as exc:
            error = "Неверный мастер-пароль." if "wrong" in str(exc) else str(exc)


def confirm_password(parent, text: str) -> Optional[str]:
    """Risky actions in an open window (turning encryption off, showing the
    saved token) need the master password again - whoever sits at an open
    window doesn't get them. The password, or None (cancelled)."""
    vault = _vault()
    error = ""
    while True:
        password = _show(PasswordDialog(parent, TITLE, text, ["Мастер-пароль:"], error=error))
        if password is None:
            return None
        if vault.verify_password(password):
            return password
        error = "Неверный мастер-пароль."


def guard_reveal(parent) -> bool:
    """"Показать" on a saved secret: with encryption on, only after the master password."""
    try:
        vault = _vault()
        if vault.status() != "on":
            return True
    except Exception:  # noqa: BLE001 - project not found: nothing is encrypted
        return True
    return confirm_password(parent, "Чтобы показать сохранённый токен, введите мастер-пароль.") is not None


def at_start(root) -> bool:
    """Before anything reads the stored secrets: unlock (encryption on), or
    once offer to turn it on (never decided). False: the user cancelled."""
    import os

    vault = _vault()
    password = vault.password_from_environment()
    state = vault.status()
    if state == "undecided" and os.environ.get("IPATOOL_NO_VAULT_OFFER"):
        return True  # scripted / test runs: don't ask
    if state == "on":
        if password:
            try:
                vault.unlock(password)
                return True
            except vault.VaultError:
                pass  # ask in the window
        return unlock(root)
    if state == "undecided":
        if messagebox.askyesno(
                TITLE, f"Шифровать сохранённые данные мастер-паролем?\n\nЭто {WHAT}. Без пароля их не прочитать, "
                "даже имея файлы программы. Пароль спрашивается при каждом запуске (общий с веб-сервером).\n\n"
                "Включить или выключить можно и потом, в \"Настройках\".", parent=root):
            new = ask_new_password(root)
            if new:
                files = vault.enable(new)
                messagebox.showinfo(TITLE, f"Шифрование включено, зашифровано файлов: {len(files)}.", parent=root)
                return True
        vault.decline()
    return True


# -- the Settings tab section ------------------------------------------------------


class VaultSection(ttk.LabelFrame):
    def __init__(self, parent) -> None:
        super().__init__(parent, text=TITLE, padding=8)
        self.columnconfigure(0, weight=1)
        self.state_label = ttk.Label(self, text="", wraplength=520, justify="left")
        self.state_label.grid(row=0, column=0, columnspan=3, sticky="w")
        self.toggle_button = ttk.Button(self, text="", command=self.toggle)
        self.toggle_button.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.change_button = ttk.Button(self, text="Сменить пароль...", command=self.change)
        self.change_button.grid(row=1, column=1, sticky="w", padx=(6, 0), pady=(6, 0))
        self.refresh()

    def refresh(self) -> None:
        try:
            vault = _vault()
            state = vault.status()
        except Exception:  # noqa: BLE001 - project folder not found yet
            self.state_label.configure(text="Недоступно: не найдена папка проекта pyIPATool.")
            self.toggle_button.configure(text="Включить шифрование...", state="disabled")
            self.change_button.grid_remove()
            return
        if state == "on":
            self.state_label.configure(text=f"Включено ({vault.kdf_name()}): {WHAT} зашифрованы мастер-паролем.")
            self.toggle_button.configure(text="Выключить шифрование...", state="normal")
            self.change_button.grid()
        else:
            self.state_label.configure(text=f"Выключено: {WHAT} хранятся без мастер-пароля.")
            self.toggle_button.configure(text="Включить шифрование...", state="normal")
            self.change_button.grid_remove()

    def toggle(self) -> None:
        vault = _vault()
        top = self.winfo_toplevel()
        try:
            if vault.status() == "on":
                if not messagebox.askyesno(TITLE, "Выключить шифрование? Файлы будут расшифрованы и останутся без "
                                                  "мастер-пароля (веб-сервер тоже).", parent=top):
                    return
                password = confirm_password(top, "Чтобы выключить шифрование, введите мастер-пароль.")
                if password is None:
                    return
                files = vault.disable(password)
                messagebox.showinfo(TITLE, f"Шифрование выключено, расшифровано файлов: {len(files)}.", parent=top)
            else:
                new = ask_new_password(top)
                if not new:
                    return
                files = vault.enable(new)
                messagebox.showinfo(TITLE, f"Шифрование включено, зашифровано файлов: {len(files)}.\n"
                                           "Запущенный веб-сервер нужно перезапустить с этим паролем.", parent=top)
        except vault.VaultError as exc:
            messagebox.showerror(TITLE, str(exc), parent=top)
        self.refresh()

    def change(self) -> None:
        vault = _vault()
        top = self.winfo_toplevel()
        old = _show(PasswordDialog(top, TITLE, "Текущий мастер-пароль:", ["Мастер-пароль:"]))
        if old is None:
            return
        new = ask_new_password(top, text="Новый мастер-пароль (файлы не перешифровываются - меняется только "
                                         "ключ к ним).")
        if not new:
            return
        try:
            vault.change_password(old, new)
            messagebox.showinfo(TITLE, "Мастер-пароль изменён.", parent=top)
        except vault.VaultError as exc:
            messagebox.showerror(TITLE, "Неверный текущий пароль." if "wrong" in str(exc) else str(exc), parent=top)
        self.refresh()
