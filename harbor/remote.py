"""The laptop as something a phone can steer: sound, slides, clipboard and power.

Only the keys listed here can ever be pressed. Harbor never types text and never runs commands.
Everything is asked of Windows directly, so nothing has to be installed.
"""

import ctypes
import ipaddress
import subprocess
import sys
import threading
import time

import psutil

DELAY = 60  # Seconds to change your mind before the laptop shuts down.
LONGEST = 20000
SESSION = 600  # One line of history covers ten minutes of remote use.

MEDIA = dict(play=0xB3, next=0xB0, previous=0xB1)
# Page Down and Page Up, like the small remotes made for slides.
SLIDES = dict(forward=0x22, back=0x21)
# B blacks out a slideshow. Anywhere else it would type a letter.
BLACK = 0x42
KEYS = {**MEDIA, **SLIDES, "black": BLACK}


class Refused(Exception):
    """Something the person can act on. The text is shown on the phone."""


def windows():
    return sys.platform == "win32"


def library(name):
    return ctypes.WinDLL(name, use_last_error=True)


# Keys


def unlocked():
    """Windows hides the screen's desktop from every program while it is locked."""
    user = library("user32")
    user.OpenInputDesktop.restype = ctypes.c_void_p
    user.CloseDesktop.argtypes = [ctypes.c_void_p]
    desktop = user.OpenInputDesktop(0, False, 0x0100)
    if desktop:
        user.CloseDesktop(desktop)
    return bool(desktop)


def full_screen():
    """Whether the window in front covers its whole screen, like a slideshow does."""
    from ctypes import wintypes

    class Monitor(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("whole", wintypes.RECT),
            ("work", wintypes.RECT), ("flags", wintypes.DWORD),
        ]

    user = library("user32")
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user.MonitorFromWindow.restype = wintypes.HMONITOR
    user.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(Monitor)]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    window, name = user.GetForegroundWindow(), ctypes.create_unicode_buffer(64)
    if not window:
        return False
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    if user.GetWindowLongW(window, -16) & 0xC00000 == 0xC00000:
        return False  # It has a title bar, so it is only maximised.
    user.GetClassNameW(window, name, 64)
    if name.value in ("Progman", "WorkerW"):  # The empty desktop is full screen too.
        return False
    box, monitor = wintypes.RECT(), Monitor(size=ctypes.sizeof(Monitor))
    if not user.GetWindowRect(window, ctypes.byref(box)) or not user.GetMonitorInfoW(
        user.MonitorFromWindow(window, 2), ctypes.byref(monitor)
    ):
        return False
    whole = monitor.whole
    return (
        box.left <= whole.left and box.top <= whole.top
        and box.right >= whole.right and box.bottom >= whole.bottom
    )


