"""Reads the controls of a program through AT-SPI, the accessibility interface of Linux, in a process of its own like the Windows reader in eyes.py."""
from __future__ import annotations

import time

ROLES = {
    "button": "button", "push button": "button", "toggle button": "button", "push button menu": "button", "check box": "checkbox", "switch": "checkbox",
    "radio button": "radio", "combo box": "combobox", "entry": "edit", "password text": "edit", "text": "edit", "spin button": "spinner",
    "document web": "document", "document text": "document", "document frame": "document", "terminal": "document", "link": "link",
    "image": "image", "icon": "image", "label": "text", "static": "text", "heading": "text", "paragraph": "text", "caption": "text", "status bar": "text",
    "menu item": "menuitem", "menu": "menuitem", "check menu item": "menuitem", "radio menu item": "menuitem", "slider": "slider",
    "list item": "listitem", "list": "list", "list box": "list", "tree item": "treeitem", "tree": "tree", "table": "table", "tree table": "table",
    "table cell": "cell", "table row": "listitem", "column header": "header", "table column header": "header", "row header": "header",
    "page tab": "tab", "page tab list": "tabs", "panel": "group", "grouping": "group", "section": "group", "progress bar": "progress", "level bar": "progress",
}
NAMED_BY_TEXT = {"button", "link", "listitem", "treeitem", "cell", "menuitem", "tab", "checkbox", "radio"}      # often only a text inside says what they are
HOLDS_TEXT = {"edit", "document", "text", "spinner", "combobox"}
SILENT = {"group", "list", "table", "tree", "tabs", "document"}      # for these a long text inside is not their name


def control(kind: str, name: str, about: str, text: str, states: set[str], number: tuple | None = None, auto_id: str = "") -> dict | None:
    """What ZeroDive says about one element. `number`: where a slider or a bar stands, and its lowest and highest."""
    role = ROLES.get(kind, "")
    if not role:
        return None
    if kind == "text" and "editable" not in states:
        role = "text" if "multi-line" not in states else "document"
    elif role == "edit" and "multi-line" in states and kind != "password text":
        role = "document"
    name, value, state = " ".join((name or "").split()), text or "", []
    if role == "checkbox" or kind in ("toggle button", "check menu item"):
        state.append("mixed" if "indeterminate" in states else "on" if states & {"checked", "pressed"} else "off")
    elif role == "radio" and "checked" in states:
        state.append("selected")
    if "selected" in states and "selected" not in state and role not in ("text", "group"):
        state.append("selected")
    if "expandable" in states and role in ("combobox", "menuitem", "treeitem", "button"):
        state.append("expanded" if "expanded" in states else "collapsed")
    if role == "text":
        name, value = name or " ".join(value.split()), ""
    elif kind == "password text":
        value = "(password)"
    elif role == "progress" and number:
        at, low, high = number
        value = f"{100 * (at - low) / (high - low):.0f}%" if high > low else ""
    elif role in ("slider", "spinner") and number and not value:
        value = f"{number[0]:g}"
    elif role not in HOLDS_TEXT:
        value = ""
    return dict(role=role, name=(name or " ".join((about or "").split()))[:500], value=value[:20000], state=" ".join(state),
                enabled=bool(states & {"enabled", "sensitive"}), auto_id=auto_id)


