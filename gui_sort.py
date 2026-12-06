"""Column sorting: a heading click cycles ascending, descending, original order.

Numbers compare as numbers, versions part by part (1.10 after 1.9), text
ignoring case; empty values and placeholders go last.
"""
from __future__ import annotations

import itertools
import re
from tkinter import ttk
from typing import Callable, Dict, List, Optional, Sequence

ARROWS = {"asc": " ▲", "desc": " ▼"}
_PLACEHOLDERS = {"", "-", "...", "?", "n/a"}
_INTEGER_RE = re.compile(r"^-?\d+$")
_VERSION_RE = re.compile(r"^\d+(\.\d+)+$")
_DECIMAL_RE = re.compile(r"^-?\d+(?:[.,]\d+)?$")


def sort_key(value, decimal: bool = False) -> tuple:
    """(group, value): numbers first, then text, placeholders last. A dotted
    value is a version (1.10 after 1.9) unless the column holds decimal
    numbers (size, price: ``decimal``)."""
    text = str(value).strip()
    if text.lower() in _PLACEHOLDERS:
        return (3, ())
    if _INTEGER_RE.match(text):
        return (0, (float(text),))
    if decimal and _DECIMAL_RE.match(text):
        return (0, (float(text.replace(",", ".")),))
    if _VERSION_RE.match(text):
        return (0, tuple(float(part) for part in text.split(".")))
    return (1, (text.casefold(),))


class TreeSorter:
    def __init__(self, tree: ttk.Treeview, columns: Optional[Sequence[str]] = None,
                 decimal: Sequence[str] = ()) -> None:
        self.tree = tree
        self.columns = list(columns or tree["columns"])
        self.decimal = set(decimal)  # columns of decimal numbers (not versions)
        self.titles: Dict[str, str] = {c: str(tree.heading(c, "text")) for c in self.columns}
        self.column: Optional[str] = None
        self.direction: Optional[str] = None  # "asc" / "desc" / None (default order)
        self._seq: Dict[str, int] = {}
        self._counter = itertools.count()
        self._resort_pending = False
        # Rows for which this returns False are hidden (detached), not deleted.
        self.filter: Optional[Callable[[str], bool]] = None
        for item in tree.get_children(""):
            self._seq[item] = next(self._counter)
        for column in self.columns:
            tree.heading(column, command=lambda c=column: self.cycle(c))
        # Track the order rows arrive in (the "default" order).
        self._insert = tree.insert
        self._delete = tree.delete
        tree.insert = self._tracked_insert
        tree.delete = self._tracked_delete

    # -- tracking ------------------------------------------------------------

    def _tracked_insert(self, parent, index, iid=None, **kw):
        item = self._insert(parent, index, iid=iid, **kw)
        if parent == "":
            self._seq[item] = next(self._counter)
            if self.direction or self.filter:  # keep the view sorted / filtered
                self._schedule_resort()
        return item

    def _tracked_delete(self, *items):
        self._delete(*items)
        for item in items:
            self._seq.pop(item, None)

    def _schedule_resort(self) -> None:
        if not self._resort_pending:
            self._resort_pending = True
            self.tree.after_idle(self._resort)

    def refresh(self) -> None:
        """Values changed (e.g. counts loaded): re-sort / re-filter."""
        if self.direction or self.filter:
            self._schedule_resort()

    def set_filter(self, predicate: Optional[Callable[[str], bool]]) -> None:
        self.filter = predicate
        self.apply()

    def visible(self) -> List[str]:
        return list(self.tree.get_children(""))

    def _resort(self) -> None:
        self._resort_pending = False
        self.apply()

    # -- sorting -------------------------------------------------------------

    def cycle(self, column: str) -> None:
        """Heading click: asc -> desc -> default (a new column starts at asc)."""
        if column != self.column or self.direction is None:
            self.column, self.direction = column, "asc"
        elif self.direction == "asc":
            self.direction = "desc"
        else:
            self.column, self.direction = None, None
        self.apply()

    def set(self, column: Optional[str], direction: Optional[str]) -> None:
        self.column, self.direction = (column, direction) if direction else (None, None)
        self.apply()

    def default_order(self) -> List[str]:
        """Every row, hidden ones too, in the order they arrived (or were moved to)."""
        items = [item for item in self._seq if self.tree.exists(item)]
        items += [item for item in self.tree.get_children("") if item not in self._seq]
        return sorted(items, key=lambda item: self._seq.get(item, 1 << 62))

    def apply(self) -> None:
        items = self.default_order()
        if self.column and self.direction:
            decimal = self.column in self.decimal

            def key(item):
                return sort_key(self.tree.set(item, self.column), decimal)
            filled = [i for i in items if key(i)[0] != 3]
            empty = [i for i in items if key(i)[0] == 3]
            # Stable: equal values keep the default order.
            items = sorted(filled, key=key, reverse=self.direction == "desc") + empty
        if self.filter is not None:
            hidden = [item for item in items if not self.filter(item)]
            if hidden:
                self.tree.detach(*hidden)
            items = [item for item in items if item not in set(hidden)]
        for index, item in enumerate(items):
            self.tree.move(item, "", index)
        for column in self.columns:
            arrow = ARROWS.get(self.direction or "", "") if column == self.column else ""
            self.tree.heading(column, text=self.titles[column] + arrow)

    # -- manual order (apps list) ----------------------------------------------

    def move(self, items: Sequence[str], delta: int) -> None:
        """Move rows up (delta < 0) or down in the default order; a sorted view
        goes back to the default order first."""
        if self.direction:
            self.set(None, None)
        order = self.default_order()
        chosen = [i for i in order if i in set(items)]
        if not chosen:
            return
        positions = sorted(order.index(i) for i in chosen)
        if (delta < 0 and positions[0] == 0) or (delta > 0 and positions[-1] == len(order) - 1):
            return  # already at the edge
        for item in (chosen if delta < 0 else reversed(chosen)):
            index = order.index(item)
            target = index + (-1 if delta < 0 else 1)
            order[index], order[target] = order[target], order[index]
        for item in order:
            self._seq[item] = next(self._counter)
        self.apply()
        self.tree.see(chosen[0] if delta < 0 else chosen[-1])