def press(name):
    from ctypes import wintypes

    class Key(ctypes.Structure):
        _fields_ = [
            ("code", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD), ("extra", ctypes.c_void_p),
        ]

    class Any(ctypes.Union):
        # Windows checks the size of the largest kind of input, which is the mouse.
        _fields_ = [("key", Key), ("room", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

    class Input(ctypes.Structure):
        _fields_ = [("kind", wintypes.DWORD), ("any", Any)]

    code = KEYS[name]
    if not unlocked():
        raise Refused("The laptop is locked. Unlock it first.")
    if code == BLACK and not full_screen():
        raise Refused("Start the slideshow on the laptop first.")
    user = library("user32")
    # The keyboard decides what Page Down means when Num Lock is on. This says which one it is.
    flags = 0 if code == BLACK else 1
    events = (Input * 2)(*(
        Input(1, Any(key=Key(code, user.MapVirtualKeyW(code, 0), flags | up, 0, None)))
        for up in (0, 2)
    ))
    if user.SendInput(2, events, ctypes.sizeof(Input)) != 2:
        raise Refused("Windows did not accept that. Click the window on the laptop once.")


# Sound


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


def sound(level=None, muted=None):
    """The volume from 0 to 100 and whether it is muted, after an optional change.

    None when the laptop has no speaker or headphones.
    """
    com = library("ole32")
    com.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(GUID)]
    com.CoCreateInstance.argtypes = [
        ctypes.POINTER(GUID), ctypes.c_void_p, ctypes.c_uint32,
        ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p),
    ]

    def guid(text):
        value = GUID()
        com.CLSIDFromString(text, ctypes.byref(value))
        return value

    def call(thing, place, *values, kinds=()):
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, *kinds)(table[place])(thing, *values)

    pointer, number = ctypes.c_void_p, ctypes.c_uint32
    opened, started = [], com.CoInitializeEx(None, 0)
    try:
        finder, device, control = pointer(), pointer(), pointer()
        if com.CoCreateInstance(
            ctypes.byref(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,
            ctypes.byref(guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(finder),
        ) < 0:
            return None
        opened.append(finder)
        if call(finder, 4, 0, 1, ctypes.byref(device), kinds=(number, number, pointer)) < 0:
            return None
        opened.append(device)
        if call(
            device, 3, ctypes.byref(guid("{5CDF2C82-841E-4546-9722-0CF74078229A}")), 1, None,
            ctypes.byref(control), kinds=(pointer, number, pointer, pointer),
        ) < 0:
            return None
        opened.append(control)
        if level is not None:
            if call(control, 7, level / 100, None, kinds=(ctypes.c_float, pointer)) < 0:
                return None
        if muted is not None:
            call(control, 14, int(muted), None, kinds=(ctypes.c_int, pointer))
        now, quiet = ctypes.c_float(), ctypes.c_int()
        if call(control, 9, ctypes.byref(now), kinds=(pointer,)) < 0:
            return None
        call(control, 15, ctypes.byref(quiet), kinds=(pointer,))
        return dict(volume=round(now.value * 100), muted=bool(quiet.value))
    finally:
        for thing in reversed(opened):
            call(thing, 2)
        if started >= 0:
            com.CoUninitialize()


# Clipboard


class Board:
    """Windows' clipboard, open for a moment. Another program may hold it, so ask a few times."""

    def __enter__(self):
        pointer = ctypes.c_void_p
        self.user, self.kernel = user, kernel = library("user32"), library("kernel32")
        user.CreateWindowExW.restype = pointer
        user.CreateWindowExW.argtypes = [
            ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32,
            *[ctypes.c_int] * 4, *[pointer] * 4,
        ]
        user.OpenClipboard.argtypes = user.DestroyWindow.argtypes = [pointer]
        user.GetClipboardData.restype = kernel.GlobalAlloc.restype = kernel.GlobalLock.restype = pointer
        user.SetClipboardData.argtypes = [ctypes.c_uint32, pointer]
        kernel.GlobalAlloc.argtypes = [ctypes.c_uint32, ctypes.c_size_t]
        kernel.GlobalLock.argtypes = kernel.GlobalUnlock.argtypes = [pointer]
        kernel.GlobalFree.argtypes = kernel.GlobalSize.argtypes = [pointer]
        kernel.GlobalSize.restype = ctypes.c_size_t
        # Windows gives the clipboard to a window. This one is never shown.
        self.window = user.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, -3, None, None, None)
        for _ in range(10):
            if user.OpenClipboard(self.window):
                return self
            time.sleep(0.05)
        user.DestroyWindow(self.window)
        raise Refused("Another program is using the clipboard. Try again.")

    def __exit__(self, *_):
        self.user.CloseClipboard()
        self.user.DestroyWindow(self.window)


def copied():
    """The text on the laptop's clipboard, unless its program asked for it to stay private."""
    with Board() as board:
        for mark in ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore"):
            if board.user.IsClipboardFormatAvailable(board.user.RegisterClipboardFormatW(mark)):
                raise Refused("A password app marked this as private, so Harbor leaves it on the laptop.")
        handle = board.user.GetClipboardData(13)
        if not handle:
            return ""
        size, place = board.kernel.GlobalSize(handle), board.kernel.GlobalLock(handle)
        if not place:
            return ""
        try:
            text = ctypes.string_at(place, size)
        finally:
            board.kernel.GlobalUnlock(handle)
    text = text.decode("utf-16-le", "replace").split("\0", 1)[0]
    if len(text) > LONGEST:
        raise Refused("That text is too long to fetch. Copy a shorter part.")
    return text


def copy(text):
    data = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
    with Board() as board:
        handle = board.kernel.GlobalAlloc(2, len(data))
        place = handle and board.kernel.GlobalLock(handle)
        if not place:
            raise Refused("The laptop is out of memory.")
        ctypes.memmove(place, data, len(data))
        board.kernel.GlobalUnlock(handle)
        board.user.EmptyClipboard()
        if not board.user.SetClipboardData(13, handle):
            board.kernel.GlobalFree(handle)
            raise Refused("Windows did not accept the text. Try again.")


# Power


def standby():
    """How this laptop sleeps: "old", "modern", or "" when it cannot."""
    room = ctypes.create_string_buffer(256)
    if not library("powrprof").GetPwrCapabilities(room):
        return ""
    if room.raw[20]:  # AoAc, also called Modern Standby. The older kinds are off on these.
        return "modern"
    return "old" if any(room.raw[3:6]) else ""


def allow():
    """Windows wants a program to say that it means to use power controls."""
    from ctypes import wintypes

    class Privilege(ctypes.Structure):
        _pack_ = 4
        _fields_ = [("count", wintypes.DWORD), ("id", ctypes.c_int64), ("on", wintypes.DWORD)]

    security, kernel = library("advapi32"), library("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int64)]
    security.AdjustTokenPrivileges.argtypes = [
        wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(Privilege), wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
    ]
    key, value = wintypes.HANDLE(), ctypes.c_int64()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 0x28, ctypes.byref(key)):
        return
    try:
        if security.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(value)):
            security.AdjustTokenPrivileges(key, False, ctypes.byref(Privilege(1, value.value, 2)), 0, None, None)
    finally:
        kernel.CloseHandle(key)


