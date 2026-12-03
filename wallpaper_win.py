#!/usr/bin/env python3
"""Run an ASCII scene as a live desktop wallpaper on Windows 10 and 11 (WebView2).

wallpaper.py starts this on Windows. It takes the same options as on Linux, and two more:

    py wallpaper.py                     # the koi pond on every monitor
    py wallpaper.py --scene delta,koi   # one scene per monitor, numbered from the left
    py wallpaper.py --install           # start automatically at login (without a console)
    py wallpaper.py --uninstall         # don't
    py wallpaper.py --stop              # stop the one that is running

Each monitor gets a borderless WebView2 window showing index.html with a scene from scenes/, put
behind the desktop icons: in the WorkerW window that Explorer keeps there for animated wallpapers
(where Lively Wallpaper puts its own). The icons stay on top and clickable; since they take the
mouse, the pointer is relayed to the scene instead. One wallpaper runs at a time: starting
another replaces it.

The chat box in the middle of the primary monitor is two layers, as on Linux: the page draws the
frosted glass, and a see-through window above the desktop icons (but below every other window)
holds the controls (chat.html). Enter opens the prompt in Claude or ChatGPT in the default browser.

The Dynamic Island (?island=1, from the scene menu) gets what is playing from Windows' media
controls, the next events from Outlook or an iCal link (--calendar), and a box to type into for
Ask Claude (ask.html): see Island. Those need a few more packages, which the README lists.

Needs pywebview (py -m pip install pywebview) and the Microsoft Edge WebView2 Runtime, which comes
with Windows 11 and current Windows 10.
"""
import argparse
import asyncio
import base64
import ctypes
import json
import logging
import math
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import winreg
from collections import namedtuple
from ctypes import wintypes as w
from datetime import timedelta
from urllib.parse import quote, urlencode

from wallpaper_common import (
    CHAT_H, CHAT_W, CLOCK_THEMED, COVERAGE_MS, HERE, MENU_KEYS, NO_CHAT, POLL_MS, RECONCILE_MS,
    RELOWER_S, SCENES, Calendar, IcsCalendar, Layout, Page, Rect, add_options, calendar_link, covered, doors,
    eyes, install_flags, light_chat, load_settings, nvidia_gpu, page_query, px_per_mm, remembered,
    save_settings, scenes_for,
)

# WebView2's profile, and the log when there is no console (pythonw).
DATA = pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home() / "AppData/Local") / "ascii-koi"
RUN_KEY, RUN_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "ASCII Wallpaper"
# The wallpaper that is running holds LOCK; setting STOP asks it to stop.
LOCK, STOP = r"Local\ascii-wallpaper", r"Local\ascii-wallpaper-stop"
# What a window shows until its page loads.
BLANK = "<html><body style='margin:0;background:#020b10'></body></html>"
CLEAR = "<html><body style='margin:0;background:transparent'></body></html>"
# Run in every page before its own scripts: the page posts its news to window.wallpaperHost.
HOST_SCRIPT = "window.wallpaperHost = { postMessage: (message) => window.chrome.webview.postMessage(message) };"
WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"


# ------------------------------------------------------------------------------ Win32

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
dwmapi = ctypes.WinDLL("dwmapi")
shcore = ctypes.WinDLL("shcore")
ntdll = ctypes.WinDLL("ntdll")


def api(dll, name, restype, *argtypes):
    """dll's function `name` with its C signature (handles are 64-bit, so ctypes must know)."""
    function = getattr(dll, name)
    function.restype, function.argtypes = restype, argtypes
    return function


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD),
                ("szDevice", w.WCHAR * 32)]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("DeviceName", w.WCHAR * 32), ("DeviceString", w.WCHAR * 128),
                ("StateFlags", w.DWORD), ("DeviceID", w.WCHAR * 128), ("DeviceKey", w.WCHAR * 128)]


class DWM_BLURBEHIND(ctypes.Structure):
    _fields_ = [("dwFlags", w.DWORD), ("fEnable", w.BOOL), ("hRgnBlur", w.HRGN), ("fTransitionOnMaximized", w.BOOL)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", w.DWORD), ("dwMemoryLoad", w.DWORD)] + [
        (name, ctypes.c_ulonglong) for name in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                                "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                                "ullAvailExtendedVirtual")
    ]


class PROCESSOR_TIMES(ctypes.Structure):
    """SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION: one core's times, in 100 ns."""
    _fields_ = [("IdleTime", ctypes.c_longlong), ("KernelTime", ctypes.c_longlong), ("UserTime", ctypes.c_longlong),
                ("DpcTime", ctypes.c_longlong), ("InterruptTime", ctypes.c_longlong), ("InterruptCount", w.ULONG)]


class SYSTEMTIME(ctypes.Structure):
    _fields_ = [(name, w.WORD) for name in ("wYear", "wMonth", "wDayOfWeek", "wDay", "wHour", "wMinute",
                                            "wSecond", "wMilliseconds")]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _Union(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _Union)]


WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)
HANDLER_ROUTINE = ctypes.WINFUNCTYPE(w.BOOL, w.DWORD)

SetProcessDpiAwarenessContext = api(user32, "SetProcessDpiAwarenessContext", w.BOOL, w.HANDLE)
FindWindowEx = api(user32, "FindWindowExW", w.HWND, w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR)
SendMessageTimeout = api(user32, "SendMessageTimeoutW", w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT,
                         w.UINT, ctypes.POINTER(ctypes.c_size_t))
