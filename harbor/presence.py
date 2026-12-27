"""Ask Windows to confirm that the person at this PC is its signed-in user."""

import ctypes
import time
from ctypes import wintypes

VERIFIER = "Windows.Security.Credentials.UI.UserConsentVerifier"
STATICS = "af4f3f91-564c-4ddc-b8b5-973447627c65"
INTEROP = "39e050c3-4e74-441a-8dc0-b81104df949c"
ASYNC = "00000036-0000-0000-c000-000000000046"
# IAsyncOperation<UserConsentVerificationResult>, derived from its type name.
RESULT = "fd596ffd-2318-558f-9dbe-d21df43764a5"
AVAILABLE, BUSY = 0, 4
VERIFIED, CANCELED = 0, 6
WAIT = 180


class Refused(Exception):
    """Windows did not confirm the user. The text is safe to show."""


class Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    def __init__(self, text):
        import uuid

        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


def check(code):
    if code < 0:
        raise OSError(f"Windows sign-in check failed ({code & 0xFFFFFFFF:#010x})")


def method(pointer, slot, *kinds):
    """Bind one entry of a COM object's function table."""
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    call = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *kinds)(table[slot])

    def run(*values):
        check(call(pointer, *values))

    return run


def release(pointer):
    if pointer:
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(pointer)


class Hello:
    """Windows Hello: a PIN, fingerprint or face, checked by Windows itself."""

    def __init__(self):
        self.api = ctypes.WinDLL("combase")
        self.api.WindowsCreateString.argtypes = [
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.api.WindowsDeleteString.argtypes = [ctypes.c_void_p]
        self.api.RoGetActivationFactory.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(Guid),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        for name in ("WindowsCreateString", "RoGetActivationFactory", "RoInitialize"):
            getattr(self.api, name).restype = ctypes.c_long
        self.api.RoUninitialize.restype = None

    def __enter__(self):
        check(self.api.RoInitialize(1))
        return self

    def __exit__(self, *_):
        self.api.RoUninitialize()

    def text(self, value):
        found = ctypes.c_void_p()
        check(self.api.WindowsCreateString(value, len(value), ctypes.byref(found)))
        return found

    def factory(self, kind):
        name, found = self.text(VERIFIER), ctypes.c_void_p()
        try:
            check(
                self.api.RoGetActivationFactory(
                    name, ctypes.byref(Guid(kind)), ctypes.byref(found)
                )
            )
        finally:
            self.api.WindowsDeleteString(name)
        return found

    def finish(self, operation, wait):
        """Wait for an answer. Anything but a completed operation is an error."""
        info = ctypes.c_void_p()
        method(operation, 0, ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p))(
            ctypes.byref(Guid(ASYNC)), ctypes.byref(info)
        )
        try:
            status = ctypes.c_int()
            read = method(info, 7, ctypes.POINTER(ctypes.c_int))
            until = time.monotonic() + wait
            read(ctypes.byref(status))
            while status.value == 0:
                if time.monotonic() > until:
                    method(info, 9)()
                    raise Refused("Windows did not get an answer in time. Try again.")
                time.sleep(0.05)
                read(ctypes.byref(status))
            if status.value != 1:
                raise OSError("Windows sign-in check did not finish")
            answer = ctypes.c_int(-1)
            method(operation, 8, ctypes.POINTER(ctypes.c_int))(ctypes.byref(answer))
            return answer.value
        finally:
            release(info)

    def available(self):
        factory, operation = self.factory(STATICS), ctypes.c_void_p()
        try:
            method(factory, 6, ctypes.POINTER(ctypes.c_void_p))(ctypes.byref(operation))
            return self.finish(operation, 10)
        finally:
            release(operation)
            release(factory)

    def ask(self, window, message):
        factory, operation = self.factory(INTEROP), ctypes.c_void_p()
        text = self.text(message)
        try:
            method(
                factory,
                6,
                wintypes.HWND,
                ctypes.c_void_p,
                ctypes.POINTER(Guid),
                ctypes.POINTER(ctypes.c_void_p),
            )(window, text, ctypes.byref(Guid(RESULT)), ctypes.byref(operation))
            return self.finish(operation, WAIT)
        finally:
            self.api.WindowsDeleteString(text)
            release(operation)
            release(factory)


