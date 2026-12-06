"""A frame that scrolls vertically when its content doesn't fit (the Settings
tab in a small window). Put widgets into ``.body``. The scrollbar shows up
only when needed; the mouse wheel scrolls while the pointer is over it (any widget inside)."""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk


class ScrollFrame(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        background = ttk.Style(self).lookup("TFrame", "background") or None
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, background=background)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.body = ttk.Frame(self.canvas)
        self._window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _e: self._update())
        self.canvas.bind("<Configure>", lambda _e: self._update())
        events = ("<Button-4>", "<Button-5>") if sys.platform.startswith("linux") else ("<MouseWheel>",)
        for event in events:
            self.bind_all(event, self._on_wheel, add="+")

    def _update(self) -> None:
        # Full width (fields stretch); height: the content's, at least the view's.
        width = self.canvas.winfo_width()
        height = max(self.body.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.itemconfigure(self._window, width=width, height=height)
        self.canvas.configure(scrollregion=(0, 0, width, self.body.winfo_reqheight()))

    def _on_scroll(self, first, last) -> None:
        self.scrollbar.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.scrollbar.grid_remove()  # everything fits
            self.canvas.yview_moveto(0)
        else:
            self.scrollbar.grid()

    def _fits(self) -> bool:
        first, last = self.canvas.yview()
        return first <= 0.0 and last >= 1.0

    def _under_pointer(self, event) -> bool:
        """Is the pointer over this frame (or anything inside it)?"""
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            return False
        while widget is not None:
            if widget is self:
                return True
            widget = widget.master
        return False

    def _on_wheel(self, event) -> None:
        if not self.winfo_ismapped() or self._fits() or not self._under_pointer(event):
            return
        widget = event.widget
        # Let lists inside (a combobox's drop-down) scroll themselves.
        if isinstance(widget, tk.Misc) and widget.winfo_class() in ("Listbox", "Text", "Treeview"):
            return
        if getattr(event, "num", None) == 4:
            step = -1
        elif getattr(event, "num", None) == 5:
            step = 1
        else:
            delta = event.delta if sys.platform == "darwin" else event.delta // 120
            step = -delta if delta else 0
        if step:
            self.canvas.yview_scroll(step, "units")