EnumWindows = api(user32, "EnumWindows", w.BOOL, WNDENUMPROC, w.LPARAM)
GetClassName = api(user32, "GetClassNameW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
GetWindowText = api(user32, "GetWindowTextW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
SetParent = api(user32, "SetParent", w.HWND, w.HWND, w.HWND)
GetParent = api(user32, "GetParent", w.HWND, w.HWND)
GetAncestor = api(user32, "GetAncestor", w.HWND, w.HWND, w.UINT)
GetWindow = api(user32, "GetWindow", w.HWND, w.HWND, w.UINT)
SetWindowPos = api(user32, "SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                   ctypes.c_int, w.UINT)
GetWindowLongPtr = api(user32, "GetWindowLongPtrW", ctypes.c_ssize_t, w.HWND, ctypes.c_int)
SetWindowLongPtr = api(user32, "SetWindowLongPtrW", ctypes.c_ssize_t, w.HWND, ctypes.c_int, ctypes.c_ssize_t)
SetLayeredWindowAttributes = api(user32, "SetLayeredWindowAttributes", w.BOOL, w.HWND, w.DWORD, w.BYTE, w.DWORD)
GetLayeredWindowAttributes = api(user32, "GetLayeredWindowAttributes", w.BOOL, w.HWND, ctypes.POINTER(w.DWORD),
                                 ctypes.POINTER(w.BYTE), ctypes.POINTER(w.DWORD))
IsWindow = api(user32, "IsWindow", w.BOOL, w.HWND)
IsWindowVisible = api(user32, "IsWindowVisible", w.BOOL, w.HWND)
IsIconic = api(user32, "IsIconic", w.BOOL, w.HWND)
IsZoomed = api(user32, "IsZoomed", w.BOOL, w.HWND)
ShowWindow = api(user32, "ShowWindow", w.BOOL, w.HWND, ctypes.c_int)
ShowWindowAsync = api(user32, "ShowWindowAsync", w.BOOL, w.HWND, ctypes.c_int)
GetWindowRect = api(user32, "GetWindowRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT))
ClientToScreen = api(user32, "ClientToScreen", w.BOOL, w.HWND, ctypes.POINTER(w.POINT))
WindowFromPoint = api(user32, "WindowFromPoint", w.HWND, w.POINT)
GetCursorPos = api(user32, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT))
GetAsyncKeyState = api(user32, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
GetSystemMetrics = api(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
EnumDisplayMonitors = api(user32, "EnumDisplayMonitors", w.BOOL, w.HDC, ctypes.POINTER(w.RECT), MONITORENUMPROC,
                          w.LPARAM)
GetMonitorInfo = api(user32, "GetMonitorInfoW", w.BOOL, w.HMONITOR, ctypes.POINTER(MONITORINFOEXW))
EnumDisplayDevices = api(user32, "EnumDisplayDevicesW", w.BOOL, w.LPCWSTR, w.DWORD, ctypes.POINTER(DISPLAY_DEVICEW),
                         w.DWORD)
GetForegroundWindow = api(user32, "GetForegroundWindow", w.HWND)
SetForegroundWindow = api(user32, "SetForegroundWindow", w.BOOL, w.HWND)
AttachThreadInput = api(user32, "AttachThreadInput", w.BOOL, w.DWORD, w.DWORD, w.BOOL)
GetWindowThreadProcessId = api(user32, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
SendInput = api(user32, "SendInput", w.UINT, w.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
GetDpiForMonitor = api(shcore, "GetDpiForMonitor", ctypes.c_long, w.HMONITOR, ctypes.c_int, ctypes.POINTER(w.UINT),
                       ctypes.POINTER(w.UINT))
DwmGetWindowAttribute = api(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD)
DwmEnableBlurBehindWindow = api(dwmapi, "DwmEnableBlurBehindWindow", ctypes.c_long, w.HWND,
                                ctypes.POINTER(DWM_BLURBEHIND))
CreateRectRgn = api(gdi32, "CreateRectRgn", w.HRGN, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
DeleteObject = api(gdi32, "DeleteObject", w.BOOL, w.HGDIOBJ)
CreateMutex = api(kernel32, "CreateMutexW", w.HANDLE, ctypes.c_void_p, w.BOOL, w.LPCWSTR)
OpenMutex = api(kernel32, "OpenMutexW", w.HANDLE, w.DWORD, w.BOOL, w.LPCWSTR)
ReleaseMutex = api(kernel32, "ReleaseMutex", w.BOOL, w.HANDLE)
CreateEvent = api(kernel32, "CreateEventW", w.HANDLE, ctypes.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
OpenEvent = api(kernel32, "OpenEventW", w.HANDLE, w.DWORD, w.BOOL, w.LPCWSTR)
SetEvent = api(kernel32, "SetEvent", w.BOOL, w.HANDLE)
ResetEvent = api(kernel32, "ResetEvent", w.BOOL, w.HANDLE)
WaitForSingleObject = api(kernel32, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
CloseHandle = api(kernel32, "CloseHandle", w.BOOL, w.HANDLE)
SetConsoleCtrlHandler = api(kernel32, "SetConsoleCtrlHandler", w.BOOL, HANDLER_ROUTINE, w.BOOL)
GetConsoleProcessList = api(kernel32, "GetConsoleProcessList", w.DWORD, ctypes.POINTER(w.DWORD), w.DWORD)
FreeConsole = api(kernel32, "FreeConsole", w.BOOL)
OpenProcess = api(kernel32, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
QueryFullProcessImageName = api(kernel32, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR,
                                ctypes.POINTER(w.DWORD))
GetTickCount64 = api(kernel32, "GetTickCount64", ctypes.c_ulonglong)
GetCurrentThreadId = api(kernel32, "GetCurrentThreadId", w.DWORD)
GetDateFormatEx = api(kernel32, "GetDateFormatEx", ctypes.c_int, w.LPCWSTR, w.DWORD, ctypes.POINTER(SYSTEMTIME),
                      w.LPCWSTR, w.LPWSTR, ctypes.c_int, w.LPCWSTR)
GlobalMemoryStatusEx = api(kernel32, "GlobalMemoryStatusEx", w.BOOL, ctypes.POINTER(MEMORYSTATUSEX))
NtQuerySystemInformation = api(ntdll, "NtQuerySystemInformation", ctypes.c_long, ctypes.c_int, ctypes.c_void_p,
                               w.ULONG, ctypes.POINTER(w.ULONG))

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP = 0x40000000, 0x80000000
WS_FRAME = 0x00C00000 | 0x00040000 | 0x00080000 | 0x00020000 | 0x00010000  # caption, sizing border, menu, min/max
WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x20, 0x80, 0x40000
WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x80000, 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20
HWND_TOP, HWND_BOTTOM, GA_ROOT, GW_HWNDPREV, SW_SHOWNOACTIVATE, SW_HIDE, LWA_ALPHA = 0, 1, 2, 3, 4, 0, 2
WS_EX_TOPMOST = 0x8
SW_SHOW = 5
MDT_EFFECTIVE_DPI, MONITORINFOF_PRIMARY = 0, 1
EDD_GET_DEVICE_INTERFACE_NAME, DISPLAY_DEVICE_ACTIVE = 1, 1
DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED = 9, 14
DWM_BB_ENABLE, DWM_BB_BLURREGION = 1, 2
HWND_TOPMOST, SWP_SHOWWINDOW, DATE_SHORTDATE = -1, 0x40, 1
VK_LBUTTON, VK_RBUTTON, VK_CONTROL, VK_V, SM_SWAPBUTTON = 0x01, 0x02, 0x11, 0x56, 23
INPUT_KEYBOARD, KEYEVENTF_KEYUP = 1, 2
ERROR_ALREADY_EXISTS, WAIT_OBJECT_0, WAIT_ABANDONED = 183, 0, 0x80
EVENT_MODIFY_STATE, SYNCHRONIZE, INFINITE = 0x2, 0x100000, 0xFFFFFFFF
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION = 8
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4


def class_name(hwnd):
    buffer = ctypes.create_unicode_buffer(256)
    GetClassName(hwnd, buffer, 256)
    return buffer.value


def window_text(hwnd):
    buffer = ctypes.create_unicode_buffer(512)
    GetWindowText(hwnd, buffer, 512)
    return buffer.value


def top_windows():
    """Every top-level window, top of the stack first."""
    found = []
    EnumWindows(WNDENUMPROC(lambda hwnd, _: found.append(hwnd) or True), 0)
    return found


class WebView2Failures(logging.Handler):
    """pywebview only logs it when WebView2 fails to start: this notices (message)."""

    def __init__(self):
        super().__init__()
        self.message = None

    def emit(self, record):
        text = record.getMessage()
        if "WebView2 initialization failed" in text:
            self.message = text


def guarded(fn):
    """fn, printing an exception instead of letting it reach .NET (where WinForms would put up
    a dialog about it)."""
    def run(*args):
        try:
            return fn(*args)
        except Exception:
            traceback.print_exc()
    return run


# ------------------------------------------------------------------- monitors and desktop

# A monitor in physical px (this process is per-monitor DPI aware), and its scale: how many of
# them make one of its pages' CSS px (1.5 at 150%). work is the part the taskbar leaves free.
Monitor = namedtuple("Monitor", "x y width height scale primary work device")


def monitors():
    """The monitors, numbered from the left (then from the top)."""
    found = []

    def add(handle, _dc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        GetMonitorInfo(handle, ctypes.byref(info))
        dpi_x, dpi_y = w.UINT(96), w.UINT(96)
        GetDpiForMonitor(handle, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
        r, k = info.rcMonitor, info.rcWork
        found.append(Monitor(r.left, r.top, r.right - r.left, r.bottom - r.top, dpi_x.value / 96,
                             bool(info.dwFlags & MONITORINFOF_PRIMARY), (k.left, k.top, k.right, k.bottom),
                             info.szDevice))
        return True

    EnumDisplayMonitors(None, None, MONITORENUMPROC(add), 0)
    return sorted(found, key=lambda m: (m.x, m.y))


def screen_mm(device):
    """(width, height) in mm of the screen on display `device` (\\\\.\\DISPLAY1), from its EDID
    in the registry; None if it has none."""
    dd = DISPLAY_DEVICEW()
    dd.cb = ctypes.sizeof(dd)
    n = 0
    while EnumDisplayDevices(device, n, ctypes.byref(dd), EDD_GET_DEVICE_INTERFACE_NAME):
        n += 1
        path = dd.DeviceID
        if not dd.StateFlags & DISPLAY_DEVICE_ACTIVE or not path.startswith("\\\\?\\"):
            continue
        # \\?\DISPLAY#GSM5B7F#5&1234&0&UID4353#{e6f07b5f-...} is device DISPLAY\GSM5B7F\5&1234&0&UID4353.
        instance = path[4:].rsplit("#", 1)[0].replace("#", "\\")
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                rf"SYSTEM\CurrentControlSet\Enum\{instance}\Device Parameters") as key:
                edid = winreg.QueryValueEx(key, "EDID")[0]
        except OSError:
            continue
        if len(edid) < 128:
            continue
        # The first detailed timing gives the picture's size in mm; bytes 21-22 the screen's in cm.
        width, height = edid[66] | (edid[68] & 0xF0) << 4, edid[67] | (edid[68] & 0x0F) << 8
        if width and height:
            return width, height
        if edid[21] and edid[22]:
            return edid[21] * 10, edid[22] * 10
    return None


class Desktop:
    """Explorer's desktop: the layer behind the icons where wallpapers go, and which windows are
    the desktop (for telling whether the pointer is over it)."""

    def __init__(self):
        self.find()

    def find(self):
        progman = FindWindowEx(None, None, "Progman", None)
        if not progman:
            raise RuntimeError("there is no desktop to draw on (is Explorer running?)")
        # Ask for the layer behind the icons; Explorer makes one (a WorkerW) for animated wallpapers.
        SendMessageTimeout(progman, 0x052C, 0xD, 0x1, 0, 1000, ctypes.byref(ctypes.c_size_t()))
        icons = FindWindowEx(progman, None, "SHELLDLL_DefView", None)
        layer = FindWindowEx(progman, None, "WorkerW", None)
        if icons and layer:
            # Windows 11 24H2 and later: the icons and the layer are both children of Progman,
            # and a wallpaper goes between them.
            self.raised, self.icons, self.layer, self.parent = True, icons, layer, progman
            self.windows = {progman}
        else:
            # Before: the icons are in a top-level WorkerW, and the layer is the next WorkerW below.
            host = next((h for h in top_windows() if FindWindowEx(h, None, "SHELLDLL_DefView", None)), None)
            layer = FindWindowEx(None, host, "WorkerW", None) if host else None
            self.raised, self.icons, self.layer, self.parent = False, host, layer, layer
            self.windows = {progman, host, layer}
        if not self.parent:
            raise RuntimeError("Explorer didn't make a layer behind the desktop icons")
        self.progman = progman
        # The top-level window with the icons: the top of the desktop in the stack.
        self.top = progman if self.raised else self.icons

    def alive(self):
        return bool(IsWindow(self.parent))

    def attach(self, hwnd, monitor):
        """Put our window hwnd on the layer behind the icons, over `monitor`."""
        style = GetWindowLongPtr(hwnd, GWL_STYLE)
        SetWindowLongPtr(hwnd, GWL_STYLE, (style & ~(WS_POPUP | WS_FRAME)) | WS_CHILD)
        ex = (GetWindowLongPtr(hwnd, GWL_EXSTYLE) & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self.raised:
            ex |= WS_EX_LAYERED  # Progman's children only show up as layered windows
        SetWindowLongPtr(hwnd, GWL_EXSTYLE, ex)
        if self.raised:
            SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
        SetParent(hwnd, self.parent)
        # The layer covers every monitor; its top left is the leftmost, topmost one's (maybe negative).
        origin = w.POINT(0, 0)
        ClientToScreen(self.parent, ctypes.byref(origin))
        flags = SWP_NOACTIVATE | SWP_FRAMECHANGED | (0 if self.raised else SWP_NOZORDER)
        SetWindowPos(hwnd, self.icons if self.raised else None, monitor.x - origin.x, monitor.y - origin.y,
                     monitor.width, monitor.height, flags)
        if self.raised:
            # The layer (Explorer's still wallpaper, across every monitor) goes under all of them:
            # put just under this one, it would hide the monitors attached before.
            SetWindowPos(self.layer, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def holds(self, hwnd):
        """Whether hwnd (from WindowFromPoint) is part of the desktop: icons or wallpaper."""
        return not hwnd or GetAncestor(hwnd, GA_ROOT) in self.windows

    def icon_list(self):
        """The list view that holds the desktop icons (in SHELLDLL_DefView), or None."""
        view = self.icons if self.raised else FindWindowEx(self.icons, None, "SHELLDLL_DefView", None)
        return FindWindowEx(view, None, "SysListView32", None) if view else None


class DesktopIcons:
    """The scene menu's "Hide desktop icons": hides the list view that holds the icons, so only
    the wallpaper shows. Explorer itself carries on (right-clicking the desktop still works), and
    it is undone when the wallpaper stops, or when Explorer restarts. Icons hidden in Windows'
    own way (View > Show desktop icons) are left to it: this only shows what it hid."""

    ADVANCED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"

    def __init__(self, desktop):
        self.desktop = desktop
        self.hidden = bool(load_settings().get("hideIcons"))
        self.hid = False  # whether we hid them (only then do we show them again)

    @classmethod
    def hidden_by_windows(cls):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.ADVANCED) as key:
                return winreg.QueryValueEx(key, "HideIcons")[0] == 1
        except OSError:
            return False

    def apply(self):
        """Make the icons what the setting says (again after Explorer made a new desktop)."""
        icons = self.desktop.icon_list()
        if not icons:
            return
        if self.hidden:
            ShowWindowAsync(icons, SW_HIDE)
            self.hid = True
        elif (self.hid or not IsWindowVisible(icons)) and not self.hidden_by_windows():
            # Shown again; also when a wallpaper that ended abruptly left them hidden.
            ShowWindowAsync(icons, SW_SHOW)
            self.hid = False

    def set(self, hidden):
        self.hidden = bool(hidden)
        save_settings({"hideIcons": self.hidden})
        self.apply()

    def restore(self):
        """Show them again as the wallpaper stops, if they were hidden here."""
        if self.hid:
            icons = self.desktop.icon_list()
            if icons:
                ShowWindowAsync(icons, SW_SHOW)
            self.hid = False

    def script(self):
        return f"window.wallpaperDesktopIcons && wallpaperDesktopIcons({'true' if self.hidden else 'false'})"


def pointer(desktop):
    """(x, y, button held, over the desktop) of the mouse, in physical px."""
    at = w.POINT()
    if not GetCursorPos(ctypes.byref(at)):  # the secure desktop (locked, UAC) is showing
        return 0, 0, False, False
    return at.x, at.y, button_down(), desktop.holds(WindowFromPoint(at))


def button_down():
    """Whether the primary mouse button is held (a left-handed mouse swaps them, and
    GetAsyncKeyState reads the physical one)."""
    return bool(GetAsyncKeyState(VK_RBUTTON if GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON) & 0x8000)


def app_windows(monitors):
    """The visible app windows, as (rect, fills its monitor) with rect = (x0, y0, x1, y1) in
    physical px. Minimized windows, windows on other virtual desktops (cloaked), tool windows and
    see-through overlays don't count, nor do the desktop, the taskbar and this wallpaper's own.
    A maximized window leaves the taskbar showing, so it is flagged as filling the monitor."""
    own = os.getpid()
    found = []
    for hwnd in top_windows():
        if not IsWindowVisible(hwnd) or IsIconic(hwnd):
            continue
        ex = GetWindowLongPtr(hwnd, GWL_EXSTYLE)
        if ex & (WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE):
            continue
        cloaked = w.DWORD()
        if DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
            continue
        if class_name(hwnd) in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            continue
        pid = w.DWORD()
        GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == own:
            continue
        if ex & WS_EX_LAYERED:
            alpha, flags = w.BYTE(255), w.DWORD()
            if GetLayeredWindowAttributes(hwnd, None, ctypes.byref(alpha), ctypes.byref(flags)) and flags.value & LWA_ALPHA and not alpha.value:
                continue
        # The frame as drawn, without the invisible resize borders around it.
        r = w.RECT()
        if DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            GetWindowRect(hwnd, ctypes.byref(r))
        rect = r.left, r.top, r.right, r.bottom
        if rect[0] >= rect[2] or rect[1] >= rect[3]:
            continue
        fullscreen = any(rect[0] <= m.x and rect[1] <= m.y and rect[2] >= m.x + m.width and rect[3] >= m.y + m.height
                         for m in monitors)
        found.append((rect, bool(IsZoomed(hwnd)) or fullscreen))
    return found


class Stats:
    """CPU, memory and GPU readings for scenes that show them (window.wallpaperStats), in the
    shape wallpaper.py's Stats gives on Linux. Sampled on a background thread every second, since
    nvidia-smi takes a moment to answer. Windows has no CPU temperature to read without admin
    rights, and no load average: "load" is busy cores, averaged over 1, 5 and 15 minutes the way
    Linux averages its run queue."""

    INTERVAL_S = 1.0

    def __init__(self):
        self.latest = None
        self._prev_cpu = None
        self._load, self._load_at = None, None
        self._nvidia_smi = shutil.which("nvidia-smi")
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                self.latest = self._sample()
            except Exception as e:  # keep the wallpaper running whatever a sensor does
                print(f"stats: {e}", file=sys.stderr)
            time.sleep(self.INTERVAL_S)

    def _cpu(self):
        # Per core: (idle, total) time; kernel time includes idle. The first entry is all cores.
        cores = (PROCESSOR_TIMES * (os.cpu_count() or 1))()
        size = w.ULONG()
        if NtQuerySystemInformation(SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION, cores, ctypes.sizeof(cores),
                                    ctypes.byref(size)) != 0:
            raise OSError("no processor times")
        times = [(c.IdleTime, c.KernelTime + c.UserTime) for c in cores[:size.value // ctypes.sizeof(PROCESSOR_TIMES)]]
        times.insert(0, (sum(i for i, _ in times), sum(t for _, t in times)))
        prev, self._prev_cpu = self._prev_cpu, times
        if not prev:
            return 0.0, [0.0] * (len(times) - 1)
        usage = [
            min(100.0, max(0.0, 100 * (1 - (i1 - i0) / (t1 - t0)))) if t1 > t0 else 0.0
            for (i0, t0), (i1, t1) in zip(prev, times)
        ]
        return usage[0], usage[1:]

    def _load_average(self, busy):
        """Busy cores (None until the CPU has been read twice), averaged as Linux does its load."""
        now = time.monotonic()
        if busy is None:
            return [0.0, 0.0, 0.0]
        if self._load is None:
            self._load = [busy] * 3  # there is no history yet: start from now
        else:
            dt = now - self._load_at
            self._load = [v * math.exp(-dt / period) + busy * (1 - math.exp(-dt / period))
                          for v, period in zip(self._load, (60, 300, 900))]
        self._load_at = now
        return [round(v, 2) for v in self._load]

    def _sample(self):
        first = self._prev_cpu is None
        total, cores = self._cpu()
        memory = MEMORYSTATUSEX()
        memory.dwLength = ctypes.sizeof(memory)
        GlobalMemoryStatusEx(ctypes.byref(memory))
        return {
            "cpu": {"total": total, "cores": cores, "temp": None},
            "mem": {"used": (memory.ullTotalPhys - memory.ullAvailPhys) / 2**30, "total": memory.ullTotalPhys / 2**30},
            "gpu": nvidia_gpu(self._nvidia_smi),
            "load": self._load_average(None if first else total / 100 * len(cores)),
            "uptime": GetTickCount64() / 1000,
        }


class Media:
    """What is playing, for the Dynamic Island (window.wallpaperMedia): Windows' own media
    controls, the session the volume flyout shows (Spotify, a browser tab, Media Player...). Read
    every second on a thread of its own; latest is None while nothing is playing, and art is the
    cover as a data: URL, art_id counting its changes. Needs pywinrt:
    py -m pip install winrt-Windows.Media.Control winrt-Windows.Storage.Streams"""

    INTERVAL_S = 1.0
    PLAYING = 4  # GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
    MOST_ART = 4 << 20

    def __init__(self):
        self.latest = self.art = self.manager = self.loop = None
        self.art_id, self._art_for = 0, None
        try:
            import winrt.windows.media.control  # noqa: F401
        except ImportError:
            print("The Dynamic Island shows what is playing with pywinrt: py -m pip install "
                  "winrt-Windows.Media.Control winrt-Windows.Storage.Streams", file=sys.stderr)
            return
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(self._watch(), self.loop)

    async def _watch(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

        self.manager = await Manager.request_async()
        while True:
            try:
                self.latest = await self._read()
            except Exception as e:  # keep the wallpaper running whatever a player does
                print(f"media: {e}", file=sys.stderr)
                self.latest = None
            await asyncio.sleep(self.INTERVAL_S)

    async def _read(self):
        session = self.manager.get_current_session()
        if session is None:
            return None
        props = await session.try_get_media_properties_async()
        if not props.title:
            return None
        info, timeline = session.get_playback_info(), session.get_timeline_properties()
        app = session.source_app_user_model_id
        if (app, props.title, props.artist) != self._art_for:
            self._art_for = (app, props.title, props.artist)
            try:
                self.art = await self._cover(props.thumbnail)
            except Exception:
                self.art = None
            self.art_id += 1
        duration = (timeline.end_time - timeline.start_time).total_seconds()
        try:
            at = timeline.last_updated_time.timestamp()
        except (OSError, OverflowError, ValueError):  # never updated: 1601
            at = time.time()
        controls = info.controls
        return {
            "app": app_name(app), "title": props.title, "artist": props.artist or props.album_artist or "",
            "album": props.album_title or "", "playing": info.playback_status == self.PLAYING,
            # Players that don't say how long (most browser tabs) give 0.
            "duration": duration if duration > 0 else None,
            "position": max(0.0, (timeline.position - timeline.start_time).total_seconds()), "at": at * 1000,
            "canPrev": bool(controls.is_previous_enabled), "canNext": bool(controls.is_next_enabled),
            "art": self.art_id if self.art else None,
        }

    async def _cover(self, reference):
        if reference is None:
            return None
        from winrt.windows.storage.streams import Buffer, InputStreamOptions

        stream = await reference.open_read_async()
        size = stream.size
        if not 0 < size <= self.MOST_ART:
            return None
        buffer = Buffer(size)
        await stream.read_async(buffer, size, InputStreamOptions.READ_AHEAD)
        data = bytes(memoryview(buffer)[:buffer.length])
        kind = "png" if data[:4] == b"\x89PNG" else "jpeg"
        return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"

    def command(self, what):
        """Play or pause ("toggle"), "next" or "prev", in whatever is playing."""
        if not self.manager:
            return

        async def run():
            session = self.manager.get_current_session()
            if session:
                await {"toggle": session.try_toggle_play_pause_async, "next": session.try_skip_next_async,
                       "prev": session.try_skip_previous_async}[what]()
                self.latest = await self._read()

        asyncio.run_coroutine_threadsafe(run(), self.loop)


def app_name(app_id):
    """A player's name from its app ID ("Spotify.exe", "MSEdge", "Microsoft.ZuneMusic_8wek...!Microsoft.ZuneMusic")."""
    lower = (app_id or "").lower()
    for key, name in (("spotify", "Spotify"), ("msedge", "Edge"), ("chrome", "Chrome"), ("firefox", "Firefox"),
                      ("308046b0af4a39cb", "Firefox"),
                      ("brave", "Brave"), ("opera", "Opera"), ("vivaldi", "Vivaldi"), ("zunemusic", "Media Player"),
                      ("zunevideo", "Films & TV"), ("applemusic", "Apple Music"), ("vlc", "VLC")):
        if key in lower:
            return name
    name = (app_id or "").replace("\\", "/").rsplit("/", 1)[-1].split("!")[0].split("_")[0]
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name.rsplit(".", 1)[-1] or "Media"


class Outlook:
    """Events from classic Outlook's calendar (your Exchange account's too) while Outlook is
    running, recurring meetings expanded; never starts Outlook itself. The new Outlook has no way
    in (no COM). Needs pywin32: py -m pip install pywin32"""

    CALENDAR, CANCELLED, DECLINED = 9, (5, 7), 4  # olFolderCalendar, olMeeting(Received And)Canceled, olResponseDeclined
    MOST = 60

    def __init__(self):
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            self.com = None
        else:
            self.com = pythoncom, win32com.client

    def __call__(self, start, end):
        if not self.com:
            return None
        pythoncom, client = self.com
        pythoncom.CoInitialize()  # once per thread; again does nothing
        try:
            outlook = client.GetActiveObject("Outlook.Application")
        except pythoncom.com_error:
            return None  # not running
        items = outlook.GetNamespace("MAPI").GetDefaultFolder(self.CALENDAR).Items
        items.Sort("[Start]")
        items.IncludeRecurrences = True
        # Outlook reads the dates the way the user's locale writes them; whole days keep it simple.
        found = items.Restrict(f"[Start] < '{short_date(end + timedelta(days=1))}' AND [End] >= '{short_date(start)}'")
        events, item = [], found.GetFirst()
        while item is not None and len(events) < self.MOST:
            if item.MeetingStatus not in self.CANCELLED and item.ResponseStatus != self.DECLINED:
                events.append({
                    "title": item.Subject or "(no title)", "location": item.Location or "",
                    "allDay": bool(item.AllDayEvent),
                    # pywin32 calls every COM date UTC; StartUTC really is.
                    "start": item.StartUTC.timestamp() * 1000, "end": item.EndUTC.timestamp() * 1000,
                })
            item = found.GetNext()
        return events


def short_date(day):
    """day as the user's locale writes a short date (what Outlook's filters read)."""
    when = SYSTEMTIME(wYear=day.year, wMonth=day.month, wDay=day.day)
    text = ctypes.create_unicode_buffer(80)
    if not GetDateFormatEx(None, DATE_SHORTDATE, ctypes.byref(when), None, text, len(text), None):
        raise ctypes.WinError(ctypes.get_last_error())
    return text.value


def copy_text(text):
    """Put text on the clipboard (on the GUI thread); False if another app is holding it."""
    import System.Windows.Forms as WinForms

    try:
        WinForms.Clipboard.SetText(text)
        return True
    except Exception:
        return False


def press_paste():
    """Ctrl+V to the window with the keyboard focus."""
    keys = [(VK_CONTROL, 0), (VK_V, 0), (VK_V, KEYEVENTF_KEYUP), (VK_CONTROL, KEYEVENTF_KEYUP)]
    inputs = (INPUT * len(keys))()
    for item, (key, flags) in zip(inputs, keys):
        item.type = INPUT_KEYBOARD
        item.ki = KEYBDINPUT(wVk=key, dwFlags=flags)
    SendInput(len(keys), inputs, ctypes.sizeof(INPUT))


# ------------------------------------------------------------------------- the GUI thread


class UI:
    """The WinForms thread that owns every window (pywebview's GUI thread). All of the host's own
    work happens there too, one thing at a time, like GLib's main loop on Linux."""

    def __init__(self, form):
        from System import Action
        import System.Windows.Forms as WinForms

        self.Action = Action
        self.timers = []
        made = {}

        def make():
            # A hidden window of our own to send work through: Explorer can take the wallpaper
            # windows down with it, but not this.
            control = WinForms.Control()
            control.Handle  # noqa: B018 (creates the window, on this thread)
            made["control"] = control

        form.Invoke(Action(make))
        self.control = made["control"]

    def call(self, fn):
        """Run fn() on the GUI thread and wait for it."""
        self.control.Invoke(self.Action(guarded(fn)))

    def later(self, fn):
        """Run fn() on the GUI thread soon, without waiting."""
        self.control.BeginInvoke(self.Action(guarded(fn)))

    def every(self, ms, fn):
        """Call fn() every ms until it returns False (from the GUI thread, like GLib.timeout_add)."""
        import System.Windows.Forms as WinForms

        timer = WinForms.Timer()
        timer.Interval = ms

        def tick(_sender, _args):
            if guarded(fn)() is False:
                timer.Stop()
                self.timers.remove(timer)

        timer.Tick += tick
        timer.Start()
        self.timers.append(timer)


def pin_scale(view, scale):
    """Draw WebView2 control view's page at scale (devicePixelRatio). Behind the icons, WebView2
    doesn't follow the monitor a window is on: with a 150% and a 100% monitor, both pages came
    out at 150%, so the 100% one was drawn too big and the clicks passed on to it missed what it
    shows. False if this WebView2 has no way to."""
    from System.Reflection import BindingFlags

    # The WinForms control keeps its controller, which has the setting, to itself.
    field = view.GetType().GetField("_coreWebView2Controller", BindingFlags.Instance | BindingFlags.NonPublic)
    controller = field.GetValue(view) if field else None
    if controller is None:
        return False
    controller.ShouldDetectMonitorScaleChanges = False
    controller.RasterizationScale = scale
    return True


def open_page(form, url, on_message, on_loading=None, on_loaded=None, scale=None):
    """Load url in pywebview window form's WebView2, with window.wallpaperHost for the page's news
    (on_message(dict)), drawn at scale if given. On the GUI thread, once the window has loaded
    its blank page."""
    from System import Action, String
    from System.Threading.Tasks import Task

    view = form.webview
    core = view.CoreWebView2
    if scale and not pin_scale(view, scale):
        print("This WebView2 can't be told the monitor's scaling; with mixed scaling the wallpaper "
              "may come out the wrong size and miss clicks", file=sys.stderr)
    # pywebview reads every message as a call into its own JS API; these are the page's.
    view.WebMessageReceived -= form.browser.on_script_notify

    def received(_sender, args):
        value = json.loads(args.WebMessageAsJson)
        if isinstance(value, str):  # what the page posts: JSON in a string
            value = json.loads(value)
        if isinstance(value, dict):
            on_message(value)

    view.WebMessageReceived += guarded(received)
    if on_loading:
        core.ContentLoading += guarded(lambda _sender, _args: on_loading())
    if on_loaded:
        core.NavigationCompleted += guarded(lambda _sender, _args: on_loaded())
    # Navigate with a string: as a System.Uri, a file: URL's ?query would become part of the path.
    navigate = Action(guarded(lambda: core.Navigate(url)))
    core.AddScriptToExecuteOnDocumentCreatedAsync(HOST_SCRIPT).ContinueWith(
        Action[Task[String]](lambda _task: form.BeginInvoke(navigate)))


def run_page_js(form, script):
    """Run script in the page, without waiting (on the GUI thread)."""
    form.webview.ExecuteScriptAsync(script)


class Pond(Page):
    """One monitor's wallpaper: a WebView2 window on the desktop's layer behind the icons."""

    def __init__(self, webview, monitor, url, on_message):
        s = monitor.scale
        super().__init__(Rect(monitor.x / s, monitor.y / s, monitor.width / s, monitor.height / s))
        self.monitor, self.url, self.on_message = monitor, url, on_message
        self.form = self.hwnd = None
        self.window = webview.create_window(
            "ascii wallpaper", html=BLANK, width=round(monitor.width / s), height=round(monitor.height / s),
            frameless=True, easy_drag=False, focus=False, hidden=True, shadow=False, background_color="#020b10",
        )

    def attach(self, desktop):
        """Put the window behind the desktop icons and load the page (on the GUI thread)."""
        self.form = self.window.native
        self.hwnd = self.form.Handle.ToInt64()
        desktop.attach(self.hwnd, self.monitor)
        self.form.Show()
        open_page(self.form, self.url, self.on_message, on_loading=self.reloaded, scale=self.monitor.scale)

    def reattach(self, desktop):
        desktop.attach(self.hwnd, self.monitor)

    def run_js(self, script):
        if self.form:
            run_page_js(self.form, script)

    def screen_area(self):
        """The monitor in screen pixels, as (x0, y0, x1, y1)."""
        m = self.monitor
        return m.x, m.y, m.x + m.width, m.y + m.height

    def relay(self, x, y, over_desktop, clicked):
        m, g = self.monitor, self.geometry
        x, y = (x - m.x) / m.scale, (y - m.y) / m.scale
        self.input(x, y, over_desktop and 0 <= x < g.width and 0 <= y < g.height, clicked)


class Prompts:
    """What is typed into the chat box (the page posts it as {chat: {ai, prompt}}): ChatGPT takes
    it in the link; claude.ai warns about any link that prefills a prompt, so it goes on the
    clipboard and Ctrl+V is pressed once the new Claude tab is the focused window. It never presses
    Enter: sending stays with the user. Also remembers which one the box was set to ({ai})."""

    SITES = ("claude", "chatgpt")
    BROWSERS = ("Firefox", "Chrome", "Chromium", "Brave", "Edge", "Opera", "Vivaldi")
    POLL_MS = 200
    MIN_WAIT_S = 2.0  # let the new tab open, so an older Claude tab isn't pasted into
    SETTLE_S = 1.2  # title stable this long: the page and its message box have loaded
    TIMEOUT_S = 20

    def __init__(self, ui):
        self.ui = ui

    def receive(self, values, hint):
        """Handle what the chat box posts; hint(text, seconds) tells the box how it went (None:
        all is well). False if it isn't that."""
        if values.get("ai") in self.SITES:
            save_settings({"ai": values["ai"]})
            return True
        chat = values.get("chat")
        if not isinstance(chat, dict) or not isinstance(chat.get("prompt"), str) or not chat["prompt"].strip():
            return False
        prompt = chat["prompt"].strip()
        if chat.get("ai") == "chatgpt":
            webbrowser.open(f"https://chatgpt.com/?q={quote(prompt)}")
            return True
        if not copy_text(prompt):
            hint("Couldn't copy it: the clipboard is busy", 8)
            return True
        webbrowser.open("https://claude.ai/new")
        self.paste_when_ready(lambda ok: hint(None, 0) if ok else hint("Copied. Paste it into Claude with Ctrl+V", 8))
        return True

    def paste_when_ready(self, on_done):
        started = time.monotonic()
        ready = {"title": None, "since": 0}

        def tick():
            now = time.monotonic()
            elapsed = now - started
            if elapsed > self.TIMEOUT_S:
                on_done(False)
                return False
            title = window_text(GetForegroundWindow())
            if "Claude" not in title or not any(b in title for b in self.BROWSERS):
                ready["title"] = None
                return True
            if title != ready["title"]:
                ready["title"], ready["since"] = title, now
                return True
            if elapsed >= self.MIN_WAIT_S and now - ready["since"] >= self.SETTLE_S:
                press_paste()
                on_done(True)
                return False
            return True

        self.ui.every(self.POLL_MS, tick)


class ChatOverlay:
    """See-through window over the glass panel, holding the chat controls (chat.html).

    A top-level window kept right above the desktop: over the icons and under every other window,
    and over everything with the desktop while Show desktop (Win+D) lifts it there. Clicking into
    it to type raises it, so it settles back. Its own pixels are alpha-blended over the desktop
    (DWM's blur-behind, with nothing blurred), so the frosted glass the page draws underneath
    (?chat=glass) shows around the controls."""

    def __init__(self, webview, monitor, args, prompts, clock_theme):
        self.monitor, self.args, self.prompts = monitor, args, prompts
        self.clock_theme, self.visible = clock_theme, True
        self.started = time.monotonic()
        self.ai = load_settings().get("ai", args.ai)
        if self.ai not in Prompts.SITES:
            self.ai = "claude"
        s = monitor.scale
        width, height = round(CHAT_W * s), round(CHAT_H * s)
        self.rect = monitor.x + (monitor.width - width) // 2, monitor.y + (monitor.height - height) // 2, width, height
        self.form = self.hwnd = None
        self.loaded = False
        self.window = webview.create_window(
            "ascii wallpaper chat", html=CLEAR, width=CHAT_W, height=CHAT_H, frameless=True, easy_drag=False,
            focus=False, hidden=True, shadow=False, resizable=False, background_color="#000000",
        )

    def attach(self, ui, desktop):
        """Lay the window over the glass and load the controls (on the GUI thread)."""
        from System.Drawing import Color

        self.ui, self.desktop = ui, desktop
        self.form = self.window.native
        self.hwnd = hwnd = self.form.Handle.ToInt64()
        self.form.webview.DefaultBackgroundColor = Color.Transparent
        region = CreateRectRgn(0, 0, -1, -1)
        if DwmEnableBlurBehindWindow(hwnd, ctypes.byref(DWM_BLURBEHIND(DWM_BB_ENABLE | DWM_BB_BLURREGION, True, region, False))):
            print("The chat box can't be see-through here; its controls will sit on black.", file=sys.stderr)
        DeleteObject(region)
        # Created unable to take focus (so it couldn't take it while starting up); now it may,
        # to be typed into, but stays off the taskbar and Alt+Tab.
        self.window.focus = True
        ex = GetWindowLongPtr(hwnd, GWL_EXSTYLE)
        SetWindowLongPtr(hwnd, GWL_EXSTYLE, (ex & ~(WS_EX_APPWINDOW | WS_EX_NOACTIVATE)) | WS_EX_TOOLWINDOW)
        x, y, width, height = self.rect
        SetWindowPos(hwnd, HWND_BOTTOM, x, y, width, height, SWP_NOACTIVATE)
        self.form.Activated += guarded(lambda _sender, _args: self.settle())
        query = urlencode({"chat": "controls", "ai": self.ai})
        open_page(self.form, f"{(HERE / 'chat.html').as_uri()}?{query}", self.receive, on_loaded=self.on_loaded)
        ui.every(500 if self.args.cycle else 30000, self.update_theme)

    def on_loaded(self):
        self.loaded = True
        self.update_theme()
        self.show(self.visible)

    def receive(self, values):
        self.prompts.receive(values, self.hint)

    def hint(self, text, seconds=5):
        self.run_js(hint_script("wallpaperHint", text, seconds))

    def run_js(self, script):
        run_page_js(self.form, script)

    def settle(self):
        """Right above the desktop, wherever that is in the stack (cheap when it already is)."""
        if not (self.hwnd and self.visible and self.loaded):
            return
        above = GetWindow(self.desktop.top, GW_HWNDPREV)
        if above == self.hwnd:
            return
        # Under the window that is over the desktop; at the top (of the windows that aren't
        # always on top) when that is an always-on-top one, or there is none.
        if not above or GetWindowLongPtr(above, GWL_EXSTYLE) & WS_EX_TOPMOST:
            above = HWND_TOP
        SetWindowPos(self.hwnd, above, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def show(self, visible):
        self.visible = visible
        if self.hwnd and self.loaded:
            ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if visible else SW_HIDE)
            self.settle()

    def set_scene(self, scene, visible):
        """Follow the scene menu: hide for scenes without a chat box, re-theme for the rest."""
        self.clock_theme = scene in CLOCK_THEMED
        if self.loaded:
            self.update_theme()
        self.show(visible)

    def current_hour(self):
        now = time.localtime()
        clock = self.args.hour if self.args.hour is not None else now.tm_hour + now.tm_min / 60
        if not self.args.cycle:
            return clock
        return (clock + (time.monotonic() - self.started) / self.args.cycle * 24) % 24

    def update_theme(self):
        """Dark text while the koi pond is milk-white."""
        theme = "light" if self.clock_theme and light_chat(self.current_hour()) else "dark"
        self.run_js(f"document.documentElement.dataset.theme = {json.dumps(theme)}")


def hint_script(function, text, seconds=5):
    """A call to the page's hint function `function` (text None: put the placeholder back)."""
    return f"window.{function} && {function}({json.dumps(text)}, {seconds})"


def bring_forward(hwnd):
    """Give window hwnd the keyboard, though the desktop (just clicked) has it: Windows lets only
    the app in front hand the foreground over, so share its input for a moment."""
    front = GetForegroundWindow()
    theirs = GetWindowThreadProcessId(front, None) if front else 0
    mine = GetCurrentThreadId()
    shared = bool(theirs) and theirs != mine and AttachThreadInput(mine, theirs, True)
    SetForegroundWindow(hwnd)
    if shared:
        AttachThreadInput(mine, theirs, False)


class WindowPage:
    """The page in a --window window, for Island (which reaches pages through run_js)."""

    def __init__(self, window):
        self.window = window

    def run_js(self, script):
        if self.window.native:
            run_page_js(self.window.native, script)


class AskPopup:
    """The Dynamic Island's Ask Claude field, made typeable: the wallpaper behind the icons can't
    take the keyboard, so a see-through window of its own (ask.html) is laid exactly over the
    island's field and takes the focus. Enter sends the prompt on (Prompts opens Claude); Esc, a
    click on the desktop, or another app coming to the front puts it away. Made when first asked
    for."""

    CHECK_MS = 150
    # The click that opened it ended on the desktop, which can take the front back: for this long
    # it is taken again. A click on the desktop only counts after it.
    SETTLE_S = 1.5
    DESKTOP = {"Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32"}

    def __init__(self, webview, ui):
        self.ui = ui
        self.form = self.hwnd = None
        self.loaded = self.visible = False
        self.shown_at = 0.0
        self.pending = self.on_prompt = self.on_close = None
        self.window = webview.create_window(
            "ascii wallpaper ask", html=CLEAR, width=420, height=40, min_size=(20, 20), frameless=True,
            easy_drag=False, focus=True, hidden=True, shadow=False, resizable=False, on_top=True,
            background_color="#000000",
        )

        def attach_when_loaded():
            if self.window.events.loaded.wait(60):
                ui.call(self.attach)

        threading.Thread(target=attach_when_loaded, daemon=True).start()

    def attach(self):
        from System.Drawing import Color, Size

        self.form = self.window.native
        self.hwnd = hwnd = self.form.Handle.ToInt64()
        self.form.MinimumSize = Size(1, 1)  # it is as tall as the field (pywebview's least is 100)
        self.form.webview.DefaultBackgroundColor = Color.Transparent
        region = CreateRectRgn(0, 0, -1, -1)
        DwmEnableBlurBehindWindow(hwnd, ctypes.byref(DWM_BLURBEHIND(DWM_BB_ENABLE | DWM_BB_BLURREGION, True, region, False)))
        DeleteObject(region)
        ex = GetWindowLongPtr(hwnd, GWL_EXSTYLE)
        SetWindowLongPtr(hwnd, GWL_EXSTYLE, (ex & ~(WS_EX_APPWINDOW | WS_EX_NOACTIVATE)) | WS_EX_TOOLWINDOW)
        open_page(self.form, (HERE / "ask.html").as_uri(), self.receive, on_loaded=self.on_loaded)
        self.ui.every(self.CHECK_MS, self.check)

    def check(self):
        """Put it away once another app comes to the front. Not on Form.Deactivate: that fires
        as soon as WebView2 takes the focus, which put it away the moment it was shown."""
        if not self.visible:
            return
        front = GetForegroundWindow()
        if not front or front == self.hwnd:
            return
        if class_name(front) in self.DESKTOP:
            if time.monotonic() - self.shown_at < self.SETTLE_S:
                bring_forward(self.hwnd)
            return  # later, a click on the desktop puts it away (desktop_clicked)
        self.hide()

    def desktop_clicked(self):
        if self.visible and time.monotonic() - self.shown_at > self.SETTLE_S / 3:
            self.hide()

    def on_loaded(self):
        self.loaded = True
        pending, self.pending = self.pending, None
        if pending:
            self.show(*pending)

    def show(self, rect, scale, theme, on_prompt, on_close):
        """Over rect (x, y, width, height in screen px) on a monitor at scale, in the island's
        theme; on_prompt(values) gets what is sent, on_close() runs once it is put away."""
        self.hide()
        self.on_prompt, self.on_close = on_prompt, on_close
        if not self.loaded:
            self.pending = rect, scale, theme, on_prompt, on_close
            return
        self.pending = None
        pin_scale(self.form.webview, scale)
        x, y, width, height = rect
        # Shown the WinForms way: shown with SetWindowPos alone, WebView2 still thinks it is
        # hidden and draws nothing.
        self.form.Show()
        SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, width, height, SWP_SHOWWINDOW)
        self.visible, self.shown_at = True, time.monotonic()
        bring_forward(self.hwnd)
        self.form.Activate()
        self.form.webview.Focus()
        run_page_js(self.form, f"window.wallpaperAskOpen && wallpaperAskOpen({json.dumps(theme)})")

    def hide(self):
        """Put it away (or don't show it once loaded, if it isn't yet)."""
        was_out = self.visible or self.pending
        self.pending = None
        if self.visible:
            self.visible = False
            self.form.Hide()
        on_close, self.on_close = self.on_close, None
        if was_out and on_close:
            on_close()

    def receive(self, values):
        on_prompt = self.on_prompt
        if isinstance(values.get("chat"), dict):
            self.hide()
            if on_prompt:
                on_prompt(values)
        elif values.get("close"):
            self.hide()


class Island:
    """The host's side of the Dynamic Island (core/island.js) on every page that shows it: what
    is playing (Media), the next events (Calendar: Outlook while it runs, else the --calendar
    link), and Ask Claude (Prompts, typed into AskPopup). Pages post {islandAction: ...}: "hello"
    once loaded (it is sent everything again), "media" with do: toggle | next | prev, and "ask"
    with the field's rect to type over, or with the prompt itself from a page that can take the
    keyboard (a --window window). pages are the Ponds (or a WindowPage), each with run_js."""

    def __init__(self, ui, pages, prompts, link, make_popup=None):
        self.ui, self.pages, self.prompts, self.link, self.make_popup = ui, pages, prompts, link, make_popup
        self.popup = self.media = self.calendar = None
        self.sent = [{} for _ in pages]

    def start(self):
        self.ui.every(1000, self.push)

    def push(self):
        """Send each page what changed since it was last sent (on the GUI thread)."""
        if not self.media:
            return  # no page has shown the island yet
        media, calendar = self.media.latest, self.calendar.latest
        for page, sent in zip(self.pages, self.sent):
            self._send(page, sent, "media", f"window.wallpaperMedia && wallpaperMedia({json.dumps(media)})")
            if media and media["art"] and sent.get("art") != media["art"]:
                sent["art"] = media["art"]
                page.run_js(f"window.wallpaperMediaArt && wallpaperMediaArt({media['art']}, {json.dumps(self.media.art)})")
            if calendar is not None:
                self._send(page, sent, "calendar", f"window.wallpaperCalendar && wallpaperCalendar({json.dumps(calendar)})")

    @staticmethod
    def _send(page, sent, key, script):
        if sent.get(key) != script:
            sent[key] = script
            page.run_js(script)

    def receive(self, k, values):
        """What page k posts for the island; False if it isn't for the island."""
        action = values.get("islandAction")
        if action is None:
            return False
        if action == "hello":
            if not self.media:  # the first page with the island: start reading
                self.media = Media()
                self.calendar = Calendar([("Outlook", Outlook())] + ([("Calendar", IcsCalendar(self.link))] if self.link else []))
            self.sent[k] = {}
            self.push()
        elif action == "media" and self.media and values.get("do") in ("toggle", "next", "prev"):
            self.media.command(values["do"])
        elif action == "ask":
            hint = lambda text, seconds=5: self.pages[k].run_js(hint_script("wallpaperIslandHint", text, seconds))  # noqa: E731
            if isinstance(values.get("prompt"), str):
                self.prompts.receive({"chat": {"ai": "claude", "prompt": values["prompt"]}}, hint)
            elif self.make_popup and isinstance(values.get("rect"), dict):
                self.ask(k, values["rect"], values.get("theme"), hint)
        return True

    def ask(self, k, rect, theme, hint):
        """Lay the popup over page k's ask field (rect: x, y, w, h in the page's px)."""
        try:
            x, y, width, height = (float(rect[key]) for key in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            return
        page = self.pages[k]
        m, s = page.monitor, page.monitor.scale
        if not self.popup:
            self.popup = self.make_popup()
        started = time.monotonic()

        def show():
            # Not while the click is still held: letting go on the desktop hands it the front.
            if button_down() and time.monotonic() - started < 3:
                return True
            # Shown first: putting away one that is still out releases the island it was over.
            self.popup.show(
                (round(m.x + x * s), round(m.y + y * s), round(width * s), round(height * s)), s,
                theme if theme in ("light", "dark") else "dark",
                lambda values: self.prompts.receive(values, hint),
                lambda: page.run_js("window.wallpaperIslandAsk && wallpaperIslandAsk(false)"),
            )
            # Held open while the box is over it (the pointer is on the box now, not the desktop).
            page.run_js("window.wallpaperIslandAsk && wallpaperIslandAsk(true)")
            return False

        if show():
            self.ui.every(30, show)

    def desktop_clicked(self):
        """A click on the desktop puts the ask popup away (in case it never got the focus to lose)."""
        if self.popup:
            self.popup.desktop_clicked()


# ------------------------------------------------------------- one at a time, and login


def take_over():
    """Become the wallpaper that is running: stop one that already is, and hold LOCK until exit.
    Returns the STOP event, set when something wants this one to stop."""
    lock = CreateMutex(None, False, LOCK)
    replacing = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    if replacing:
        event = OpenEvent(EVENT_MODIFY_STATE, False, STOP)
        if event:
            SetEvent(event)
            CloseHandle(event)
    if WaitForSingleObject(lock, 20000) not in (WAIT_OBJECT_0, WAIT_ABANDONED):
        sys.exit("Another wallpaper is still running; stop it with --stop.")
    if replacing:
        # Its WebView2 holds the profile (and a lockfile in it) until it has shut down, and
        # another can't start on the profile before then.
        lockfile = DATA / "WebView2" / "EBWebView" / "lockfile"
        end = time.monotonic() + 15
        while lockfile.exists() and time.monotonic() < end:
            time.sleep(0.2)
    stop = CreateEvent(None, True, False, STOP)
    ResetEvent(stop)
    return stop


def stop_running():
    event = OpenEvent(EVENT_MODIFY_STATE, False, STOP)
    if not event:
        print("No wallpaper is running.")
        return
    SetEvent(event)
    CloseHandle(event)
    lock = OpenMutex(SYNCHRONIZE, False, LOCK)
    if lock:
        if WaitForSingleObject(lock, 15000) in (WAIT_OBJECT_0, WAIT_ABANDONED):
            ReleaseMutex(lock)
        CloseHandle(lock)
    print("Stopped.")


def install(args):
    # pythonw has no console window. Some virtual environments have none; python.exe then closes
    # the console it gets (see log_without_console).
    pythonw = pathlib.Path(sys.executable).with_name("pythonw.exe")
    command = f'"{pythonw if pythonw.exists() else sys.executable}" "{HERE / "wallpaper.py"}" {install_flags(args)}'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command)
    print(f"Installed: {command}\n(HKEY_CURRENT_USER\\{RUN_KEY} \u2192 {RUN_NAME}; --uninstall removes it)")


def uninstall():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_NAME)
        print("Uninstalled: it won't start at login any more.")
    except FileNotFoundError:
        print("It wasn't set to start at login.")


PYTHONS = {"python.exe", "pythonw.exe", "py.exe", "pyw.exe"}


def process_name(pid):
    """The file name of process pid's program, lower case ("" if it can't be read)."""
    handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = w.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if not QueryFullProcessImageName(handle, 0, path, ctypes.byref(size)):
            return ""
        return pathlib.PureWindowsPath(path.value).name.lower()
    finally:
        CloseHandle(handle)


def log_without_console():
    """Print to a log file when there is no terminal to print to: under pythonw, or on a console
    window of its own (started at login by python.exe, or by double-clicking), which it closes.
    A terminal's console is shared with its shell, and is left alone."""
    if sys.stdout is not None and sys.stderr is not None:
        # Everything on the console is Python itself (a py launcher, or a virtual environment's
        # python.exe, starts the real one on the same console); in a terminal, its shell is too.
        attached = (w.DWORD * 16)()
        count = GetConsoleProcessList(attached, 16)
        if not 0 < count <= 16 or any(process_name(pid) not in PYTHONS for pid in attached[:count]):
            return
        FreeConsole()
    DATA.mkdir(parents=True, exist_ok=True)
    log = DATA / "wallpaper.log"
    # Kept across restarts (they say why), and started afresh once it grows past 1 MB.
    keep = log.exists() and log.stat().st_size < 2**20
    sys.stdout = sys.stderr = open(log, "a" if keep else "w", buffering=1, encoding="utf-8")
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "started:", " ".join(sys.argv[1:]))


def restart():
    """Start over in a new process (the monitors changed, or Explorer restarted)."""
    script = pathlib.Path(sys.argv[0]).resolve()
    subprocess.Popen([sys.executable, str(script), *sys.argv[1:]], cwd=str(HERE),
                     creationflags=subprocess.CREATE_NO_WINDOW)


def main():
    # Before any window exists: positions, sizes and the pointer in physical px on every monitor.
    if not SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
        shcore.SetProcessDpiAwareness(2)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_options(parser)
    parser.add_argument("--uninstall", action="store_true", help="remove the login autostart entry and exit")
    parser.add_argument("--stop", action="store_true", help="stop the wallpaper that is running and exit")
    args = parser.parse_args()

    if args.install:
        install(args)
        return
    if args.uninstall:
        uninstall()
        return
    if args.stop:
        stop_running()
        return

    try:
        import webview
    except ImportError:
        sys.exit("The wallpaper needs pywebview on Windows: py -m pip install pywebview")
    log_without_console()
    stop_event = None if args.window else take_over()

    query = page_query(args)
    # What the scene menu last picked on each monitor; flags given on the command line win.
    picked = load_settings().get("menu", {})

    def page(scene, chat, extra=None):
        chat = "off" if args.no_chat else chat
        return f"{(HERE / 'index.html').as_uri()}?{urlencode({**query, **(extra or {}), 'scene': scene, 'chat': chat})}"

    state = {"stopping": False, "restart": None, "island": None}
    ui = None
    link = calendar_link(args)

    if args.window:
        window = webview.create_window("ascii wallpaper", html=BLANK, width=1280, height=720,
                                       background_color="#020b10")
        views = [window]

        def setup():
            nonlocal ui
            if not ready([window]):
                return
            ui = UI(window.native)
            prompts = Prompts(ui)
            form = window.native
            island = Island(ui, [WindowPage(window)], prompts, link)
            hint = lambda text, seconds=5: run_page_js(form, hint_script("wallpaperHint", text, seconds))  # noqa: E731
            ui.call(lambda: open_page(form, page((args.scene or ["koi"])[0], "full"),
                                      lambda values: island.receive(0, values) or prompts.receive(values, hint)))
            ui.call(start_stats)
            ui.call(island.start)
    else:
        found_monitors = monitors()
        indices = range(len(found_monitors))
        if args.monitor is not None:
            if not 0 <= args.monitor < len(found_monitors):
                sys.exit(f"There is no monitor {args.monitor}: they are numbered 0 to {len(found_monitors) - 1} from the left.")
            indices = [args.monitor]
        shown = [found_monitors[i] for i in indices]
        chat_on = [m.primary for m in shown]
        if not any(chat_on):
            chat_on[0] = True
        extras = [remembered(picked, i, args) for i in indices]
        scenes = scenes_for(args, extras)
        n = chat_on.index(True)

        # CSS px per mm, so every monitor draws at the same physical size.
        pxmm = [px_per_mm(m.width / m.scale, m.height / m.scale, (args.size or {}).get(i) or screen_mm(m.device))
                for i, m in zip(indices, shown)]
        if any(pxmm) and not all(pxmm):
            for i, v in zip(indices, pxmm):
                if not v:
                    print(f"monitor {i} reports no usable size; pass --size {i}:WIDTHxHEIGHT (mm) "
                          "to draw it at the others' scale", file=sys.stderr)
        for extra, v, m in zip(extras, pxmm, shown):
            if v:
                extra["pxmm"] = f"{v:.3f}"
            # Keep the scene menu clear of the taskbar.
            x0, y0, x1, y1 = m.work
            inset = (y0 - m.y, m.x + m.width - x1, m.y + m.height - y1, x0 - m.x)
            if any(inset):
                extra["inset"] = ",".join(str(round(v / m.scale)) for v in inset)
        # Where monitors touch, in physical px: there they line up exactly, whatever their scales.
        rects = [(m.x, m.y, m.width, m.height) for m in shown]
        if not args.no_link:
            # One perspective for monitors that touch, so a 3D body is drawn alike on both sides.
            for extra, eye, m in zip(extras, eyes(rects, [v * m.scale if v else None for v, m in zip(pxmm, shown)]), shown):
                if eye:
                    extra["eye"] = ",".join(f"{v / m.scale:.1f}" for v in eye)
        found = [[] for _ in shown] if args.no_link else [
            [(side, j, start / m.scale, end / m.scale) for side, j, start, end in edges]
            for edges, m in zip(doors(rects), shown)
        ]

        overlay = None
        prompts = None

        def show_chat(scene):
            """The chat controls sit over the primary monitor's scene, when it has a chat box."""
            nonlocal overlay
            visible = not args.no_chat and scene not in NO_CHAT
            if overlay:
                overlay.set_scene(scene, visible)
            elif visible:
                overlay = ChatOverlay(webview, shown[n], args, prompts, scene in CLOCK_THEMED)
                if ui:  # the menu switched to a scene with a chat box: set it up once it is up
                    def attach_when_loaded():
                        if ready([overlay.window]):
                            ui.call(lambda: overlay.attach(ui, state["desktop"]))
                    threading.Thread(target=attach_when_loaded, daemon=True).start()

        def on_menu(index, primary):
            def received(values):
                picked[str(index)] = {k: v for k, v in values.items() if k in MENU_KEYS}
                save_settings({"menu": picked})
                if primary and values.get("scene") in SCENES:
                    show_chat(values["scene"])
            return received

        def on_message(k, menu):
            """What pond k's page posts: news of its own (up, link terms, count), an animal leaving
            through a door, the Dynamic Island's, the desktop icons switch, or a menu pick."""
            def received(values):
                island, icons = state["island"], state.get("icons")
                if island and island.receive(k, values):
                    return
                if "hideIcons" in values:
                    if icons:
                        icons.set(values["hideIcons"] is True)
                        for pond in ponds:
                            pond.run_js(icons.script())
                    return
                if "ready" in values and icons:  # a page (re)loaded: its menu shows the switch
                    ponds[k].run_js(icons.script())
                if not layout.receive(k, values) and "islandAction" not in values:
                    menu(values)
            return received

        ponds = [
            Pond(webview, m, page(scene, "glass" if on else "off", extra), on_message(k, on_menu(i, on)))
            for k, (i, m, scene, on, extra) in enumerate(zip(indices, shown, scenes, chat_on, extras))
        ]
        for pond, v in zip(ponds, pxmm):
            pond.pxmm = v
        layout = Layout(ponds, found)
        views = [pond.window for pond in ponds]
        if not args.no_chat and scenes[n] not in NO_CHAT:
            show_chat(scenes[n])

        def setup():
            nonlocal ui, prompts
            if not ready(views + ([overlay.window] if overlay else [])):
                return
            try:
                desktop = Desktop()
            except RuntimeError as e:
                print(f"Can't put the wallpaper behind the desktop icons: {e}", file=sys.stderr)
                stop()
                return
            state["progman"], state["desktop"] = desktop.progman, desktop
            state["icons"] = icons = DesktopIcons(desktop)
            icons.apply()
            ui = UI(ponds[0].window.native)
            prompts = Prompts(ui)
            if overlay:
                overlay.prompts = prompts
            island = state["island"] = Island(ui, ponds, prompts, link, make_popup=lambda: AskPopup(webview, ui))
            ui.call(lambda: [pond.attach(desktop) for pond in ponds])
            if overlay:
                ui.call(lambda: overlay.attach(ui, desktop))

            def poll():
                x, y, pressed, over_desktop = pointer(desktop)
                clicked = pressed and not poll.was_pressed
                poll.was_pressed = pressed
                if clicked and over_desktop:
                    island.desktop_clicked()
                for pond in ponds:
                    pond.relay(x, y, over_desktop, clicked)
                if overlay:
                    overlay.settle()

            poll.was_pressed = False

            def throttle():
                windows = app_windows(found_monitors)
                for pond in ponds:
                    pond.throttle(covered(windows, pond.screen_area()))

            def watch():
                """Start over if the monitors changed, or Explorer restarted (taking our windows
                with it); back behind the icons if they were moved."""
                if monitors() != found_monitors:
                    return stop("the monitors changed")
                if not all(IsWindow(pond.hwnd) for pond in ponds):
                    return stop("Explorer restarted")
                if not desktop.alive() or any(GetParent(pond.hwnd) != desktop.parent for pond in ponds):
                    try:
                        desktop.find()
                    except RuntimeError:
                        return  # Explorer isn't back yet
                    state["progman"] = desktop.progman
                    for pond in ponds:
                        pond.reattach(desktop)
                    icons.apply()

            def start():
                ui.every(POLL_MS, poll)
                ui.every(COVERAGE_MS, throttle)
                ui.every(RECONCILE_MS, layout.reconcile)
                ui.every(RELOWER_S * 1000, watch)
                start_stats()
                island.start()

            ui.call(start)
            if stop_event:
                threading.Thread(target=wait_for_stop, daemon=True).start()

    stats = Stats()

    def start_stats():
        """Push the readings to every page once a second (on the GUI thread)."""
        def push():
            if stats.latest:
                script = f"window.wallpaperStats && wallpaperStats({json.dumps(stats.latest)})"
                for view in views:
                    if view.native:
                        run_page_js(view.native, script)
        ui.every(1000, push)

    def ready(windows):
        """Wait until each window has loaded its blank page; False (and quit) if one never does.
        Right after logging in WebView2 can take a minute or more to start, so this is patient,
        unless it says it failed."""
        started, waited = time.monotonic(), False
        for window in windows:
            while not window.events.loaded.wait(0.5) and not failures.message:
                if time.monotonic() - started > 300:
                    break
                if time.monotonic() - started > 30 and not waited:
                    print("Waiting for WebView2 to start...", file=sys.stderr)
                    waited = True
            if not window.events.loaded.is_set():
                if failures.message and "0x800700AA" in failures.message:
                    print("WebView2's profile is still in use, most likely by a wallpaper that was ended "
                          "abruptly: wait a minute, or end its msedgewebview2.exe in Task Manager.", file=sys.stderr)
                else:
                    print("WebView2 didn't start; is the WebView2 Runtime installed? " + WEBVIEW2_URL, file=sys.stderr)
                stop()
                return False
        if webview.renderer != "edgechromium":
            print("This needs Microsoft Edge WebView2, not Internet Explorer: install the runtime from "
                  + WEBVIEW2_URL, file=sys.stderr)
            stop()
            return False
        return True

    def stop(reason=None):
        """Close every window, which ends webview.start(); with a reason, start over after."""
        state["stopping"] = True
        if reason and not state["restart"]:
            state["restart"] = reason
        import System.Windows.Forms as WinForms

        if ui:
            ui.later(WinForms.Application.Exit)
        else:
            for window in list(webview.windows):
                threading.Thread(target=guarded(window.destroy), daemon=True).start()
        return False

    def wait_for_stop():
        WaitForSingleObject(stop_event, INFINITE)
        if not state["stopping"]:
            stop()

    # Ctrl+C, or the console closing: stop for good (pywebview ends its loop on Ctrl+C too).
    def on_console(_event):
        state["stopping"] = True
        # Closing the console ends the process right after this: show the icons first.
        if state.get("icons"):
            state["icons"].restore()
        return False

    global _console_handler
    _console_handler = HANDLER_ROUTINE(on_console)
    SetConsoleCtrlHandler(_console_handler, True)
    failures = WebView2Failures()
    logging.getLogger("pywebview").addHandler(failures)

    try:
        webview.start(setup, gui="edgechromium", private_mode=False, storage_path=str(DATA / "WebView2"))
    finally:
        if state.get("icons"):
            state["icons"].restore()

    if not state["stopping"] and state.get("progman"):
        # The windows closed by themselves: Explorer may have restarted and taken them along. If a
        # new desktop turns up, start over on it (at logoff none does).
        for _ in range(60):
            progman = FindWindowEx(None, None, "Progman", None)
            if progman and progman != state["progman"]:
                state["restart"] = "Explorer restarted"
                break
            time.sleep(0.5)
    if state["restart"]:
        print(f"Starting over: {state['restart']}", file=sys.stderr)
        # Once Explorer is back, if it went away.
        for _ in range(60):
            if FindWindowEx(None, None, "Progman", None) and FindWindowEx(None, None, "Shell_TrayWnd", None):
                break
            time.sleep(0.5)
        restart()


_console_handler = None


if __name__ == "__main__":
    sys.exit(main())
