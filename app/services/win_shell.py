"""Small Windows helpers for the "Watch on your phone" features.

- own_executable(): the program file of this process, which is what Windows Firewall
  sees listening (a venv's python.exe starts the real Python and exits).
- native_architecture(): amd64, arm64 or x86, even for a Python running under emulation.
- run_elevated(): run a program as administrator. Windows asks the person first with its
  "Do you want to allow this app to make changes to your device?" prompt.
- hold_read_only(): keep a file open so no other program can change it, for example while
  an installer that was checked a moment ago runs with administrator rights.

Everything here is safe to import on macOS and Linux; the functions raise or fall back there.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import platform
import sys
from collections.abc import Callable, Iterator
from ctypes import wintypes

ERROR_CANCELLED = 1223  # the person clicked No on the Windows permission prompt
_WAIT_OBJECT_0 = 0x0
_WAIT_TIMEOUT = 0x102
_INFINITE = 0xFFFFFFFF
_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SEE_MASK_NOASYNC = 0x00000100
_COINIT_APARTMENTTHREADED = 0x2
_COINIT_DISABLE_OLE1DDE = 0x4
_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_OPEN_EXISTING = 3
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

_MACHINES = {0x8664: "amd64", 0xAA64: "arm64", 0x014C: "x86"}


class ElevationCancelled(Exception):
    """The person clicked No when Windows asked for permission."""


class _ShellExecuteInfo(ctypes.Structure):
    """SHELLEXECUTEINFOW from shellapi.h."""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def _kernel32() -> ctypes.WinDLL:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    return kernel32


def own_executable() -> str:
    """Return the full path of the program running this process.

    In a virtual environment on Windows, .venv\\Scripts\\python.exe starts the real Python
    (for example ...\\Python313\\python.exe), and that program is the one listening for
    connections, so it's the one Windows Firewall rules must name.
    """
    if sys.platform == "win32":
        with contextlib.suppress(AttributeError, OSError):
            kernel32 = _kernel32()
            size = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(kernel32.GetCurrentProcess(), 0, buffer, ctypes.byref(size)):
                return buffer.value
    return sys.executable


def native_architecture() -> str | None:
    """Return "amd64", "arm64" or "x86" for this PC's processor, or None if unknown."""
    if sys.platform == "win32":
        with contextlib.suppress(AttributeError, OSError):
            kernel32 = _kernel32()
            is_wow64_process2 = kernel32.IsWow64Process2  # Windows 10 1709 and later
            is_wow64_process2.argtypes = (
                wintypes.HANDLE,
                ctypes.POINTER(wintypes.USHORT),
                ctypes.POINTER(wintypes.USHORT),
            )
            is_wow64_process2.restype = wintypes.BOOL
            process_machine = wintypes.USHORT()
            native_machine = wintypes.USHORT()
            if is_wow64_process2(
                kernel32.GetCurrentProcess(), ctypes.byref(process_machine), ctypes.byref(native_machine)
            ):
                return _MACHINES.get(native_machine.value)
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64"):
        return "amd64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    if machine in ("x86", "i386", "i686"):
        return "x86"
    return None


def _shell_execute_and_wait(
    verb: str,
    program: str,
    parameters: str,
    timeout_seconds: float,
    show_window: bool,
    on_started: Callable[[], None] | None,
) -> int:
    """ShellExecuteEx program with verb, wait for it to exit, and return its exit code."""
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = (ctypes.POINTER(_ShellExecuteInfo),)
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    ole32.CoInitializeEx.restype = ctypes.c_long
    kernel32 = _kernel32()

    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(_ShellExecuteInfo)
    info.fMask = _SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_NOASYNC
    # Windows shows its permission prompt straight away only when it's asked on behalf of
    # the window the person is using; otherwise it can wait as a flashing taskbar button.
    info.hwnd = user32.GetForegroundWindow()
    info.lpVerb = verb
    info.lpFile = program
    info.lpParameters = parameters
    info.nShow = 1 if show_window else 0  # SW_SHOWNORMAL or SW_HIDE

    # ShellExecuteEx can use COM, so initialize it for this (worker) thread.
    initialized = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED | _COINIT_DISABLE_OLE1DDE) in (0, 1)
    try:
        if not shell32.ShellExecuteExW(ctypes.byref(info)):
            error = ctypes.get_last_error()
            if error == ERROR_CANCELLED:
                raise ElevationCancelled()
            raise ctypes.WinError(error)
    finally:
        if initialized:
            ole32.CoUninitialize()

    if not info.hProcess:
        raise OSError("Windows started the program but didn't return it, so its result is unknown.")
    try:
        if on_started is not None:
            on_started()
        timeout_ms = _INFINITE if timeout_seconds <= 0 else int(timeout_seconds * 1000)
        if kernel32.WaitForSingleObject(info.hProcess, timeout_ms) == _WAIT_TIMEOUT:
            raise TimeoutError(f"{os.path.basename(program)} didn't finish within {int(timeout_seconds)} seconds.")
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)


def run_elevated(
    program: str,
    parameters: str,
    *,
    timeout_seconds: float = 600,
    show_window: bool = False,
    on_started: Callable[[], None] | None = None,
) -> int:
    """Run program as administrator, wait for it, and return its exit code.

    Blocks while Windows asks for permission, so call it from a worker thread. on_started runs
    once the person has said yes and the program is running.
    Raises ElevationCancelled if the person clicks No, TimeoutError, or OSError.
    """
    if sys.platform != "win32":
        raise OSError("Running a program as administrator is only supported on Windows.")
    return _shell_execute_and_wait("runas", program, parameters, timeout_seconds, show_window, on_started)


@contextlib.contextmanager
def hold_read_only(path: str) -> Iterator[None]:
    """Keep path open so other programs can read it but can't change, replace or delete it."""
    if sys.platform != "win32":
        yield
        return
    kernel32 = _kernel32()
    handle = kernel32.CreateFileW(path, _GENERIC_READ, _FILE_SHARE_READ, None, _OPEN_EXISTING, 0, None)
    if not handle or handle == _INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel32.CloseHandle(handle)


def powershell_exe() -> str:
    """Return the path of Windows PowerShell 5.1, which comes with Windows 10 and 11."""
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    return os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def powershell_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for running Windows PowerShell 5.1 from this process.

    PSModulePath is left out: when it comes from PowerShell 7, Windows PowerShell tries to load
    PowerShell 7's modules and fails ("the module could not be loaded"). Without it, Windows
    PowerShell uses its own default.
    """
    env = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
    env.update(extra or {})
    return env


def encode_powershell(script: str) -> str:
    """Encode a script for powershell.exe -EncodedCommand (Base64 of UTF-16LE)."""
    import base64

    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def quote_powershell(value: str) -> str:
    """Return value as a single-quoted PowerShell string literal."""
    return "'" + value.replace("'", "''") + "'"
