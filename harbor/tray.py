"""Harbor's icon next to the Windows clock, for when the dashboard is closed."""

import ctypes
import threading
from ctypes import wintypes as w

NOTICE = 0x8001  # Our own message: something happened to the icon.
RESULT = ctypes.c_ssize_t
HANDLER = ctypes.WINFUNCTYPE(RESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class Kind(ctypes.Structure):
    _fields_ = [
        ("style", w.UINT),
        ("handler", HANDLER),
        ("extra", ctypes.c_int),
        ("more", ctypes.c_int),
        ("instance", w.HINSTANCE),
        ("icon", w.HICON),
        ("cursor", w.HANDLE),
        ("brush", w.HBRUSH),
        ("menu", w.LPCWSTR),
        ("name", w.LPCWSTR),
    ]


class Icon(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("window", w.HWND),
        ("id", w.UINT),
        ("flags", w.UINT),
        ("message", w.UINT),
        ("icon", w.HICON),
        ("tip", w.WCHAR * 128),
        ("state", w.DWORD),
        ("mask", w.DWORD),
        ("info", w.WCHAR * 256),
        ("version", w.UINT),
        ("title", w.WCHAR * 64),
        ("look", w.DWORD),
        ("guid", ctypes.c_ubyte * 16),
        ("balloon", w.HICON),
    ]


def library():
    user = ctypes.WinDLL("user32", use_last_error=True)
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    user.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user.DefWindowProcW.restype = RESULT
    user.CreateWindowExW.argtypes = [
        w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4,
        w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
    ]
    user.CreateWindowExW.restype = w.HWND
    user.LoadImageW.argtypes = [
        w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT,
    ]
    user.LoadImageW.restype = w.HANDLE
    user.LoadIconW.argtypes = [w.HINSTANCE, ctypes.c_void_p]
    user.LoadIconW.restype = w.HICON
    user.CreatePopupMenu.restype = w.HMENU
    user.AppendMenuW.argtypes = [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]
    user.TrackPopupMenu.argtypes = [
        w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID,
    ]
    user.DestroyMenu.argtypes = [w.HMENU]
    user.DestroyWindow.argtypes = [w.HWND]
    user.SetForegroundWindow.argtypes = [w.HWND]
    user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    shell.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(Icon)]
    return user, shell


class Tray:
    """Runs in its own thread. Choices go to `choose`, which must not block."""

    def __init__(self, tip, image, menu, choose):
        self.tip, self.image, self.menu, self.choose = tip, image, menu, choose
        self.window = None
        self.shown = False
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        """Return whether Windows accepted the icon."""
        self.thread.start()
        self.ready.wait(5)
        return self.shown

    def close(self):
        if self.window:
            self.user.PostMessageW(self.window, 0x10, 0, 0)
            self.thread.join(3)

    def run(self):
        try:
            self.user, self.shell = library()
            self.handler = HANDLER(self.handle)  # Windows keeps only an address.
            kind = Kind(handler=self.handler, name=f"HarborTray{id(self)}")
            self.user.RegisterClassW(ctypes.byref(kind))
            # Windows announces a restarted taskbar, which has lost every icon.
            self.restarted = self.user.RegisterWindowMessageW("TaskbarCreated")
            self.window = self.user.CreateWindowExW(
                0, kind.name, "Harbor", 0, 0, 0, 0, 0, None, None, None, None
            )
            if self.window:
                self.shown = self.add()
        except OSError:
            pass
        self.ready.set()
        message = w.MSG()
        while self.window and self.user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self.user.DispatchMessageW(ctypes.byref(message))

    def add(self):
        picture = self.image and self.user.LoadImageW(None, str(self.image), 1, 0, 0, 0x50)
        self.icon = Icon(
            size=ctypes.sizeof(Icon),
            window=self.window,
            id=1,
            flags=7,
            message=NOTICE,
            icon=picture or self.user.LoadIconW(None, 32512),
            tip=self.tip,
        )
        return bool(self.shell.Shell_NotifyIconW(0, ctypes.byref(self.icon)))

    def handle(self, window, message, first, second):
        if message == NOTICE:
            if second & 0xFFFF == 0x202:  # Left button released.
                self.choose(self.menu[0][0])
            elif second & 0xFFFF == 0x205:  # Right button released.
                self.ask(window)
            return 0
        if message == self.restarted:
            self.add()
            return 0
        if message == 0x10:
            self.shell.Shell_NotifyIconW(2, ctypes.byref(self.icon))
            self.user.DestroyWindow(window)
            return 0
        if message == 2:
            self.user.PostQuitMessage(0)
            return 0
        return self.user.DefWindowProcW(window, message, first, second)

    def ask(self, window):
        menu = self.user.CreatePopupMenu()
        for number, (_, text) in enumerate(self.menu, 1):
            self.user.AppendMenuW(menu, 0, number, text)
        place = w.POINT()
        self.user.GetCursorPos(ctypes.byref(place))
        # Without this, the menu stays open when the owner clicks elsewhere.
        self.user.SetForegroundWindow(window)
        chosen = self.user.TrackPopupMenu(menu, 0x182, place.x, place.y, 0, window, None)
        self.user.DestroyMenu(menu)
        if chosen:
            self.choose(self.menu[chosen - 1][0])
