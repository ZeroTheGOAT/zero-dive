"""Reads the controls of a Mac app through the accessibility interface, in a process of its own like the Windows reader in eyes.py."""
from __future__ import annotations

import time

ROLES = {
    "AXButton": "button", "AXMenuButton": "button", "AXDisclosureTriangle": "button", "AXColorWell": "button", "AXDockItem": "button",
    "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXPopUpButton": "combobox", "AXComboBox": "combobox",
    "AXTextField": "edit", "AXTextArea": "document", "AXWebArea": "document", "AXLink": "link", "AXImage": "image",
    "AXStaticText": "text", "AXHeading": "text", "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem", "AXSlider": "slider",
    "AXIncrementor": "spinner", "AXRow": "listitem", "AXCell": "cell", "AXList": "list", "AXTable": "table", "AXOutline": "tree",
    "AXTabGroup": "tabs", "AXGroup": "group", "AXMenu": "menu",
}
NAMED_BY_TEXT = {"button", "link", "listitem", "treeitem", "cell", "menuitem", "tab", "checkbox", "radio"}      # often only a text inside says what they are
READ = ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXFrame", "AXChildren", "AXEnabled", "AXSelected", "AXExpanded",
        "AXIdentifier", "AXHelp", "AXPlaceholderValue", "AXTitleUIElement", "AXDOMIdentifier", "AXURL")


def words(value) -> str:
    return " ".join(str(value).split()) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def control(get, parent: str, focused: bool, titled=lambda element: "") -> dict | None:
    """What ZeroDive says about one element. `get` gives its attributes; None when they are not known."""
    kind, sub = get("AXRole") or "", get("AXSubrole") or ""
    role = ROLES.get(kind, "")
    if not role:
        return None
    raw = get("AXValue")
    if isinstance(raw, bool):            # Safari says so of its tabs, others say 1 and 0
        raw = int(raw)
    value = raw if isinstance(raw, str) else words(raw)
    state = []
    if sub == "AXTabButton" or role == "radio" and parent == "AXTabGroup":
        role = "tab"
    elif sub == "AXOutlineRow":
        role = "treeitem"
    if role in ("checkbox", "radio", "tab"):
        on = {"0": "off", "1": "on", "2": "mixed"}.get(value, "")
        state += [on] if role == "checkbox" and on else ["selected"] if on == "on" else []
        value = ""
    if get("AXSelected") is True and "selected" not in state:
        state.append("selected")
    if get("AXExpanded") is not None and role in ("combobox", "menuitem", "treeitem", "button"):
        state.append("expanded" if get("AXExpanded") else "collapsed")
    name = words(get("AXTitle")) or words(get("AXDescription"))
    if role == "text":
        name, value = " ".join(value.split()) or name, ""
    if not name and get("AXTitleUIElement") is not None:
        name = titled(get("AXTitleUIElement"))
    name = name or words(get("AXPlaceholderValue")) or words(get("AXHelp"))
    if sub == "AXSecureTextField":
        value = "(password)"
    elif kind == "AXWebArea":
        value = str(get("AXURL") or "")
    elif role in ("group", "list", "table", "tree", "tabs", "menu", "image", "button", "link", "menuitem"):
        value = ""
    return dict(role=role, name=name[:500], value=value[:20000], state=" ".join(state), enabled=get("AXEnabled") is not False,
                focused=focused, auto_id=words(get("AXIdentifier")) or words(get("AXDOMIdentifier")))


