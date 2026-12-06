"""A hidden field (password, token) with a "Показать"/"Скрыть" button on the
right, like the eye button on websites. Text instead of an eye icon: Tk 8.6
(Windows Python) can't draw emoji outside the Basic Multilingual Plane."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

MASK = "*"


class SecretEntry(ttk.Frame):
    def __init__(self, parent, textvariable: tk.StringVar, width: int = 0, reveal_guard=None) -> None:
        """``reveal_guard()``: asked before showing the text (e.g. the master
        password for a saved token); False keeps it hidden."""
        super().__init__(parent)
        self.reveal_guard = reveal_guard
        self.columnconfigure(0, weight=1)
        options = {"textvariable": textvariable, "show": MASK}
        if width:
            options["width"] = width
        self.entry = ttk.Entry(self, **options)
        self.entry.grid(row=0, column=0, sticky="ew")
        self.button = ttk.Button(self, text="Показать", width=9, command=self.toggle, takefocus=False)
        self.button.grid(row=0, column=1, padx=(4, 0))

    @property
    def shown(self) -> bool:
        return not str(self.entry.cget("show"))

    def toggle(self) -> None:
        show = not self.shown
        if show and self.reveal_guard is not None and not self.reveal_guard():
            return
        self.entry.configure(show="" if show else MASK)
        self.button.configure(text="Скрыть" if show else "Показать")
        self.entry.focus_set()
        self.entry.icursor("end")

    # Used like an Entry by callers.
    def focus_set(self) -> None:
        self.entry.focus_set()

    def icursor(self, index) -> None:
        self.entry.icursor(index)

    def get(self) -> str:
        return self.entry.get()
