"""Ctrl+C/V/X/A in any keyboard layout (matched by physical key) and a
right-click menu for every field and table. ``install(root)`` once.

Bound per widget class, so where Tk has its own binding only Tk's runs.
"""
from __future__ import annotations

import sys
import tkinter as tk
from typing import Optional

# Physical keys (Windows virtual-key codes, X11 keycodes, macOS key codes).
_KEYS = {
    "copy": {67, 54, 8},
    "paste": {86, 55, 9},
    "cut": {88, 53, 7},
    "all": {65, 38, 0},
}
_LATIN = {"copy": "c", "paste": "v", "cut": "x", "all": "a"}
_ENTRY_CLASSES = {"Entry", "TEntry", "TCombobox", "Spinbox", "TSpinbox"}
_TEXT_CLASSES = {"Text"}
_TABLE_CLASSES = {"Treeview", "Listbox"}


def _action(event) -> Optional[str]:
    for action, codes in _KEYS.items():
        if event.keysym.lower() == _LATIN[action]:
            return action
        if event.keycode in codes and not (len(event.keysym) == 1 and event.keysym.isascii()):
            return action  # same physical key, another layout
    return None


def _control(event) -> bool:
    if sys.platform == "darwin":
        return bool(event.state & 0x8) or bool(event.state & 0x4)  # Command or Control
    return bool(event.state & 0x4)


def _editable(widget) -> bool:
    try:
        state = str(widget.cget("state"))
    except tk.TclError:
        return True
    return state not in ("readonly", "disabled")


def _secret(widget) -> bool:
    try:
        return bool(str(widget.cget("show")))
    except tk.TclError:
        return False


def _has_selection(widget) -> bool:
    try:
        if widget.winfo_class() in _TEXT_CLASSES:
            return bool(widget.tag_ranges("sel"))
        return bool(widget.selection_present())
    except tk.TclError:
        return False


def _select_all(widget) -> None:
    cls = widget.winfo_class()
    if cls in _TEXT_CLASSES:
        widget.tag_add("sel", "1.0", "end-1c")
    elif cls == "Treeview":
        widget.selection_set(_tree_items(widget))
    elif cls == "Listbox":
        widget.selection_set(0, "end")
    else:
        widget.selection_range(0, "end")
        widget.icursor("end")


def _tree_items(tree, parent: str = ""):
    items = []
    for item in tree.get_children(parent):
        items.append(item)
        items.extend(_tree_items(tree, item))
    return items


def table_text(widget) -> str:
    """Selected rows of a Treeview/Listbox as text (tab-separated columns)."""
    if widget.winfo_class() == "Listbox":
        return "\n".join(str(widget.get(i)) for i in widget.curselection())
    rows = widget.selection() or ((widget.focus(),) if widget.focus() else ())
    return "\n".join("\t".join(str(v) for v in widget.item(row, "values")) for row in rows)


def column_text(tree, column: str) -> str:
    """One column of the selected rows (one value per line)."""
    rows = tree.selection() or ((tree.focus(),) if tree.focus() else ())
    return "\n".join(str(tree.set(row, column)) for row in rows)


def _columns(tree):
    """[(column, title)] of the shown columns, titles without sort arrows."""
    shown = tree["displaycolumns"]
    columns = list(tree["columns"]) if not shown or tuple(shown) == ("#all",) else list(shown)
    out = []
    for column in columns:
        title = str(tree.heading(column, "text")).replace(" ▲", "").replace(" ▼", "").strip()
        out.append((column, title or column))
    return out


def _copy_text(widget, text: str) -> None:
    if text:
        widget.clipboard_clear()
        widget.clipboard_append(text)


def _copy_table(widget) -> None:
    text = table_text(widget)
    if text:
        widget.clipboard_clear()
        widget.clipboard_append(text)


def _paste(widget) -> None:
    """Paste replacing the selection, like every other program."""
    try:
        text = widget.clipboard_get()
    except tk.TclError:
        return
    cls = widget.winfo_class()
    if cls in _TEXT_CLASSES:
        if widget.tag_ranges("sel"):
            widget.delete("sel.first", "sel.last")
        widget.insert("insert", text)
        return
    text = text.replace("\r", "").replace("\n", " ").strip() if cls in _ENTRY_CLASSES else text
    if _has_selection(widget):
        widget.delete("sel.first", "sel.last")
    widget.insert("insert", text)


def _run(widget, action: str) -> None:
    cls = widget.winfo_class()
    if cls in _TABLE_CLASSES:
        if action == "copy":
            _copy_table(widget)
        elif action == "all":
            _select_all(widget)
        return
    if action == "all":
        _select_all(widget)
    elif action == "copy":
        if not _secret(widget):
            widget.event_generate("<<Copy>>")
    elif action == "cut":
        if _editable(widget) and not _secret(widget):
            widget.event_generate("<<Cut>>")
    elif action == "paste":
        if _editable(widget):
            _paste(widget)
    elif action == "delete":
        if _editable(widget) and _has_selection(widget):
            widget.delete("sel.first", "sel.last")