def reader(conn) -> None:
    import ApplicationServices as AS
    import CoreFoundation as CF

    from . import mac
    conn.send("ready")
    awake: dict[int, tuple[float, float]] = {}      # when each app was first and last asked

    def read_all(element) -> dict:
        error, values = AS.AXUIElementCopyMultipleAttributeValues(element, READ, 0, None)
        if error or values is None:
            return {}
        out = {}
        for name, value in zip(READ, values):
            if value is None or type(value).__name__ == "NSNull":
                continue
            if CF.CFGetTypeID(value) == AS.AXValueGetTypeID():
                if AS.AXValueGetType(value) != AS.kAXValueCGRectType:
                    continue                 # an error, because the element does not have it
                value = AS.AXValueGetValue(value, AS.kAXValueCGRectType, None)[1]
            out[name] = value
        return out

    def titled(element) -> str:
        return words(mac.attribute(element, "AXValue")) or words(mac.attribute(element, "AXTitle"))

    def wake(pid: int) -> None:
        """Browsers and Electron apps list their controls only for somebody who asks for it."""
        now = time.perf_counter()
        first, last = awake.get(pid, (now, 0.0))
        # An app that is still starting loses the request, so ask again for a while. Not faster: Chrome waits 2 s after each one.
        if pid > 0 and (pid not in awake or now - first < 20 and now - last > 4):
            awake[pid] = first, now
            app = mac.app_element(pid)
            AS.AXUIElementSetAttributeValue(app, "AXManualAccessibility", True)
            if mac.class_name(-pid).startswith("Chrome"):
                AS.AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface", True)

    def walk(root, hwnd: int, limit: int, out: list, end: float, focus=None, deep: bool = True) -> bool:
        """True when there was more than could be read."""
        area = mac.frame_rect(hwnd) if hwnd > 0 else None
        stack, seen = [(root, "", None)], 0
        while stack:
            element, parent, unnamed = stack.pop()
            seen += 1
            if seen > limit or time.perf_counter() > end:
                return True
            got = read_all(element)
            if not got:
                if seen == 1:
                    raise RuntimeError("the app did not answer")
                continue
            frame, kind = got.get("AXFrame"), got.get("AXRole") or ""
            rect = mac._rect(frame.origin.x, frame.origin.y, frame.size.width, frame.size.height) if frame is not None else None
            empty = not rect or rect[2] - rect[0] < 2 or rect[3] - rect[1] < 2
            if not empty and area and (rect[2] <= area[0] or rect[0] >= area[2] or rect[3] <= area[1] or rect[1] >= area[3]):
                continue                     # scrolled out of sight, and what is in it too
            item = control(got.get, parent, focus is not None and element == focus, titled)
            if item and not empty:
                if item["role"] == "text" and item["name"] and unnamed and len(unnamed["name"]) < 100:
                    unnamed["name"] = f'{unnamed["name"]} {item["name"]}'.strip()
                item.update(rect=rect, key=(CF.CFHash(element),), hwnd=hwnd)
                out.append(item)
                if not item["name"] and item["role"] in NAMED_BY_TEXT:
                    unnamed = item
            kids = got.get("AXChildren") or ()
            if kind in ("AXTable", "AXOutline", "AXList") and len(kids) > 40:
                kids = mac.attribute(element, "AXVisibleRows") or mac.attribute(element, "AXVisibleChildren") or kids
            if deep or kind == "AXMenuBar":
                stack.extend((k, kind, unnamed) for k in reversed(kids))
        return False

    def menu_at(hwnd: int):
        """An open menu is a window without an element of its own. What is in the middle of it belongs to it."""
        l, t, r, b = mac.frame_rect(hwnd)
        error, element = AS.AXUIElementCopyElementAtPosition(mac.app_element(mac.pid_of(hwnd)), (l + r) / 2, min((t + b) / 2, t + 12), None)
        for _ in range(8):
            if error or element is None:
                return None
            if mac.attribute(element, "AXRole") == "AXMenu":
                return element
            element = mac.attribute(element, "AXParent")
        return None

    def menu_bar(pid: int, limit: int, out: list, end: float) -> None:
        bar = mac.attribute(mac.app_element(pid), "AXMenuBar")
        if bar is not None:
            before = len(out)
            walk(bar, -pid, limit, out, end, deep=False)
            out[before:] = [x for x in out[before:] if x["role"] == "menuitem"]

    while True:
        try:
            token, hwnds, limit, patience = conn.recv()
        except (EOFError, OSError):
            return
        out: list = []
        truncated, ok, end = False, True, time.perf_counter() + patience * 0.8
        for i, hwnd in enumerate(hwnds):
            pid = mac.pid_of(hwnd)
            try:
                wake(pid)
                focus = mac.attribute(mac.app_element(pid), "AXFocusedUIElement")
                if hwnd == mac.taskbar():
                    truncated |= walk(mac.element(hwnd), hwnd, limit, out, end)
                    continue
                if hwnd > 0:
                    root = mac.element(hwnd) if i == 0 else mac.element(hwnd) or menu_at(hwnd)
                    if root is None:
                        raise RuntimeError("no such window")
                    truncated |= walk(root, hwnd, limit, out, end, focus)
                if i == 0:
                    menu_bar(pid, limit, out, end + 0.1)
            except Exception:  # noqa: BLE001 - an app that is closing, or frozen
                ok = ok and i > 0            # only the main window failing makes the scene unreadable
        conn.send((token, out, truncated, ok))
