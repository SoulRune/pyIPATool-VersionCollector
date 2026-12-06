"""Message and file dialogs drawn with Tk, so they follow the window's theme
(native ones follow the system's). Same calls and results as tkinter's
messagebox / filedialog."""
from __future__ import annotations

import os
import string
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import List, Optional, Sequence, Tuple

from gui_place import center
from gui_theme import fg

_ICON_COLORS = {"info": "#2f6fb5", "warning": "#c98a00", "error": "#c62828", "question": "#2f6fb5"}
_last_dir: List[str] = []


def _parent(parent) -> tk.Misc:
    if parent is not None:
        return parent
    root = tk._default_root  # type: ignore[attr-defined]
    if root is None:
        raise RuntimeError("no Tk window")
    return root


def _modal(dialog: tk.Toplevel, parent: tk.Misc, focus: tk.Misc) -> None:
    top = parent.winfo_toplevel()
    center(dialog, parent)  # also restores a minimized main window
    if top.winfo_viewable():
        dialog.transient(top)
    focus.focus_set()
    try:
        dialog.grab_set()
    except tk.TclError:  # another grab (rare): still usable
        pass
    dialog.wait_window()


def _draw_mark(canvas: tk.Canvas, kind: str) -> None:
    """The sign in the round icon, drawn with lines (the same with any font)."""
    white = {"fill": "#ffffff", "width": 3.5, "capstyle": "round"}
    if kind == "error":
        canvas.create_line(12, 12, 24, 24, **white)
        canvas.create_line(24, 12, 12, 24, **white)
    elif kind == "warning":
        canvas.create_line(18, 9, 18, 21, **white)
        canvas.create_oval(16, 25, 20, 29, fill="#ffffff", outline="")
    elif kind == "question":
        canvas.create_arc(12, 8, 24, 20, start=-90, extent=270, style="arc", outline="#ffffff", width=3)
        canvas.create_line(18, 20, 18, 22, **white)
        canvas.create_oval(16, 25, 20, 29, fill="#ffffff", outline="")
    else:  # info
        canvas.create_oval(16, 8, 20, 12, fill="#ffffff", outline="")
        canvas.create_line(18, 16, 18, 27, **white)


class MessageDialog(tk.Toplevel):
    def __init__(self, parent, title: str, message: str, kind: str, buttons: Sequence[Tuple[str, object]],
                 default: int = 0, cancel_value: object = None) -> None:
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.result = cancel_value
        frame = ttk.Frame(self, padding=(16, 14, 16, 12))
        frame.pack(fill="both", expand=True)
        background = ttk.Style(self).lookup("TFrame", "background") or self.cget("background")
        icon = tk.Canvas(frame, width=36, height=36, highlightthickness=0, borderwidth=0, background=background)
        icon.grid(row=0, column=0, sticky="n", padx=(0, 12))
        icon.create_oval(2, 2, 34, 34, fill=_ICON_COLORS.get(kind, "#2f6fb5"), outline="")
        _draw_mark(icon, kind)
        ttk.Label(frame, text=message, wraplength=420, justify="left").grid(row=0, column=1, sticky="w")
        row = ttk.Frame(frame)
        row.grid(row=1, column=0, columnspan=2, sticky="e", pady=(14, 0))
        widgets = []
        for text, value in buttons:
            button = ttk.Button(row, text=text, command=lambda v=value: self._close(v))
            button.pack(side="left", padx=(6, 0))
            button.bind("<Return>", lambda _e, v=value: self._close(v))
            widgets.append(button)
        self.bind("<Escape>", lambda _e: self._close(cancel_value))
        self.protocol("WM_DELETE_WINDOW", lambda: self._close(cancel_value))
        if kind in ("warning", "error"):
            self.bell()
        _modal(self, parent, widgets[default])

    def _close(self, value) -> None:
        self.result = value
        self.destroy()


def _message(kind: str, title, message, parent=None, **_options) -> str:
    MessageDialog(_parent(parent), str(title or ""), str(message or ""), kind, [("OK", "ok")], cancel_value="ok")
    return "ok"


def showinfo(title=None, message=None, parent=None, **options) -> str:
    return _message("info", title, message, parent, **options)


def showwarning(title=None, message=None, parent=None, **options) -> str:
    return _message("warning", title, message, parent, **options)


def showerror(title=None, message=None, parent=None, **options) -> str:
    return _message("error", title, message, parent, **options)


def askyesno(title=None, message=None, parent=None, icon: str = "question", **_options) -> bool:
    kind = icon if icon in _ICON_COLORS else "question"
    dialog = MessageDialog(_parent(parent), str(title or ""), str(message or ""), kind,
                           [("Да", True), ("Нет", False)], cancel_value=False)
    return bool(dialog.result)


