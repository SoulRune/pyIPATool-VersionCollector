"""Light and dark theme ("Тема оформления" in Settings).

One ttk style built on "clam" in two palettes. Plain Tk widgets (journal,
canvas, menus, combobox lists) and fixed text colours are recoloured from the
same palette; the system title bar is asked for matching colours.
"Системная" follows Windows / macOS app mode, light elsewhere.
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk
from typing import Dict, Optional

DARK_THEME = "collector-dark"
LIGHT_THEME = "collector-light"

DARK = {
    "bg": "#1f2124", "fg": "#e6e6e6", "field": "#2b2d31", "button": "#30333a", "active": "#3a3f47",
    "pressed": "#454b55", "border": "#3d4148", "select": "#2f5f9e", "select_fg": "#ffffff",
    "disabled": "#7d8086", "heading": "#2a2d32", "trough": "#26282c", "accent": "#5b9bd5",
}
LIGHT = {
    "bg": "#f3f4f6", "fg": "#1f2124", "field": "#ffffff", "button": "#e3e6ea", "active": "#d5dae1",
    "pressed": "#c6ccd5", "border": "#c4c9d0", "select": "#2f6fb5", "select_fg": "#ffffff",
    "disabled": "#9a9da2", "heading": "#e9ecef", "trough": "#e6e8eb", "accent": "#2f6fb5",
}
# Text colours used in the window (grey hints, red errors, yellow warnings,
# green "signed in") -> their versions readable on the dark background.
DARK_TEXT = {
    "#666": "#a3a6ab", "#666666": "#a3a6ab", "#555": "#b0b3b8", "#555555": "#b0b3b8",
    "#888": "#9a9da2", "#888888": "#9a9da2",
    "#b00020": "#ff7a7a", "#8a6d00": "#e3bd5a", "#1b5e20": "#7bc67e",
}
LIGHT_TEXT = {dark: light for light, dark in DARK_TEXT.items() if len(light) == 7}
_TREE_TAGS = ("lost", "unknown")

_state: Dict[str, object] = {"applied": False, "dark": False}


def system_is_dark(root: tk.Misc) -> bool:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        except OSError:
            return False
    if sys.platform == "darwin":
        try:
            return bool(int(root.tk.call("tk::unsupported::MacWindowStyle", "isdark", root)))
        except (tk.TclError, ValueError):
            return False
    return False


def resolve(mode: str, root: tk.Misc) -> bool:
    mode = (mode or "").strip().lower()
    if mode in ("тёмная", "темная", "dark"):
        return True
    if mode in ("светлая", "light"):
        return False
    return system_is_dark(root)


def palette(dark: bool) -> Dict[str, str]:
    return DARK if dark else LIGHT


def _create(style: ttk.Style, name: str, c: Dict[str, str]) -> None:
    if name in style.theme_names():
        return
    style.theme_create(name, parent="clam", settings={
        ".": {"configure": {"background": c["bg"], "foreground": c["fg"], "fieldbackground": c["field"],
                            "bordercolor": c["border"], "darkcolor": c["bg"], "lightcolor": c["border"],
                            "troughcolor": c["trough"], "selectbackground": c["select"],
                            "selectforeground": c["select_fg"], "insertcolor": c["fg"], "focuscolor": c["accent"]},
              "map": {"foreground": [("disabled", c["disabled"])]}},
        "TFrame": {"configure": {"background": c["bg"]}},
        "TLabel": {"configure": {"background": c["bg"], "foreground": c["fg"]}},
        "TLabelframe": {"configure": {"background": c["bg"], "bordercolor": c["border"]}},
        "TLabelframe.Label": {"configure": {"background": c["bg"], "foreground": c["fg"]}},
        "TButton": {"configure": {"background": c["button"], "foreground": c["fg"], "bordercolor": c["border"],
                                  "lightcolor": c["button"], "darkcolor": c["button"], "padding": (8, 3),
                                  "anchor": "center"},  # text centred also on fixed-width buttons
                    "map": {"background": [("disabled", c["bg"]), ("pressed", c["pressed"]), ("active", c["active"])],
                            "foreground": [("disabled", c["disabled"])]}},
        # Small square buttons with one sign ("+", "..."): no wide side padding.
        "Icon.TButton": {"configure": {"padding": (4, 3), "anchor": "center", "width": 2}},
        "TCheckbutton": {"configure": {"background": c["bg"], "foreground": c["fg"],
                                       "indicatorbackground": c["field"], "indicatorforeground": c["fg"]},
                         "map": {"background": [("active", c["bg"])],
                                 "indicatorbackground": [("pressed", c["active"]), ("selected", c["field"])]}},
        "TEntry": {"configure": {"fieldbackground": c["field"], "foreground": c["fg"], "insertcolor": c["fg"],
                                 "bordercolor": c["border"], "lightcolor": c["field"], "darkcolor": c["field"]},
                   "map": {"fieldbackground": [("readonly", c["bg"]), ("disabled", c["bg"])]}},
        "TCombobox": {"configure": {"fieldbackground": c["field"], "foreground": c["fg"], "background": c["button"],
                                    "arrowcolor": c["fg"], "bordercolor": c["border"], "insertcolor": c["fg"]},
                      "map": {"fieldbackground": [("readonly", c["field"]), ("disabled", c["bg"])],
                              "foreground": [("disabled", c["disabled"])],
                              "selectbackground": [("readonly", c["field"])],
                              "selectforeground": [("readonly", c["fg"])]}},
        "TSpinbox": {"configure": {"fieldbackground": c["field"], "foreground": c["fg"], "background": c["button"],
                                   "arrowcolor": c["fg"], "bordercolor": c["border"], "insertcolor": c["fg"]}},
        "TNotebook": {"configure": {"background": c["bg"], "bordercolor": c["border"], "tabmargins": (2, 4, 2, 0)}},
        "TNotebook.Tab": {"configure": {"background": c["button"], "foreground": c["fg"], "padding": (8, 3),
                                        "bordercolor": c["border"]},
                          "map": {"background": [("selected", c["bg"]), ("active", c["active"])],
                                  "foreground": [("selected", c["fg"])]}},
        "Treeview": {"configure": {"background": c["field"], "fieldbackground": c["field"], "foreground": c["fg"],
                                   "bordercolor": c["border"]},
                     "map": {"background": [("selected", c["select"])],
                             "foreground": [("selected", c["select_fg"])]}},
        "Treeview.Heading": {"configure": {"background": c["heading"], "foreground": c["fg"],
                                           "bordercolor": c["border"], "relief": "flat"},
                             "map": {"background": [("active", c["active"])]}},
        "TScrollbar": {"configure": {"background": c["button"], "troughcolor": c["trough"],
                                     "bordercolor": c["border"], "arrowcolor": c["fg"]},
                       "map": {"background": [("active", c["active"])]}},
        "TProgressbar": {"configure": {"background": c["accent"], "troughcolor": c["trough"],
                                       "bordercolor": c["border"]}},
        "TSeparator": {"configure": {"background": c["border"]}},
    })


def _recolor(widget: tk.Misc, dark: bool) -> None:
    c = palette(dark)
    cls = widget.winfo_class()
    try:
        if cls in ("Text", "Listbox"):
            widget.configure(background=c["field"], foreground=c["fg"], selectbackground=c["select"],
                             selectforeground=c["select_fg"], highlightbackground=c["border"],
                             highlightcolor=c["accent"], **({"insertbackground": c["fg"]} if cls == "Text" else {}))
            if cls == "Text":
                widget.configure(relief="flat", borderwidth=0, highlightthickness=1)
                for tag in widget.tag_names():
                    _swap(widget, tag, dark)
        elif cls == "Scrollbar":
            widget.configure(background=c["button"], troughcolor=c["trough"], activebackground=c["active"],
                             highlightbackground=c["bg"])
        elif cls in ("Canvas", "Toplevel", "Tk", "Frame"):
            widget.configure(background=c["bg"])
        elif cls == "Menu":
            widget.configure(background=c["field"], foreground=c["fg"], activebackground=c["select"],
                             activeforeground=c["select_fg"], borderwidth=1, relief="solid")
        elif cls == "TLabel":
            current = str(widget.cget("foreground") or "")
            if current:
                widget.configure(foreground=_map(current, dark))
        elif cls == "Treeview":
            for tag in _TREE_TAGS:
                _swap_tree(widget, tag, dark)
        elif cls == "TCombobox":
            try:  # its drop-down list (created on first use)
                popdown = widget.tk.call("ttk::combobox::PopdownWindow", widget)
                widget.tk.call(f"{popdown}.f.l", "configure", "-background", c["field"], "-foreground", c["fg"],
                               "-selectbackground", c["select"], "-selectforeground", c["select_fg"])
            except tk.TclError:
                pass
    except tk.TclError:
        pass
    for child in widget.winfo_children():
        _recolor(child, dark)


def _map(color: str, dark: bool) -> str:
    key = color.lower()
    if dark:
        return DARK_TEXT.get(key, color)
    return LIGHT_TEXT.get(key, color)


def fg(color: str) -> str:
    """A text colour for the current theme (use when creating / re-colouring widgets)."""
    return _map(color, bool(_state["dark"]))


def _swap(text: tk.Text, tag: str, dark: bool) -> None:
    current = str(text.tag_cget(tag, "foreground") or "")
    if current:
        text.tag_configure(tag, foreground=_map(current, dark))


def _swap_tree(tree: ttk.Treeview, tag: str, dark: bool) -> None:
    try:
        current = str(tree.tag_configure(tag, "foreground") or "")
    except tk.TclError:
        return
    if current:
        tree.tag_configure(tag, foreground=_map(current, dark))


def _colorref(window: tk.Misc, color: str) -> int:
    r, g, b = (v // 257 for v in window.winfo_rgb(color))
    return r | (g << 8) | (b << 16)  # Windows COLORREF: 0x00BBGGRR


def _title_bar(window: tk.Misc, dark: bool, repaint: bool = True) -> None:
    """Ask the system to draw the title bar in the theme: Windows 11 exact
    colours, Windows 10 dark/light, macOS appearance, Linux GTK hint."""
    try:
        if sys.platform == "win32":
            _title_bar_windows(window, dark, repaint)
        elif sys.platform == "darwin":
            window.tk.call("::tk::unsupported::MacWindowStyle", "appearance", window,
                           "darkaqua" if dark else "aqua")
        elif _xprop:
            import subprocess

            subprocess.Popen([_xprop, "-id", str(int(window.wm_frame(), 16)), "-f", "_GTK_THEME_VARIANT", "8u",
                              "-set", "_GTK_THEME_VARIANT", "dark" if dark else "light"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001 - not supported here: the bar stays as the system draws it
        pass


def _title_bar_windows(window: tk.Misc, dark: bool, repaint: bool = True) -> None:
    import ctypes

    hwnd = int(window.wm_frame(), 16)  # the outer window with the title bar
    dwm = ctypes.windll.dwmapi

    def set_attribute(attribute: int, value: int) -> bool:
        data = ctypes.c_int(value)
        return dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data)) == 0

    if not set_attribute(20, 1 if dark else 0):  # DWMWA_USE_IMMERSIVE_DARK_MODE
        set_attribute(19, 1 if dark else 0)  # Windows 10 before 20H1
    # Windows 11: the bar in the window's own background / text colours.
    background, foreground = palette(dark)["bg"], palette(dark)["fg"]
    set_attribute(35, _colorref(window, background))  # DWMWA_CAPTION_COLOR
    set_attribute(36, _colorref(window, foreground))  # DWMWA_TEXT_COLOR
    if not repaint:
        return  # a window just being shown: drawn with these colours anyway
    # Repaint the frame of a window already on screen (theme switched); not
    # while one is being shown - Tk could then keep it at its first spot.
    ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    ctypes.windll.user32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0080 | 0x0400)


def _find_xprop() -> Optional[str]:
    if sys.platform in ("win32", "darwin"):
        return None
    import shutil

    return shutil.which("xprop")


_xprop = _find_xprop()


def _on_map(event) -> None:
    widget = event.widget
    if isinstance(widget, (tk.Tk, tk.Toplevel)):
        dark = bool(_state["dark"])
        _title_bar(widget, dark, repaint=False)
        if sys.platform == "win32":  # Windows 10 may draw the old bar until repainted: once it's in place
            widget.after(200, lambda: widget.winfo_exists() and _title_bar(widget, dark))


def _windows(widget: tk.Misc):
    if isinstance(widget, (tk.Tk, tk.Toplevel)):
        yield widget
    for child in widget.winfo_children():
        yield from _windows(child)


def apply(root: tk.Tk, mode: str) -> bool:
    """Set the theme (also on an open window). Returns True for dark."""
    style = ttk.Style(root)
    dark = resolve(mode, root)
    c = palette(dark)
    name = DARK_THEME if dark else LIGHT_THEME
    _create(style, name, c)
    style.theme_use(name)
    root.option_clear()  # only this module adds options
    for pattern, value in (("*TCombobox*Listbox.background", c["field"]),
                           ("*TCombobox*Listbox.foreground", c["fg"]),
                           ("*TCombobox*Listbox.selectBackground", c["select"]),
                           ("*TCombobox*Listbox.selectForeground", c["select_fg"]),
                           ("*Menu.background", c["field"]), ("*Menu.foreground", c["fg"]),
                           ("*Menu.activeBackground", c["select"]), ("*Menu.activeForeground", c["select_fg"]),
                           ("*Toplevel.background", c["bg"])):
        root.option_add(pattern, value, "interactive")
    _state["dark"] = dark
    _state["applied"] = True
    _recolor(root, dark)
    if not _state.get("map_bound"):  # title bars of the window and of dialogs opened later
        root.bind_class("Tk", "<Map>", _on_map, add="+")
        root.bind_class("Toplevel", "<Map>", _on_map, add="+")
        _state["map_bound"] = True
    for window in _windows(root):
        if window.winfo_ismapped():
            _title_bar(window, dark)
    return dark


def recolor(widget: tk.Misc) -> None:
    """For windows created later (dialogs): apply the current theme's colours."""
    if _state["applied"]:
        _recolor(widget, bool(_state["dark"]))