def sleep():
    """Never forced, and never hibernation."""
    if standby() == "modern":
        # Windows has no sleep call for these laptops. They sleep when the screen goes off.
        user = library("user32")
        user.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_size_t, ctypes.c_ssize_t]
        user.GetDesktopWindow.restype = ctypes.c_void_p
        user.DefWindowProcW(user.GetDesktopWindow(), 0x0112, 0xF170, 2)
        return
    allow()
    if not library("powrprof").SetSuspendState(False, False, False):
        raise OSError("Windows refused to sleep")


def off():
    """A normal shutdown. Without a delay Windows never forces open programs to close."""
    subprocess.run(
        ["shutdown.exe", "/s", "/t", "0"], check=True, timeout=20, capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def warn(name, seconds):
    """Tell whoever sits at the laptop. True when they want to keep it on."""
    user = library("user32")
    user.MessageBoxTimeoutW.argtypes = [
        ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint16, ctypes.c_uint32,
    ]
    text = f"{name} is shutting down this laptop in {seconds} seconds.\n\nPress Cancel to keep it on."
    # OK and Cancel, a warning sign, Cancel chosen, in front of everything.
    return user.MessageBoxTimeoutW(None, text, "Harbor", 0x1 | 0x30 | 0x100 | 0x10000 | 0x40000, 0, seconds * 1000) == 2


def addresses():
    """The network cards a wake-up call can be sent to."""
    found = []
    for name, rows in psutil.net_if_addrs().items():
        card = next((r.address for r in rows if r.family == psutil.AF_LINK), "").replace("-", ":").lower()
        home = any(
            r.family == 2 and ipaddress.ip_address(r.address).is_private
            and not ipaddress.ip_address(r.address).is_link_local
            and not ipaddress.ip_address(r.address).is_loopback
            for r in rows
        )
        if home and len(card) == 17 and card != "00:00:00:00:00:00" and not name.startswith("vEthernet"):
            found.append(card)
    return found[:4]


class Power:
    """One planned shutdown or sleep at a time. It can be called off until the last second."""

    def __init__(self, acts, log, busy=lambda: False):
        self.acts, self.log, self.busy = acts, log, busy
        self.lock, self.plan = threading.Lock(), None

    def until(self):
        plan = self.plan
        return max(0, round(plan["at"] - time.monotonic())) if plan and plan["op"] == "off" else None

    def start(self, op, name, delay=None):
        delay = (DELAY if op == "off" else 2) if delay is None else delay
        with self.lock:
            if self.plan:
                raise Refused("The laptop is already shutting down or going to sleep.")
            if self.busy():
                raise Refused("Harbor is installing an update. Try again in a few minutes.")
            plan = self.plan = dict(op=op, at=time.monotonic() + delay, stop=threading.Event())
        threading.Thread(target=self.run, args=(plan, delay), daemon=True).start()
        if op == "off":
            threading.Thread(target=self.ask, args=(plan, name, delay), daemon=True).start()

    def ask(self, plan, name, delay):
        try:
            if self.acts["warn"](name, delay):
                self.cancel(plan)
        except (OSError, AttributeError):
            self.log.warning("Could not show the shutdown message.")

    def cancel(self, only=None):
        with self.lock:
            plan = self.plan
            if not plan or (only and plan is not only):
                return False
            self.plan = None
            plan["stop"].set()
            return True

    def run(self, plan, delay):
        if plan["stop"].wait(delay):
            return
        with self.lock:
            if self.plan is not plan:
                return
            self.plan = None
        try:
            self.acts[plan["op"]]()
        except (OSError, subprocess.SubprocessError):
            self.log.warning("Windows did not accept the power request.")


def tools():
    """What this laptop offers a phone. Older phones ignore the names they don't know."""
    if not windows():
        return []
    return ["ring", "lock", "media", "slides", "clipboard", "off", *(["sleep"] if standby() else [])]