# -- files and folders ------------------------------------------------------------


def _drives() -> List[str]:
    if sys.platform != "win32":
        return []
    listdrives = getattr(os, "listdrives", None)  # Python 3.12+
    if listdrives:
        try:
            return list(listdrives())
        except OSError:
            pass
    return [f"{letter}:\\" for letter in string.ascii_uppercase if os.path.exists(f"{letter}:\\")]


def _size(value: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024 or unit == "ГБ":
            return f"{value:.0f} {unit}" if unit == "Б" else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def _patterns(filetype: Tuple[str, str]) -> List[str]:
    return [p.lower() for p in str(filetype[1]).split()]


def _matches(name: str, patterns: List[str]) -> bool:
    import fnmatch

    return any(p in ("*", "*.*") or fnmatch.fnmatch(name.lower(), p) for p in patterns)


class FileDialog(tk.Toplevel):
    """mode: "open", "save" or "dir"."""

    def __init__(self, parent, mode: str, title: str = "", initialdir: Optional[str] = None,
                 initialfile: str = "", filetypes: Sequence[Tuple[str, str]] = (),
                 defaultextension: str = "") -> None:
        super().__init__(parent)
        self.mode = mode
        self.title(title or {"open": "Открыть", "save": "Сохранить как", "dir": "Выбор папки"}[mode])
        self.minsize(520, 340)
        self.geometry("680x440")
        self.result = ""
        self.defaultextension = defaultextension
        self.filetypes = list(filetypes) or [("Все", "*.*")]
        start = Path(initialdir or (_last_dir[0] if _last_dir else "") or Path.home()).expanduser()
        while not start.is_dir() and start != start.parent:
            start = start.parent
        self.folder = start.resolve() if start.is_dir() else Path.home()

        frame = ttk.Frame(self, padding=10)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(1, weight=1)

        top = ttk.Frame(frame)
        top.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        top.columnconfigure(2, weight=1)
        ttk.Button(top, text="Вверх", command=self.up).grid(row=0, column=0, padx=(0, 4))
        ttk.Button(top, text="Домой", command=lambda: self.go(Path.home())).grid(row=0, column=1, padx=(0, 6))
        self.path_var = tk.StringVar()
        path_entry = ttk.Entry(top, textvariable=self.path_var)
        path_entry.grid(row=0, column=2, sticky="ew")
        path_entry.bind("<Return>", lambda _e: self.go(Path(self.path_var.get()).expanduser()))
        drives = _drives()
        if drives:
            self.drive_var = tk.StringVar()
            box = ttk.Combobox(top, textvariable=self.drive_var, values=drives, width=5, state="readonly")
            box.grid(row=0, column=3, padx=(6, 0))
            box.bind("<<ComboboxSelected>>", lambda _e: self.go(Path(self.drive_var.get())))

        self.tree = ttk.Treeview(frame, columns=("size", "date"), selectmode="browse")
        self.tree.heading("#0", text="Имя", anchor="w")
        self.tree.heading("size", text="Размер", anchor="e")
        self.tree.heading("date", text="Изменён", anchor="w")
        self.tree.column("#0", width=360, stretch=True)
        self.tree.column("size", width=100, anchor="e", stretch=False)
        self.tree.column("date", width=140, stretch=False)
        self.tree.grid(row=1, column=0, columnspan=2, sticky="nsew")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        bar.grid(row=1, column=2, sticky="ns")
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind("<Double-1>", self._double)
        self.tree.bind("<Return>", self._double)
        self.tree.bind("<<TreeviewSelect>>", self._selected)

        bottom = ttk.Frame(frame)
        bottom.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        bottom.columnconfigure(1, weight=1)
        self.name_var = tk.StringVar(value=initialfile)
        self.type_var = tk.StringVar()
        self.hidden = tk.BooleanVar(value=False)
        self.status = ttk.Label(bottom, text="", foreground=fg("#b00020"))
        focus = self.tree
        if mode != "dir":
            ttk.Label(bottom, text="Имя файла:").grid(row=0, column=0, sticky="w", padx=(0, 6))
            name_entry = ttk.Entry(bottom, textvariable=self.name_var)
            name_entry.grid(row=0, column=1, sticky="ew")
            name_entry.bind("<Return>", lambda _e: self.accept())
            labels = [f"{label} ({pattern})" for label, pattern in self.filetypes]
            types = ttk.Combobox(bottom, textvariable=self.type_var, values=labels, state="readonly", width=18)
            types.grid(row=0, column=2, padx=(6, 0))
            types.current(0)
            types.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
            if mode == "save":
                focus = name_entry
        ttk.Checkbutton(bottom, text="Скрытые", variable=self.hidden, command=self.refresh).grid(
            row=1, column=0, sticky="w", pady=(6, 0))
        self.status.grid(row=1, column=1, sticky="w", pady=(6, 0))
        buttons = ttk.Frame(bottom)
        buttons.grid(row=1, column=2, sticky="e", pady=(6, 0))
        accept = {"open": "Открыть", "save": "Сохранить", "dir": "Выбрать папку"}[mode]
        ttk.Button(buttons, text=accept, command=self.accept).pack(side="left")
        ttk.Button(buttons, text="Отмена", command=self.destroy).pack(side="left", padx=(6, 0))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.go(self.folder)
        _modal(self, parent, focus)

    # -- navigation
    def patterns(self) -> List[str]:
        index = 0
        if self.mode != "dir":
            labels = [f"{label} ({pattern})" for label, pattern in self.filetypes]
            if self.type_var.get() in labels:
                index = labels.index(self.type_var.get())
        return _patterns(self.filetypes[index])

    def go(self, folder: Path) -> None:
        try:
            folder = folder.resolve()
        except OSError:
            pass
        if not folder.is_dir():
            self.status.configure(text="Нет такой папки.")
            self.path_var.set(str(self.folder))
            return
        self.folder = folder
        self.path_var.set(str(folder))
        self.refresh()

    def up(self) -> None:
        if self.folder.parent != self.folder:
            self.go(self.folder.parent)

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.status.configure(text="")
        try:
            entries = list(os.scandir(self.folder))
        except OSError as exc:
            self.status.configure(text=f"Нет доступа: {exc.strerror or exc}")
            return
        show_hidden = bool(self.hidden.get())
        patterns = self.patterns()
        folders, files = [], []
        for entry in entries:
            if not show_hidden and entry.name.startswith("."):
                continue
            try:
                is_dir = entry.is_dir()
                info = entry.stat()
            except OSError:
                continue
            if is_dir:
                folders.append((entry.name, info))
            elif self.mode != "dir" and _matches(entry.name, patterns):
                files.append((entry.name, info))
        for name, info in sorted(folders, key=lambda x: x[0].casefold()):
            self.tree.insert("", "end", iid="d:" + name, text=name + os.sep,
                             values=("", time.strftime("%Y-%m-%d %H:%M", time.localtime(info.st_mtime))))
        for name, info in sorted(files, key=lambda x: x[0].casefold()):
            self.tree.insert("", "end", iid="f:" + name, text=name,
                             values=(_size(info.st_size), time.strftime("%Y-%m-%d %H:%M",
                                                                        time.localtime(info.st_mtime))))

    def _selected(self, _event=None) -> None:
        item = self.tree.focus()
        if item.startswith("f:"):
            self.name_var.set(item[2:])

    def _double(self, _event=None) -> None:
        item = self.tree.focus()
        if item.startswith("d:"):
            self.go(self.folder / item[2:])
        elif item.startswith("f:"):
            self.name_var.set(item[2:])
            self.accept()

    # -- result
    def accept(self) -> None:
        if self.mode == "dir":
            item = self.tree.focus()
            chosen = self.folder / item[2:] if item.startswith("d:") and self.tree.selection() else self.folder
            self._done(chosen)
            return
        name = self.name_var.get().strip()
        if not name:
            self.status.configure(text="Укажите имя файла.")
            return
        path = Path(name).expanduser()
        if not path.is_absolute():
            path = self.folder / path
        if path.is_dir():
            self.name_var.set("")
            self.go(path)
            return
        if self.mode == "open":
            if not path.is_file():
                self.status.configure(text="Такого файла нет.")
                return
        else:
            if not path.suffix and self.defaultextension:
                path = path.with_name(path.name + self.defaultextension)
            if not path.parent.is_dir():
                self.status.configure(text="Нет такой папки.")
                return
            if path.exists() and not askyesno("Сохранить как", f"Файл {path.name} уже есть. Заменить?",
                                              parent=self, icon="warning"):
                return
        self._done(path)

    def _done(self, path: Path) -> None:
        self.result = str(path)
        _last_dir[:] = [str(path if self.mode == "dir" else path.parent)]
        self.destroy()


def askopenfilename(parent=None, title: str = "", initialdir=None, filetypes=(), **_options) -> str:
    return FileDialog(_parent(parent), "open", title, initialdir, filetypes=filetypes).result


def asksaveasfilename(parent=None, title: str = "", initialdir=None, initialfile: str = "", filetypes=(),
                      defaultextension: str = "", **_options) -> str:
    return FileDialog(_parent(parent), "save", title, initialdir, initialfile, filetypes, defaultextension).result


def askdirectory(parent=None, title: str = "", initialdir=None, **_options) -> str:
    return FileDialog(_parent(parent), "dir", title, initialdir).result