class Prompt(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("parent", wintypes.HWND),
        ("message", wintypes.LPCWSTR),
        ("caption", wintypes.LPCWSTR),
        ("banner", wintypes.HBITMAP),
    ]


def same_user(token):
    """Compare a sign-in with the account that runs Harbor."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    security.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    security.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    security.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    def owner(handle):
        found = ctypes.create_string_buffer(256)
        size = wintypes.DWORD()
        if not security.GetTokenInformation(handle, 1, found, 256, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return found

    mine = wintypes.HANDLE()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(mine)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        left, right = owner(mine), owner(token)
        sids = [ctypes.cast(x, ctypes.POINTER(ctypes.c_void_p))[0] for x in (left, right)]
        return bool(security.EqualSid(*sids))
    finally:
        kernel.CloseHandle(mine)


def signs_in(user, domain, password):
    """Check a password with Windows. Accounts without one are refused."""
    if not password.value:
        return False
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    security.LogonUserW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    token = wintypes.HANDLE()
    if not security.LogonUserW(user, domain or None, password, 2, 0, ctypes.byref(token)):
        return False
    try:
        return same_user(token)
    finally:
        kernel = ctypes.WinDLL("kernel32")
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(token)


def ask_password(window, message):
    """Use the Windows password dialog on PCs without a PIN."""
    dialog = ctypes.WinDLL("credui", use_last_error=True)
    ole = ctypes.WinDLL("ole32")
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    dialog.CredUIPromptForWindowsCredentialsW.argtypes = [
        ctypes.POINTER(Prompt),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.ULONG),
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.ULONG),
        ctypes.POINTER(wintypes.BOOL),
        wintypes.DWORD,
    ]
    dialog.CredUIPromptForWindowsCredentialsW.restype = wintypes.DWORD
    sizes = ctypes.POINTER(wintypes.DWORD)
    dialog.CredUnPackAuthenticationBufferW.argtypes = [
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.LPWSTR,
        sizes,
        wintypes.LPWSTR,
        sizes,
        wintypes.LPWSTR,
        sizes,
    ]
    info = Prompt(ctypes.sizeof(Prompt), window, message, "Harbor", None)
    package, packed, length = wintypes.ULONG(), ctypes.c_void_p(), wintypes.ULONG()
    # 0x200: offer only the person who is signed in to Windows now.
    code = dialog.CredUIPromptForWindowsCredentialsW(
        ctypes.byref(info),
        0,
        ctypes.byref(package),
        None,
        0,
        ctypes.byref(packed),
        ctypes.byref(length),
        None,
        0x200,
    )
    if code == 1223:
        return False
    if code:
        raise Refused("Windows could not show its password check. Nothing was changed.")
    user, domain, password = (ctypes.create_unicode_buffer(514) for _ in range(3))
    counts = [wintypes.DWORD(514) for _ in range(3)]
    try:
        if not dialog.CredUnPackAuthenticationBufferW(
            1,
            packed,
            length,
            user,
            ctypes.byref(counts[0]),
            domain,
            ctypes.byref(counts[1]),
            password,
            ctypes.byref(counts[2]),
        ) or not signs_in(user.value, domain.value, password):
            raise Refused(
                "Windows did not accept that password. If you sign in to Windows without "
                "one, add a password in Windows Settings → Accounts → Sign-in options first."
            )
        return True
    finally:
        ctypes.memset(password, 0, ctypes.sizeof(password))
        ctypes.memset(packed, 0, length.value)
        ole.CoTaskMemFree(packed)


def confirm(window, message):
    """Return True once Windows confirms the user, or False if they cancel."""
    try:
        with Hello() as hello:
            ready = hello.available()
            if ready == BUSY:
                raise Refused("The Windows sign-in check is busy. Try again in a moment.")
            if ready == AVAILABLE:
                answer = hello.ask(window, message)
                if answer == CANCELED:
                    return False
                if answer != VERIFIED:
                    raise Refused("Windows could not confirm that it’s you. Try again.")
                return True
    except OSError:
        pass  # Without Windows Hello, the account password is asked instead.
    return ask_password(window, message)
