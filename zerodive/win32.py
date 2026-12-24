"""Thin Win32 layer. Every coordinate in ZeroDive is a physical pixel on the virtual desktop."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import os
import time
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

# Must run before any window or capture call, or Windows hands us scaled coordinates.
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2

for _name, _args, _res in [
    ("GetForegroundWindow", [], w.HWND),
    ("SetForegroundWindow", [w.HWND], w.BOOL),
    ("BringWindowToTop", [w.HWND], w.BOOL),
    ("IsWindow", [w.HWND], w.BOOL),
    ("IsWindowVisible", [w.HWND], w.BOOL),
    ("IsIconic", [w.HWND], w.BOOL),
    ("ShowWindow", [w.HWND, ctypes.c_int], w.BOOL),
    ("GetWindowRect", [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL),
    ("GetWindowTextW", [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
    ("GetClassNameW", [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
    ("GetWindowThreadProcessId", [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
    ("GetAncestor", [w.HWND, w.UINT], w.HWND),
    ("WindowFromPoint", [w.POINT], w.HWND),
    ("PostMessageW", [w.HWND, w.UINT, w.WPARAM, w.LPARAM], w.BOOL),
    ("AttachThreadInput", [w.DWORD, w.DWORD, w.BOOL], w.BOOL),
    ("GetAsyncKeyState", [ctypes.c_int], ctypes.c_short),
    ("MessageBoxW", [w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT], ctypes.c_int),
    ("IsHungAppWindow", [w.HWND], w.BOOL),
]:
    _f = getattr(user32, _name)
    _f.argtypes, _f.restype = _args, _res
dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.OpenProcess.restype = w.HANDLE
kernel32.CloseHandle.argtypes = [w.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
kernel32.GetCurrentProcess.restype = w.HANDLE
advapi32.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
advapi32.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]

_ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = [_ENUM, w.LPARAM]

Rect = tuple[int, int, int, int]  # left, top, right, bottom


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    cls: str
    pid: int
    exe: str
    rect: Rect


def title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def pid_of(hwnd: int) -> int:
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def exe_of(pid: int) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value) if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def frame_rect(hwnd: int) -> Rect:
    """The visible frame. GetWindowRect includes invisible borders, which breaks maximized windows."""
    r = w.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _cloaked(hwnd: int) -> bool:
    v = w.DWORD()
    dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), 4)
    return bool(v.value)


def describe(hwnd: int) -> Window:
    pid = pid_of(hwnd)
    return Window(hwnd, title(hwnd), class_name(hwnd), pid, exe_of(pid), frame_rect(hwnd))


OWN_PIDS: set[int] = {os.getpid()}  # ZeroDive's own windows are never something to work on


def windows(titled_only: bool = True, minimized: bool = False) -> list[Window]:
    """Visible top-level windows, front to back. With minimized=True, also the ones on the taskbar only."""
    found: list[int] = []

    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and (minimized or not user32.IsIconic(hwnd)) and not _cloaked(hwnd) \
                and pid_of(hwnd) not in OWN_PIDS:
            found.append(hwnd)
        return True

    user32.EnumWindows(_ENUM(visit), 0)
    out = []
    for hwnd in found:
        l, t, r, b = frame_rect(hwnd)
        if r - l < 2 or b - t < 2 or (titled_only and not title(hwnd)):
            continue
        out.append(describe(hwnd))
    return out


def above(hwnd: int) -> list[int]:
    """Visible windows in front of this one, front to back."""
    found: list[int] = []

    def visit(other, _):
        if other == hwnd:
            return False  # stop: everything after this is behind
        if user32.IsWindowVisible(other) and not user32.IsIconic(other) and not _cloaked(other) and pid_of(other) not in OWN_PIDS:
            l, t, r, b = frame_rect(other)
            if r - l > 2 and b - t > 2:
                found.append(other)
        return True

    user32.EnumWindows(_ENUM(visit), 0)
    return found


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


class _GUIINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("flags", w.DWORD), ("active", w.HWND), ("focus", w.HWND), ("capture", w.HWND),
                ("menu", w.HWND), ("move", w.HWND), ("caret", w.HWND), ("rect", w.RECT)]


def focused_box() -> int:
    """The child window that receives keystrokes in the window in front."""
    info = _GUIINFO(cbSize=ctypes.sizeof(_GUIINFO))
    return (info.focus or 0) if user32.GetGUIThreadInfo(0, ctypes.byref(info)) else 0


def browser() -> str:
    """The program that opens web links. Skips a default browser that has been uninstalled."""
    import winreg
    shlwapi = ctypes.WinDLL("shlwapi")
    for kind in ("https", ".html"):
        size, path = w.DWORD(1024), ctypes.create_unicode_buffer(1024)
        if shlwapi.AssocQueryStringW(0, 2, kind, None, path, ctypes.byref(size)) == 0:
            if os.path.exists(path.value) and os.path.basename(path.value).lower() != "openwith.exe":
                return path.value
    for name in ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"):
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(hive, "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + name).strip('"')
            except OSError:
                continue
            if os.path.exists(path):
                return path
    return ""


class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", w.UINT), ("time", w.DWORD)]


def last_input() -> int:
    """When the mouse or keyboard was last used, by anyone, in Windows' own milliseconds."""
    info = _LASTINPUT(cbSize=ctypes.sizeof(_LASTINPUT))
    user32.GetLastInputInfo(ctypes.byref(info))
    return info.time