def reader(conn) -> None:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, GLib

    from . import linux
    Atspi.init()
    Atspi.set_timeout(400, 4000)             # milliseconds for one answer; longer while a program starts
    names = {getattr(Atspi.StateType, n): n.lower().replace("_", "-") for n in dir(Atspi.StateType) if n.isupper()}
    conn.send("ready")

    def quiet(ask, default=None):
        try:
            got = ask()
        except GLib.Error:                   # the element went away, or its program does not answer
            return default
        return default if got is None else got

    def kids(element):
        for n in range(quiet(element.get_child_count, 0)):
            if (kid := quiet(lambda: element.get_child_at_index(n))) is not None:
                yield kid

    def program(pid: int):
        return next((a for a in kids(Atspi.get_desktop(0)) if quiet(a.get_process_id, 0) == pid), None)

    def window(hwnd: int):
        """The element of a window: by its title, then by its size. AT-SPI knows no window numbers."""
        app = program(linux.pid_of(hwnd))
        if app is None:
            return None
        found, title, (l, t, r, b) = list(kids(app)), (linux._one(hwnd) or {}).get("title", ""), linux.frame_rect(hwnd)
        same = [w for w in found if quiet(w.get_name, "") == title] or found

        def off(w):
            e = quiet(lambda: w.get_extents(Atspi.CoordType.WINDOW))
            active = quiet(lambda: w.get_state_set().contains(Atspi.StateType.ACTIVE), False)
            return (abs(e.width - (r - l)) + abs(e.height - (b - t)) if e else 1 << 30), not active
        return min(same, key=off, default=None)

    def text_of(element) -> str:
        if not quiet(element.is_text, False):
            return ""
        text = quiet(lambda: Atspi.Text.get_text(element, 0, min(Atspi.Text.get_character_count(element), 20000)), "")
        return text if not text or text.strip("\ufffc ") else chosen(element)

    def chosen(element) -> str:
        """Chrome gives only a placeholder as the text of a list that is closed. The entry that is chosen has the words."""
        for e in (element, *list(kids(element))[:3]):
            picked = quiet(lambda: Atspi.Selection.get_selected_child(e, 0) if Atspi.Selection.get_n_selected_children(e) == 1 else None) if quiet(e.is_selection, False) else None
            if picked and (name := quiet(picked.get_name, "")):
                return name
        return ""

    def number_of(element):
        if not quiet(element.is_value, False):
            return None
        return quiet(lambda: (Atspi.Value.get_current_value(element), Atspi.Value.get_minimum_value(element), Atspi.Value.get_maximum_value(element)))

    def walk(root, hwnd: int, limit: int, out: list, end: float, whole: bool = False) -> bool:
        """True when there was more than could be read. `whole`: also what is scrolled out of sight."""
        if hwnd < 0:
            dx = dy = 0                      # the Shell counts from the corner of the screen
            area = None
        else:
            area = linux.frame_rect(hwnd)
            dx, dy = corner(root, hwnd)
        stack, seen = [(root, None)], 0
        while stack:
            element, unnamed = stack.pop()
            seen += 1
            if seen > limit or time.perf_counter() > end:
                return True
            held = quiet(element.get_state_set)
            if held is None:
                if seen == 1:
                    raise RuntimeError("the program did not answer")
                continue
            states = {names[s] for s in held.get_states() if s in names}
            if seen > 1 and ("visible" if whole else "showing") not in states:
                continue                     # on another tab, in a closed menu or scrolled away, and what is in it too
            kind = quiet(element.get_role_name, "")
            e = quiet(lambda: element.get_extents(Atspi.CoordType.WINDOW))
            rect = (e.x + dx, e.y + dy, e.x + dx + e.width, e.y + dy + e.height) if e and e.width > 1 and e.height > 1 else None
            if rect and area and not whole and (rect[2] <= area[0] or rect[0] >= area[2] or rect[3] <= area[1] or rect[1] >= area[3]):
                continue
            if kind == "scroll pane" and rect and not whole:
                out.append(dict(role="pane", rect=rect, hwnd=hwnd, ways="vh", down=None, across=None))
            role = ROLES.get(kind, "")
            item = None
            if role and rect:
                item = control(kind, quiet(element.get_name, ""), quiet(element.get_description, ""), text_of(element) if role in HOLDS_TEXT and kind != "password text" else "",
                               states, number_of(element) if role in ("slider", "spinner", "progress") else None, quiet(element.get_accessible_id, ""))
            if item:
                if item["role"] == "text" and item["name"] and unnamed and len(unnamed["name"]) < 100:
                    unnamed["name"] = f'{unnamed["name"]} {item["name"]}'.strip()
                item.update(rect=rect, key=(hash(element),), hwnd=hwnd, focused="focused" in states)
                if item["name"] or item["value"] or item["role"] not in SILENT:
                    out.append(item)
                if not item["name"] and item["role"] in NAMED_BY_TEXT:
                    unnamed = item
            stack.extend((k, unnamed) for k in reversed(list(kids(element))))
        return False

    def corner(root, hwnd: int) -> tuple[int, int]:
        """What to add to the places that a program gives. Some count from the edge of the window, others from that of its shadow."""
        paper, frame = linux.paper_rect(hwnd), linux.frame_rect(hwnd)
        e = quiet(lambda: root.get_extents(Atspi.CoordType.WINDOW))
        if e and abs(e.width - (frame[2] - frame[0])) <= 2 and abs(e.height - (frame[3] - frame[1])) <= 2:
            return frame[0] - e.x, frame[1] - e.y
        return paper[0], paper[1]

    while True:
        try:
            token, hwnds, limit, patience = conn.recv()
        except (EOFError, OSError):
            return
        out: list = []
        truncated, ok, end = False, True, time.perf_counter() + patience * 0.8
        for i, hwnd in enumerate(hwnds):
            try:
                root = program(-hwnd) if hwnd < 0 else window(hwnd)
                if root is None:
                    raise RuntimeError("no such window")
                truncated |= walk(root, hwnd, abs(limit), out, end, limit < 0)
            except Exception:  # noqa: BLE001 - a program that is closing, or frozen
                ok = ok and i > 0            # only the main window failing makes the scene unreadable
        conn.send((token, out, truncated, ok))
