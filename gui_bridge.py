"""Background work and the Tk window: workers queue callables that the main
thread runs every 100 ms; ``call`` waits for the result."""
from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from typing import Any, Callable


class UiBridge:
    def __init__(self, root) -> None:
        self.root = root
        self._queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._main = threading.get_ident()
        self.pump()

    def pump(self) -> None:
        while True:
            try:
                job = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                job()
            except Exception:  # noqa: BLE001 - one failed update mustn't stop the rest
                logging.getLogger("collector").debug("UI update failed", exc_info=True)
        try:
            self.root.after(100, self.pump)
        except tk.TclError:  # window closed
            pass

    def post(self, func: Callable[..., Any], *args) -> None:
        """Run ``func(*args)`` on the UI thread, don't wait."""
        if threading.get_ident() == self._main:
            func(*args)
        else:
            self._queue.put(lambda: func(*args))

    def call(self, func: Callable[..., Any], *args) -> Any:
        """Run ``func(*args)`` on the UI thread and return its result."""
        if threading.get_ident() == self._main:
            return func(*args)
        done = threading.Event()
        box: dict = {}

        def run() -> None:
            try:
                box["value"] = func(*args)
            except BaseException as exc:  # noqa: BLE001 - re-raised in the worker
                box["error"] = exc
            finally:
                done.set()

        self._queue.put(run)
        done.wait()
        if "error" in box:
            raise box["error"]
        return box.get("value")


def run_in_thread(target: Callable[[], None], name: str = "collector") -> threading.Thread:
    thread = threading.Thread(target=target, name=name, daemon=True)
    thread.start()
    return thread