def idle_seconds() -> float:
    """How long since anyone touched the mouse or keyboard."""
    return ((kernel32.GetTickCount() - last_input()) & 0xFFFFFFFF) / 1000


def same_scale(hwnd: int) -> bool:
    """False for an old program that Windows enlarges: it answers in its own, smaller pixels."""
    return user32.GetDpiForWindow(w.HWND(hwnd)) == user32.GetDpiForWindow(w.HWND(user32.FindWindowW("Shell_TrayWnd", None)))


def hit_test(hwnd: int, x: int, y: int) -> int:
    """Which part of its frame the window says is there: 8 minimize, 9 maximize, 20 close."""
    out = ctypes.c_size_t()
    user32.SendMessageTimeoutW(w.HWND(hwnd), 0x0084, 0, w.LPARAM((y & 0xFFFF) << 16 | x & 0xFFFF), 2, 200, ctypes.byref(out))
    return out.value


def root_at(x: int, y: int) -> int:
    hwnd = user32.WindowFromPoint(w.POINT(x, y))
    return (user32.GetAncestor(hwnd, 2) or hwnd) if hwnd else 0


def activate(hwnd: int, timeout: float = 1.0) -> bool:
    """Bring a window to the front and confirm that Windows really did it."""
    if not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    end = time.perf_counter() + timeout
    attempt = 0
    while time.perf_counter() < end:
        if foreground() == hwnd:
            return True
        # Windows lets the program behind the latest input change the front window. A zero-length mouse move counts.
        user32.mouse_event(0x0001, 0, 0, 0, 0)
        if attempt % 2 == 0:
            user32.SetForegroundWindow(hwnd)
        else:
            # Windows refuses background processes; borrow the front thread's input queue.
            me = kernel32.GetCurrentThreadId()
            other = user32.GetWindowThreadProcessId(foreground(), None)
            user32.AttachThreadInput(me, other, True)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.AttachThreadInput(me, other, False)
        attempt += 1
        time.sleep(0.05)
    return foreground() == hwnd


def _elevated(process) -> bool | None:
    token = w.HANDLE()
    if not advapi32.OpenProcessToken(process, 0x0008, ctypes.byref(token)):
        return None
    try:
        value, size = w.DWORD(), w.DWORD()
        advapi32.GetTokenInformation(token, 20, ctypes.byref(value), 4, ctypes.byref(size))
        return bool(value.value)
    finally:
        kernel32.CloseHandle(token)


def self_elevated() -> bool:
    return bool(_elevated(kernel32.GetCurrentProcess()))


def blocks_input(hwnd: int) -> bool:
    """True when the window runs as administrator and we don't: Windows silently drops our input."""
    if self_elevated():
        return False
    handle = kernel32.OpenProcess(0x1000, False, pid_of(hwnd))
    if not handle:
        return False
    try:
        # Being refused the token of a normal desktop app also means it is more privileged.
        return _elevated(handle) is not False
    finally:
        kernel32.CloseHandle(handle)


class _MONITOR(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("full", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


def monitor_rect(x: int, y: int) -> Rect:
    """The usable part (without the taskbar) of the display at this point."""
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    info = _MONITOR(cbSize=ctypes.sizeof(_MONITOR))
    user32.GetMonitorInfoW(ctypes.c_void_p(user32.MonitorFromPoint(w.POINT(x, y), 2)), ctypes.byref(info))
    return info.work.left, info.work.top, info.work.right, info.work.bottom


def virtual_screen() -> Rect:
    g = user32.GetSystemMetrics
    return g(76), g(77), g(78), g(79)  # x, y, width, height


def cursor() -> tuple[int, int]:
    p = w.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def ask_user(text: str, heading: str = "ZeroDive") -> bool:
    """Yes/No box above every window. ZeroDive sends no input while it is open."""
    return user32.MessageBoxW(None, text, heading, 0x4 | 0x30 | 0x40000 | 0x10000 | 0x100) == 6


# Kernel anti-cheats may treat input tools as cheats, so ZeroDive never runs beside these games.
ANTI_CHEAT = {
    "valorant.exe", "valorant-win64-shipping.exe", "leagueclient.exe", "league of legends.exe",
    "easyanticheat.exe", "easyanticheat_eos.exe", "beservice.exe", "beservice_x64.exe",
    "faceitclient.exe", "faceitservice.exe",
}


def running_games() -> list[str]:
    ids = (w.DWORD * 4096)()
    used = w.DWORD()
    kernel32.K32EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used))
    names = {exe_of(p).lower() for p in ids[: used.value // 4] if p}
    return sorted(names & ANTI_CHEAT)


def desktop_folder() -> str:
    """The user's desktop, also when OneDrive has moved it."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            return os.path.expandvars(winreg.QueryValueEx(key, "Desktop")[0])
    except OSError:
        return os.path.expanduser(r"~\Desktop")
