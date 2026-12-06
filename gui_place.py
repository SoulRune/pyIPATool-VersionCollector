"""Dialog placement: centred over the main window, inside the usable screen
area. A minimized main window is restored first (on Windows it sits at
-32000, -32000)."""
from __future__ import annotations

import sys
import tkinter as tk
from typing import Tuple

FRAME = (16, 40)  # room for the system's border and title bar (width, height)


def work_area(widget: tk.Misc, x: int, y: int) -> Tuple[int, int, int, int]:
    """(left, top, right, bottom) of the usable screen area at point x, y."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

            user32 = ctypes.windll.user32
            user32.MonitorFromPoint.restype = wintypes.HMONITOR
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            monitor = user32.MonitorFromPoint(wintypes.POINT(x, y), 2)  # MONITOR_DEFAULTTONEAREST
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                work = info.rcWork  # the monitor minus the taskbar
                return work.left, work.top, work.right, work.bottom
        except Exception:  # noqa: BLE001 - fall back to the whole screen
            pass
    left, top = widget.winfo_vrootx(), widget.winfo_vrooty()
    return (max(left, 0), max(top, 0), max(left, 0) + widget.winfo_screenwidth(),
            max(top, 0) + widget.winfo_screenheight())


def center(dialog: tk.Toplevel, parent: tk.Misc) -> None:
    """Place the dialog before it is first shown (moved after showing, Windows
    can leave it in the corner)."""
    top = parent.winfo_toplevel()
    dialog.withdraw()  # not shown until placed
    try:
        if top.state() == "iconic":
            top.deiconify()
            top.update_idletasks()
    except tk.TclError:
        pass
    dialog.update_idletasks()
    width, height = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
    if top.winfo_viewable() and top.winfo_width() > 1:
        cx = top.winfo_rootx() + top.winfo_width() // 2
        cy = top.winfo_rooty() + top.winfo_height() // 3
    else:  # main window hidden (master password at start): the screen
        cx, cy = dialog.winfo_screenwidth() // 2, dialog.winfo_screenheight() // 3
    left, upper, right, bottom = work_area(dialog, cx, cy)
    x = cx - width // 2
    y = cy - height // 3
    x = max(left, min(x, right - width - FRAME[0]))
    y = max(upper, min(y, bottom - height - FRAME[1]))
    dialog.geometry(f"+{x}+{y}")
    dialog.deiconify()
    dialog.lift()

    def check() -> None:  # moved by the system after all: put it back once
        try:
            if dialog.winfo_exists() and (abs(dialog.winfo_rootx() - x) > 60 or abs(dialog.winfo_rooty() - y) > 80):
                dialog.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass

    dialog.after(80, check)
