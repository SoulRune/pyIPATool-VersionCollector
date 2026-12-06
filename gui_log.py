"""Journal tab: a read-only log that can be selected, copied and saved.

The Text stays "normal" (a disabled one can't be copied from on Windows) and
keys that would edit it are swallowed.
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk

import gui_dialogs as filedialog
from gui_theme import fg

# Physical keys for C and A (Windows virtual-key codes / X11 keycodes /
# macOS), so the shortcuts also work in the Russian layout.
_KEY_C = {67, 54, 8}
_KEY_A = {65, 38, 0}
_NAVIGATION = {"Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next"}


class LogView(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent, padding=10)
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Копировать", command=self.copy).pack(side="left")
        ttk.Button(bar, text="Сохранить в файл...", command=self.save).pack(side="left", padx=6)
        ttk.Button(bar, text="Очистить", command=self.clear).pack(side="left")
        ttk.Label(bar, text="Копировать: выделенное, а без выделения - весь журнал",
                  foreground=fg("#666")).pack(side="right")

        # Text + a ttk scrollbar (not ScrolledText: its Tk scrollbar is the
        # system's on Windows and ignores the theme's colours).
        holder = ttk.Frame(self)
        holder.pack(fill="both", expand=True)
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        self.text = tk.Text(holder, height=10, wrap="word")
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.text.tag_configure("error", foreground=fg("#b00020"))
        self.text.tag_configure("warn", foreground=fg("#8a6d00"))
        self.text.tag_configure("detail", foreground=fg("#888888"))

        self.text.bind("<Key>", self._on_key)
        for event in ("<<Paste>>", "<<Cut>>", "<<Clear>>", "<<PasteSelection>>"):
            self.text.bind(event, lambda _e: "break")

        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Копировать", command=self.copy)
        self.menu.add_command(label="Выделить всё", command=self.select_all)
        self.menu.add_separator()
        self.menu.add_command(label="Сохранить в файл...", command=self.save)
        self.menu.add_command(label="Очистить", command=self.clear)
        right_click = "<Button-2>" if sys.platform == "darwin" else "<Button-3>"
        self.text.bind(right_click, self._popup)

    # -- writing (from LogHandler, on the UI thread) ---------------------------

    def append(self, line: str, tag: str = "") -> None:
        at_end = self.text.yview()[1] >= 0.999
        self.text.insert("end", line, tag)
        if at_end:  # don't jump away while the user is reading/selecting above
            self.text.see("end")

    # -- read-only behaviour ---------------------------------------------------

    def _on_key(self, event):
        control = bool(event.state & 0x4) or (sys.platform == "darwin" and bool(event.state & 0x8))
        if control and (event.keycode in _KEY_C or event.keysym.lower() == "c"):
            self.copy()
            return "break"
        if control and (event.keycode in _KEY_A or event.keysym.lower() == "a"):
            self.select_all()
            return "break"
        if event.keysym in _NAVIGATION:
            return None  # moving the cursor / extending the selection is fine
        return "break"  # anything else would edit the journal

    def _popup(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()
        return "break"  # its own menu - not the general one from gui_clipboard

    # -- actions ---------------------------------------------------------------

    def contents(self) -> str:
        try:
            return self.text.get("sel.first", "sel.last")
        except tk.TclError:  # nothing selected - the whole journal
            return self.text.get("1.0", "end-1c")

    def copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.contents())

    def select_all(self) -> None:
        self.text.tag_add("sel", "1.0", "end-1c")
        self.text.focus_set()

    def save(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".txt", initialfile="collector-log.txt",
                                            filetypes=[("Текст", "*.txt"), ("Все", "*.*")])
        if path:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(self.text.get("1.0", "end-1c"))

    def clear(self) -> None:
        self.text.delete("1.0", "end")
