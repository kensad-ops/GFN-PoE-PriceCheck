"""Windows, through the Win32 API (ctypes; nothing to install).

- Windows: EnumWindows. A window's "class" (what the class patterns match) is
  its program's file name without ".exe", e.g. "GeForceNOW" or
  "Exiled Exchange 2"; the Win32 class name is kept in native["win32_class"].
- Keys: SendInput with virtual-key codes and scan codes, after bringing the
  target window to the front. Modifiers are real key presses.
- Hotkeys: RegisterHotKey, in a thread of the tray process; the tray runs the
  action itself (hotkeys_external = False). A hotkey takes its key away from
  every app while registered, so when the game isn't focused the key is
  passed on: unregistered for a moment, re-sent, registered again.
- Clipboard: OpenClipboard / SetClipboardData (CF_UNICODETEXT).
- Renaming the game window: WM_SETTEXT, which works across processes. The
  trade tools' overlay library matches the exact title and watches for title
  changes, like on Linux.
- Hiding the trade tool: ShowWindow / SetWindowPos (experimental).
- Autostart: HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run.
- Processes: Toolhelp snapshots; stopping with taskkill.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes as wt
from pathlib import Path

from .. import keys
from ..config import UserError
from ..logs import log
from .base import Platform, Window

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:
    dwmapi = None

ULONG_PTR = wt.WPARAM
LRESULT = wt.LPARAM


def _proto(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


# --------------------------------------------------------------------------- Win32 declarations

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ULONG_PTR), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD),
                ("szExeFile", wt.WCHAR * 260)]


EnumWindows = _proto(user32, "EnumWindows", wt.BOOL, WNDENUMPROC, wt.LPARAM)
IsWindowVisible = _proto(user32, "IsWindowVisible", wt.BOOL, wt.HWND)
IsWindow = _proto(user32, "IsWindow", wt.BOOL, wt.HWND)
IsIconic = _proto(user32, "IsIconic", wt.BOOL, wt.HWND)
GetWindowTextLengthW = _proto(user32, "GetWindowTextLengthW", ctypes.c_int, wt.HWND)
GetWindowTextW = _proto(user32, "GetWindowTextW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
GetClassNameW = _proto(user32, "GetClassNameW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
GetWindowThreadProcessId = _proto(user32, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))
GetForegroundWindow = _proto(user32, "GetForegroundWindow", wt.HWND)
SetForegroundWindow = _proto(user32, "SetForegroundWindow", wt.BOOL, wt.HWND)
BringWindowToTop = _proto(user32, "BringWindowToTop", wt.BOOL, wt.HWND)
ShowWindow = _proto(user32, "ShowWindow", wt.BOOL, wt.HWND, ctypes.c_int)
GetWindowRect = _proto(user32, "GetWindowRect", wt.BOOL, wt.HWND, ctypes.POINTER(RECT))
SetWindowPos = _proto(user32, "SetWindowPos", wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                      ctypes.c_int, ctypes.c_int, wt.UINT)
AttachThreadInput = _proto(user32, "AttachThreadInput", wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
SendMessageTimeoutW = _proto(user32, "SendMessageTimeoutW", LRESULT, wt.HWND, wt.UINT, wt.WPARAM,
                             wt.LPCWSTR, wt.UINT, wt.UINT, ctypes.POINTER(ULONG_PTR))
GetCursorPos = _proto(user32, "GetCursorPos", wt.BOOL, ctypes.POINTER(wt.POINT))
SetCursorPos = _proto(user32, "SetCursorPos", wt.BOOL, ctypes.c_int, ctypes.c_int)
SendInput = _proto(user32, "SendInput", wt.UINT, wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
MapVirtualKeyW = _proto(user32, "MapVirtualKeyW", wt.UINT, wt.UINT, wt.UINT)
RegisterHotKey = _proto(user32, "RegisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int, wt.UINT, wt.UINT)
UnregisterHotKey = _proto(user32, "UnregisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int)
GetMessageW = _proto(user32, "GetMessageW", wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
PeekMessageW = _proto(user32, "PeekMessageW", wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT)
PostThreadMessageW = _proto(user32, "PostThreadMessageW", wt.BOOL, wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
CreateWindowExW = _proto(user32, "CreateWindowExW", wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                         ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU,
                         wt.HINSTANCE, wt.LPVOID)
DestroyWindow = _proto(user32, "DestroyWindow", wt.BOOL, wt.HWND)
OpenClipboard = _proto(user32, "OpenClipboard", wt.BOOL, wt.HWND)
CloseClipboard = _proto(user32, "CloseClipboard", wt.BOOL)
EmptyClipboard = _proto(user32, "EmptyClipboard", wt.BOOL)
SetClipboardData = _proto(user32, "SetClipboardData", wt.HANDLE, wt.UINT, wt.HANDLE)
GetClipboardData = _proto(user32, "GetClipboardData", wt.HANDLE, wt.UINT)

GetCurrentThreadId = _proto(kernel32, "GetCurrentThreadId", wt.DWORD)
GlobalAlloc = _proto(kernel32, "GlobalAlloc", wt.HGLOBAL, wt.UINT, ctypes.c_size_t)
GlobalLock = _proto(kernel32, "GlobalLock", wt.LPVOID, wt.HGLOBAL)
GlobalUnlock = _proto(kernel32, "GlobalUnlock", wt.BOOL, wt.HGLOBAL)
GlobalFree = _proto(kernel32, "GlobalFree", wt.HGLOBAL, wt.HGLOBAL)
OpenProcess = _proto(kernel32, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
CloseHandle = _proto(kernel32, "CloseHandle", wt.BOOL, wt.HANDLE)
QueryFullProcessImageNameW = _proto(kernel32, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD,
                                    wt.LPWSTR, ctypes.POINTER(wt.DWORD))
CreateToolhelp32Snapshot = _proto(kernel32, "CreateToolhelp32Snapshot", wt.HANDLE, wt.DWORD, wt.DWORD)
Process32FirstW = _proto(kernel32, "Process32FirstW", wt.BOOL, wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
Process32NextW = _proto(kernel32, "Process32NextW", wt.BOOL, wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
if dwmapi is not None:
    DwmGetWindowAttribute = _proto(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD,
                                   wt.LPVOID, wt.DWORD)

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x1, 0x2
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x2, 0x4
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_QUIT, WM_HOTKEY, WM_SETTEXT, WM_APP = 0x0012, 0x0312, 0x000C, 0x8000
WM_PASS_KEY = WM_APP + 1
PM_NOREMOVE = 0
SMTO_ABORTIFHUNG = 0x2
SW_HIDE, SW_SHOWNOACTIVATE, SW_RESTORE = 0, 4, 9
SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x4, 0x10, 0x40
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x2
INVALID_HANDLE_VALUE = wt.HANDLE(-1).value
DWMWA_CLOAKED = 14
CREATE_NO_WINDOW = 0x08000000

# --------------------------------------------------------------------------- keys

# X11 keysym names (what key specs use) -> (virtual-key code, extended key?)
_VK: dict[str, tuple[int, bool]] = {
    "return": (0x0D, False), "enter": (0x0D, False), "kp_enter": (0x0D, True),
    "space": (0x20, False), "escape": (0x1B, False), "tab": (0x09, False), "backspace": (0x08, False),
    "delete": (0x2E, True), "insert": (0x2D, True), "home": (0x24, True), "end": (0x23, True),
    "prior": (0x21, True), "page_up": (0x21, True), "next": (0x22, True), "page_down": (0x22, True),
    "up": (0x26, True), "down": (0x28, True), "left": (0x25, True), "right": (0x27, True),
    "slash": (0xBF, False), "period": (0xBE, False), "comma": (0xBC, False), "apostrophe": (0xDE, False),
    "minus": (0xBD, False), "equal": (0xBB, False), "semicolon": (0xBA, False),
    "bracketleft": (0xDB, False), "bracketright": (0xDD, False), "backslash": (0xDC, False),
    "grave": (0xC0, False),
    "shift_l": (0xA0, False), "control_l": (0xA2, False), "alt_l": (0xA4, False), "super_l": (0x5B, True),
}
_VK.update({f"f{n}": (0x6F + n, False) for n in range(1, 25)})
_MOD_VK = {"SHIFT": "shift_l", "CTRL": "control_l", "ALT": "alt_l", "SUPER": "super_l"}
_MOD_FLAG = {"SHIFT": MOD_SHIFT, "CTRL": MOD_CONTROL, "ALT": MOD_ALT, "SUPER": MOD_WIN}


def _vk(key: str) -> tuple[int, bool]:
    if len(key) == 1 and key.isascii() and key.isalnum():
        return ord(key.upper()), False
    try:
        return _VK[key.lower()]
    except KeyError:
        raise UserError(f"Unknown key {key!r}.") from None


def _key_input(vk: int, extended: bool, up: bool) -> INPUT:
    flags = (KEYEVENTF_EXTENDEDKEY if extended else 0) | (KEYEVENTF_KEYUP if up else 0)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=MapVirtualKeyW(vk, 0), dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    if SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise UserError(f"Windows refused the key press (error {ctypes.get_last_error()}).")


def _press(spec: str, hold_ms: float) -> None:
    """Modifiers down one by one, the key down, hold, then everything up in reverse."""
    mods, key = keys.modifiers(spec)
    mod_keys = [_vk(_MOD_VK[m]) for m in mods]
    vk, ext = _vk(key)
    for m in mod_keys:
        _send(_key_input(*m, up=False))
    _send(_key_input(vk, ext, up=False))
    if hold_ms:
        time.sleep(hold_ms / 1000)  # let the remote game see the combination
    _send(_key_input(vk, ext, up=True))
    for m in reversed(mod_keys):
        _send(_key_input(*m, up=True))


def _hotkey_args(spec: str) -> tuple[int, int]:
    mods, key = keys.modifiers(spec)
    flags = MOD_NOREPEAT
    for m in mods:
        flags |= _MOD_FLAG[m]
    return flags, _vk(key)[0]


class HotkeyListener(threading.Thread):
    """Registers hotkeys and waits for them in its own message loop.

    RegisterHotKey ties hotkeys to the thread that registered them, so this
    thread also does the unregister / re-send / register dance for passing a
    key on (pass_key, called from other threads).
    """

    def __init__(self, bindings: dict[str, str], callback):
        super().__init__(name="hotkeys", daemon=True)
        self.bindings = bindings          # key spec -> action
        self.callback = callback          # callback(key, action), on this thread
        self.ids: dict[int, str] = {}
        self.failed: list[str] = []
        self.tid = 0
        self.ready = threading.Event()
        self._passed = threading.Event()

    def run(self) -> None:
        self.tid = GetCurrentThreadId()
        msg = wt.MSG()
        PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)  # create this thread's message queue
        for n, key in enumerate(self.bindings, start=1):
            try:
                flags, vk = _hotkey_args(key)
            except UserError as e:
                self.failed.append(f"{key} ({e})")
                continue
            if RegisterHotKey(None, n, flags, vk):
                self.ids[n] = key
            else:
                self.failed.append(f"{key} (taken by another program?)")
        self.ready.set()
        while GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in self.ids:
                key = self.ids[msg.wParam]
                try:
                    self.callback(key, self.bindings[key])
                except Exception:
                    log.exception("hotkeys: handler failed")
            elif msg.message == WM_PASS_KEY:
                n = msg.wParam
                key = self.ids.get(n)
                if key:
                    UnregisterHotKey(None, n)
                    try:
                        _press(key, 20)
                    except UserError as e:
                        log.warning("hotkeys: passing %s on failed: %s", key, e)
                    flags, vk = _hotkey_args(key)
                    if not RegisterHotKey(None, n, flags, vk):
                        log.warning("hotkeys: couldn't register %s again", key)
                self._passed.set()
        for n in self.ids:
            UnregisterHotKey(None, n)

    def pass_key(self, key: str) -> bool:
        n = next((i for i, k in self.ids.items() if k == key), None)
        if n is None or not self.tid:
            return False
        self._passed.clear()
        PostThreadMessageW(self.tid, WM_PASS_KEY, n, 0)
        self._passed.wait(2)
        return True

    def stop(self) -> None:
        if self.tid:
            PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
        self.join(2)


# --------------------------------------------------------------------------- windows

def _text(fn, hwnd, size: int | None = None) -> str:
    n = size or (GetWindowTextLengthW(hwnd) + 1)
    buf = ctypes.create_unicode_buffer(max(n, 2))
    fn(hwnd, buf, len(buf))
    return buf.value


def _exe_path(pid: int) -> str:
    h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        return buf.value if QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        CloseHandle(h)


def _cloaked(hwnd) -> bool:
    """Windows 10+ keeps some invisible app windows 'cloaked' but visible."""
    if dwmapi is None:
        return False
    val = wt.DWORD()
    return DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val)) == 0 and bool(val.value)


def _hwnd(win: Window) -> int:
    return win.native["hwnd"]


class WindowsPlatform(Platform):
    name = "windows"
    label = "Windows"
    os = "windows"
    hotkeys_external = False

    def __init__(self):
        self._hidden: set[int] = set()        # trade tool windows we hid, still listed
        self._exe_cache: dict[int, str] = {}  # pid -> exe path
        self._listener: HotkeyListener | None = None
        self._hotkey_callback = None
        self.notifier = None                   # set by the tray: notifier(message, urgency)

    # ----- windows

    def _window(self, hwnd: int) -> Window:
        pid = wt.DWORD()
        GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe = self._exe_cache.get(pid.value)
        if exe is None:
            exe = self._exe_cache[pid.value] = _exe_path(pid.value)
        stem = Path(exe).stem if exe else ""
        return Window(id=hex(hwnd), cls=stem, title=_text(GetWindowTextW, hwnd), native={
            "hwnd": hwnd, "pid": pid.value, "exe": exe, "win32_class": _text(GetClassNameW, hwnd, 256)})

    def windows(self) -> list[Window]:
        found: list[int] = []

        @WNDENUMPROC
        def collect(hwnd, _lparam):
            if hwnd in self._hidden or (IsWindowVisible(hwnd) and not _cloaked(hwnd)):
                found.append(hwnd)
            return True

        EnumWindows(collect, 0)
        self._hidden = {h for h in self._hidden if IsWindow(h)}
        return [self._window(h) for h in found]

    def active_window(self) -> Window | None:
        hwnd = GetForegroundWindow()
        return self._window(hwnd) if hwnd else None

    def find_window(self, patterns: dict) -> Window | None:
        # A program can have several matching windows: prefer a visible one.
        from .base import window_matches
        matches = [w for w in self.windows() if window_matches(w, patterns)]
        return next((w for w in matches if IsWindowVisible(_hwnd(w))), matches[0] if matches else None)

    def window_note(self, win: Window) -> str:
        return win.native.get("win32_class", "")[:24]

    def window_note_header(self) -> str:
        return "WIN32 CLASS"

    def _activate(self, hwnd: int) -> None:
        if GetForegroundWindow() == hwnd:
            return
        if IsIconic(hwnd):
            ShowWindow(hwnd, SW_RESTORE)
        if not SetForegroundWindow(hwnd):
            # Windows only lets the foreground program hand over focus; borrow
            # its input state for a moment.
            fg = GetForegroundWindow()
            fg_tid = GetWindowThreadProcessId(fg, None) if fg else 0
            me = GetCurrentThreadId()
            if fg_tid and fg_tid != me:
                AttachThreadInput(me, fg_tid, True)
                BringWindowToTop(hwnd)
                SetForegroundWindow(hwnd)
                AttachThreadInput(me, fg_tid, False)
        time.sleep(0.015)

    # ----- keyboard

    def send_key(self, spec: str, win: Window | None, hold_ms: float) -> None:
        if win is not None:
            self._activate(_hwnd(win))
        _press(spec, hold_ms)

    def pass_key(self, spec: str) -> None:
        if self._listener and self._listener.pass_key(spec):
            return
        _press(spec, 20)

    def holds_keyboard_focus(self, win: Window) -> bool:
        return GetForegroundWindow() == _hwnd(win)

    # ----- mouse

    def cursor_pos(self) -> tuple[int, int]:
        pt = wt.POINT()
        GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def move_cursor(self, x: int, y: int) -> None:
        SetCursorPos(int(x), int(y))

    def click_tool(self, cfg: dict) -> str:
        return "SendInput"

    def click(self, cfg: dict) -> None:
        down, up = INPUT(type=INPUT_MOUSE), INPUT(type=INPUT_MOUSE)
        down.u.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)
        up.u.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)
        _send(down)
        time.sleep(0.02)
        _send(up)

    # ----- clipboard

    def _open_clipboard(self):
        # An owner window: with none, SetClipboardData may fail.
        owner = CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
        for _ in range(50):  # the trade tool polls the clipboard and may hold it briefly
            if OpenClipboard(owner):
                return owner
            time.sleep(0.01)
        if owner:
            DestroyWindow(owner)
        raise UserError("The clipboard is busy (another program keeps it open).")

    def set_clipboard(self, text: str) -> None:
        data = text.encode("utf-16-le") + b"\0\0"
        owner = self._open_clipboard()
        try:
            EmptyClipboard()
            h = GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not h:
                raise UserError("Out of memory for the clipboard.")
            p = GlobalLock(h)
            ctypes.memmove(p, data, len(data))
            GlobalUnlock(h)
            if not SetClipboardData(CF_UNICODETEXT, h):
                GlobalFree(h)
                raise UserError(f"Couldn't set the clipboard (error {ctypes.get_last_error()}).")
        finally:
            CloseClipboard()
            if owner:
                DestroyWindow(owner)

    def read_clipboard(self) -> str:
        try:
            owner = self._open_clipboard()
        except UserError:
            return ""
        try:
            h = GetClipboardData(CF_UNICODETEXT)
            if not h:
                return ""
            p = GlobalLock(h)
            if not p:
                return ""
            try:
                return ctypes.wstring_at(p)
            finally:
                GlobalUnlock(h)
        finally:
            CloseClipboard()
            if owner:
                DestroyWindow(owner)

    # ----- renaming

    def can_rename(self, win: Window) -> bool:
        return True

    def rename_window(self, win: Window, title: str) -> None:
        result = ULONG_PTR()
        if not SendMessageTimeoutW(_hwnd(win), WM_SETTEXT, 0, title, SMTO_ABORTIFHUNG, 1000, ctypes.byref(result)):
            raise UserError(f"couldn't rename {win.title!r} (error {ctypes.get_last_error()})")

    # ----- hiding the trade tool (experimental on Windows)

    def is_hidden(self, win: Window) -> bool:
        return not IsWindowVisible(_hwnd(win))

    def hide_window(self, win: Window) -> None:
        ShowWindow(_hwnd(win), SW_HIDE)
        self._hidden.add(_hwnd(win))

    def show_window_over(self, win: Window, game: Window) -> None:
        r = RECT()
        GetWindowRect(_hwnd(game), ctypes.byref(r))
        SetWindowPos(_hwnd(win), None, r.left, r.top, r.right - r.left, r.bottom - r.top,
                     SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        ShowWindow(_hwnd(win), SW_SHOWNOACTIVATE)
        self._hidden.discard(_hwnd(win))

    # ----- hotkeys

    def start_hotkeys(self, cfg: dict, callback) -> list[str]:
        self.stop_hotkeys()
        self._hotkey_callback = callback
        self._listener = HotkeyListener(dict(cfg["hotkeys"]), callback)
        self._listener.start()
        self._listener.ready.wait(5)
        if self._listener.failed:
            log.warning("hotkeys: couldn't register %s", ", ".join(self._listener.failed))
        log.info("hotkeys: registered %s", ", ".join(self._listener.ids.values()) or "none")
        return list(self._listener.failed)

    def stop_hotkeys(self) -> None:
        if self._listener:
            self._listener.stop()
            self._listener = None

    def apply_hotkeys(self, cfg: dict, reload: bool = True) -> str:
        if self._hotkey_callback is None:
            return "Hotkeys are registered by the tray while it runs"
        failed = self.start_hotkeys(cfg, self._hotkey_callback)
        if failed:
            raise UserError("Couldn't register: " + ", ".join(failed))
        return "Hotkeys registered"

    # ----- operating system

    def notify(self, message: str, urgency: str = "normal", icon: Path | None = None) -> None:
        if self.notifier:
            self.notifier(message, urgency)

    def lock(self, path: Path):
        import msvcrt
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "w")
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            fh.close()
            return None
        return fh

    _RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    _RUN_NAME = "Exile Bridge"

    def autostart_enabled(self) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._RUN_KEY) as k:
                winreg.QueryValueEx(k, self._RUN_NAME)
            return True
        except OSError:
            return False

    def set_autostart(self, enabled: bool, command: list[str]) -> None:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self._RUN_KEY) as k:
            if enabled:
                winreg.SetValueEx(k, self._RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command))
            else:
                try:
                    winreg.DeleteValue(k, self._RUN_NAME)
                except OSError:
                    pass

    def _process_list(self) -> list[tuple[int, int, str]]:
        snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == INVALID_HANDLE_VALUE:
            return []
        out = []
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            ok = Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                out.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile))
                ok = Process32NextW(snap, ctypes.byref(entry))
        finally:
            CloseHandle(snap)
        return out

    def processes(self, exe: str) -> list[int]:
        procs = self._process_list()
        names = {pid: name.lower() for pid, _, name in procs}
        exe = exe.lower()
        # Electron's helper processes are children of the main one, with the same name.
        return [pid for pid, ppid, name in procs if name.lower() == exe and names.get(ppid) != exe]

    def terminate(self, pid: int, force: bool = False) -> None:
        cmd = ["taskkill", "/PID", str(pid), "/T"] + (["/F"] if force else [])
        subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW, check=False)

    def spawn_detached(self, cmd: list[str], log_file, cwd: Path) -> None:
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=flags, cwd=str(cwd), env=dict(os.environ))

    # ----- setup check

    def check_basics(self, cfg: dict, report) -> bool:
        report(True, f"running on Windows ({'packaged .exe' if getattr(sys, 'frozen', False) else 'Python'})")
        before = self.read_clipboard()
        try:
            self.set_clipboard("exile-bridge clipboard test")
            report(self.read_clipboard() == "exile-bridge clipboard test", "clipboard works",
                   "Another program may be holding the clipboard.")
        except UserError as e:
            report(False, str(e))
        finally:
            try:
                self.set_clipboard(before)
            except UserError:
                pass
        if not self._listener:
            from .. import paths
            probe = self.lock(paths.STATE_DIR / "tray.lock")
            if probe is None:  # held by the running tray, which has the hotkeys
                report(True, "hotkeys: handled by the running tray (its Check setup lists them)")
            else:
                probe.close()
                report(False, "hotkeys registered", "Hotkeys only work while the tray runs: start exile-bridge.exe.")
        elif self._listener.failed:
            report(False, "hotkeys registered", "Couldn't register: " + ", ".join(self._listener.failed))
        else:
            report(True, "hotkeys registered: " + ", ".join(self._listener.ids.values()))
        return True

    def extra_paths(self) -> list[tuple[str, Path]]:
        return [("autostart", Path("HKCU") / self._RUN_KEY / self._RUN_NAME)]