def _on_key(event):
    widget = event.widget
    if not isinstance(widget, tk.Misc) or not _control(event):
        return None
    cls = widget.winfo_class()
    if cls not in _ENTRY_CLASSES | _TEXT_CLASSES | _TABLE_CLASSES:
        return None
    action = _action(event)
    if action is None:
        return None
    _run(widget, action)
    return "break"


def _select_all_after(event):
    """Ctrl+A, after the class bindings: Tk binds it to "line start" in
    entries, which wins over the generic class binding above. Selecting all
    is harmless to repeat."""
    widget = event.widget
    if not isinstance(widget, tk.Misc) or not _control(event):
        return None
    if widget.winfo_class() not in _ENTRY_CLASSES | _TEXT_CLASSES | _TABLE_CLASSES:
        return None
    if _action(event) == "all":
        _select_all(widget)
    return None


def _menu(event):
    widget = event.widget
    if not isinstance(widget, tk.Misc):
        return None
    cls = widget.winfo_class()
    if cls not in _ENTRY_CLASSES | _TEXT_CLASSES | _TABLE_CLASSES:
        return None
    menu = tk.Menu(widget, tearoff=False)
    if cls in _TABLE_CLASSES:
        if cls == "Treeview":
            row = widget.identify_row(event.y)
            if row and row not in widget.selection():
                widget.selection_set(row)
                widget.focus(row)
        else:
            index = widget.nearest(event.y)
            if index >= 0 and not widget.selection_includes(index):
                widget.selection_clear(0, "end")
                widget.selection_set(index)
        has_rows = bool(table_text(widget))
        menu.add_command(label="Копировать строку", accelerator="Ctrl+C", command=lambda: _run(widget, "copy"),
                         state="normal" if has_rows else "disabled")
        if cls == "Treeview":
            # One column: the one clicked, and any other from the submenu.
            columns = _columns(widget)
            clicked = widget.identify_column(event.x)
            try:
                here = columns[int(clicked.lstrip("#")) - 1] if clicked else None
            except (ValueError, IndexError):
                here = None
            if here:
                menu.add_command(label=f"Копировать: {here[1]}", state="normal" if has_rows else "disabled",
                                 command=lambda c=here[0]: _copy_text(widget, column_text(widget, c)))
            sub = tk.Menu(menu, tearoff=False)
            for column, title in columns:
                sub.add_command(label=title, command=lambda c=column: _copy_text(widget, column_text(widget, c)))
            menu.add_cascade(label="Копировать колонку", menu=sub, state="normal" if has_rows else "disabled")
        menu.add_command(label="Выделить всё", accelerator="Ctrl+A", command=lambda: _run(widget, "all"))
    else:
        widget.focus_set()
        editable, selected, secret = _editable(widget), _has_selection(widget), _secret(widget)
        try:
            clip = bool(widget.clipboard_get())
        except tk.TclError:
            clip = False

        def on(flag: bool) -> str:
            return "normal" if flag else "disabled"

        menu.add_command(label="Вырезать", accelerator="Ctrl+X", command=lambda: _run(widget, "cut"),
                         state=on(editable and selected and not secret))
        menu.add_command(label="Копировать", accelerator="Ctrl+C", command=lambda: _run(widget, "copy"),
                         state=on(selected and not secret))
        menu.add_command(label="Вставить", accelerator="Ctrl+V", command=lambda: _run(widget, "paste"),
                         state=on(editable and clip))
        menu.add_command(label="Удалить", command=lambda: _run(widget, "delete"), state=on(editable and selected))
        menu.add_separator()
        menu.add_command(label="Выделить всё", accelerator="Ctrl+A", command=lambda: _run(widget, "all"))
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()
    return "break"


def install(root: tk.Misc) -> None:
    for cls in sorted(_ENTRY_CLASSES | _TEXT_CLASSES | _TABLE_CLASSES):
        root.bind_class(cls, "<Control-KeyPress>", _on_key, add="+")
        if sys.platform == "darwin":
            root.bind_class(cls, "<Command-KeyPress>", _on_key, add="+")
    root.bind_all("<Control-KeyPress>", _select_all_after, add="+")
    if sys.platform == "darwin":
        root.bind_all("<Command-KeyPress>", _select_all_after, add="+")
        root.bind_all("<Button-2>", _menu, add="+")
        root.bind_all("<Control-Button-1>", _menu, add="+")
    else:
        root.bind_all("<Button-3>", _menu, add="+")
