"""Set up Tailscale so people can watch TeleFlix on their phone away from home.

Tailscale (https://tailscale.com) connects a person's own devices privately, wherever they
are. This module checks whether it's installed and signed in, installs it on Windows (the
official, signed installer from pkgs.tailscale.com, after Windows asks the person for
permission), and starts the sign-in.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.services import win_shell

logger = logging.getLogger(__name__)

PACKAGES_URL = "https://pkgs.tailscale.com/stable/"
DOWNLOAD_PAGE_URL = "https://tailscale.com/download"
IOS_APP_URL = "https://apps.apple.com/app/tailscale/id1470499037"
ANDROID_APP_URL = "https://play.google.com/store/apps/details?id=com.tailscale.ipn"
ADMIN_MACHINES_URL = "https://login.tailscale.com/admin/machines"

_CREATE_NO_WINDOW = 0x08000000
_MSI_NAME = re.compile(r"^tailscale-setup-[0-9][0-9.]*-(amd64|arm64|x86)\.msi$")
_URL_IN_TEXT = re.compile(r"https://[^\s\"'<>]+")
_PHONE_OSES = {"ios": "iPhone or iPad", "android": "Android phone"}
# msiexec exit codes, https://learn.microsoft.com/windows/win32/msi/error-codes
_MSI_SUCCESS = {0, 3010}
# (phase, English message, code of the message in the page's language files)
_MSI_MESSAGES = {
    1602: ("cancelled", "The installation was cancelled.", "ts_install_cancelled"),
    1618: ("failed", "Another app is being installed right now. Wait a minute, then try again.", "ts_install_busy"),
    1625: ("failed", "This PC's settings don't allow installing apps. Ask whoever manages this PC.", "ts_install_policy"),
    1643: ("failed", "This PC's settings don't allow installing apps. Ask whoever manages this PC.", "ts_install_policy"),
    1644: ("failed", "This PC's settings don't allow installing apps. Ask whoever manages this PC.", "ts_install_policy"),
}

Runner = Callable[..., subprocess.CompletedProcess]


def _run_hidden(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        capture_output=True,
        timeout=timeout,
        creationflags=_CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        check=False,
    )


def find_cli(platform: str = sys.platform) -> str | None:
    """Return the path of the tailscale command-line tool, or None if Tailscale isn't installed."""
    if platform == "win32":
        program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
        candidate = os.path.join(program_files, "Tailscale", "tailscale.exe")
        if os.path.isfile(candidate):
            return candidate
    elif platform == "darwin":
        candidate = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
        if os.path.isfile(candidate):
            return candidate
    return shutil.which("tailscale")


def find_windows_app() -> str | None:
    """Return the path of Tailscale's Windows app (the icon near the clock)."""
    program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
    candidate = os.path.join(program_files, "Tailscale", "tailscale-ipn.exe")
    return candidate if os.path.isfile(candidate) else None


def windows_app_running(run: Runner = _run_hidden) -> bool:
    try:
        result = run(["tasklist", "/FI", "IMAGENAME eq tailscale-ipn.exe", "/FO", "CSV", "/NH"], timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return b"tailscale-ipn.exe" in (result.stdout or b"").lower()


def parse_status(data: Any) -> dict[str, Any]:
    """Pick what the window needs from `tailscale status --json`, tolerating missing fields."""
    data = data if isinstance(data, dict) else {}
    me = data.get("Self") if isinstance(data.get("Self"), dict) else {}
    addresses = me.get("TailscaleIPs") or data.get("TailscaleIPs") or []
    ipv4 = next((a for a in addresses if isinstance(a, str) and "." in a), None)

    account = None
    users = data.get("User") if isinstance(data.get("User"), dict) else {}
    user = users.get(str(me.get("UserID"))) if me.get("UserID") is not None else None
    if isinstance(user, dict):
        account = user.get("LoginName") or user.get("DisplayName")

    phones = []
    peers = data.get("Peer") if isinstance(data.get("Peer"), dict) else {}
    for peer in peers.values():
        if not isinstance(peer, dict):
            continue
        kind = _PHONE_OSES.get(str(peer.get("OS") or "").lower())
        if kind:
            phones.append({"name": str(peer.get("HostName") or kind), "kind": kind, "online": bool(peer.get("Online"))})
    phones.sort(key=lambda p: not p["online"])

    tailnet = data.get("CurrentTailnet") if isinstance(data.get("CurrentTailnet"), dict) else {}
    auth_url = data.get("AuthURL")
    return {
        "state": str(data.get("BackendState") or "NoState"),
        "ip": ipv4,
        "name": str(me.get("DNSName") or "").rstrip(".") or None,
        "account": account,
        "tailnet": tailnet.get("Name"),
        "auth_url": auth_url if isinstance(auth_url, str) and auth_url.startswith("https://") else None,
        "phones": phones,
    }


class TailscaleInstaller:
    """Download, check and install Tailscale on Windows, one step at a time."""

    def __init__(
        self,
        *,
        fetch_index: Callable[[], dict[str, Any]] | None = None,
        download: Callable[[str, str, Callable[[int, int], None]], None] | None = None,
        verify: Callable[[str], tuple[bool, str]] | None = None,
        elevate: Callable[..., int] | None = None,
        architecture: Callable[[], str | None] = win_shell.native_architecture,
        after_install: Callable[[], None] | None = None,
        is_installed: Callable[[], bool] = lambda: find_cli("win32") is not None,
    ) -> None:
        self._fetch_index = fetch_index or _fetch_index
        self._download = download or _download
        self._verify = verify or _verify_signature
        self._elevate = elevate or _elevate_msiexec
        self._architecture = architecture
        self._after_install = after_install
        self._is_installed = is_installed
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {"phase": "idle", "percent": 0, "message": "", "message_code": None, "message_params": {}}
        self._thread: threading.Thread | None = None

    def state(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def _set(
        self,
        phase: str,
        message: str = "",
        percent: int | None = None,
        code: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self._state = {
                "phase": phase,
                "message": message,
                "message_code": code if message else None,
                "message_params": dict(params or {}) if message else {},
                "percent": self._state.get("percent", 0) if percent is None else percent,
            }

    def start(self) -> bool:
        with self._lock:
            if self._state["phase"] in ("preparing", "downloading", "verifying", "waiting_for_permission", "installing"):
                return False
            self._state = {"phase": "preparing", "message": "", "message_code": None, "message_params": {}, "percent": 0}
            self._thread = threading.Thread(target=self._run, name="teleflix-tailscale-install", daemon=True)
            self._thread.start()
        return True

    def wait(self, timeout: float | None = None) -> None:
        """Wait for the current install to finish (used by tests)."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _run(self) -> None:
        folder = tempfile.mkdtemp(prefix="TeleFlix-Tailscale-")
        try:
            if self._is_installed():
                self._set("done", percent=100)
                return
            arch = self._architecture() or "amd64"
            index = self._fetch_index()
            msis = index.get("MSIs") if isinstance(index, dict) else None
            if not isinstance(msis, dict):
                raise RuntimeError("Tailscale's download list looks different than expected.")
            name = msis.get(arch) or (msis.get("x86") if arch == "arm64" else None)
            if not isinstance(name, str) or not _MSI_NAME.match(name):
                raise RuntimeError(f"Tailscale's download list has no installer for this PC ({arch}).")

            path = os.path.join(folder, name)
            self._set("downloading", percent=0)

            def progress(done: int, total: int) -> None:
                if total > 0:
                    self._set("downloading", percent=min(99, int(done * 100 / total)))

            self._download(PACKAGES_URL + name, path, progress)

            self._set("verifying", percent=100)
            # Hold the file so nothing can swap it between the check and the install.
            with win_shell.hold_read_only(path):
                ok, detail = self._verify(path)
                if not ok:
                    logger.warning("Tailscale installer failed the signature check: %s", detail)
                    self._set(
                        "failed",
                        "The download didn't pass Windows' safety check, so it wasn't installed. Please try again.",
                        code="ts_install_signature",
                    )
                    return
                self._set("waiting_for_permission")
                code = self._elevate(path, on_started=lambda: self._set("installing"))

            if code in _MSI_SUCCESS:
                if self._after_install is not None:
                    try:
                        self._after_install()
                    except Exception:  # noqa: BLE001 - the install itself worked
                        logger.exception("Couldn't start Tailscale after installing it")
                note = "Restart your computer when you have a moment to finish the installation." if code == 3010 else ""
                self._set("done", note, percent=100, code="ts_restart_needed")
                return
            phase, message, message_code = _MSI_MESSAGES.get(
                code, ("failed", f"The installation didn't finish (error {code}). Please try again.", "ts_install_exit")
            )
            self._set(phase, message, code=message_code, params={"code": code})
        except win_shell.ElevationCancelled:
            self._set("cancelled", "Nothing was installed, because Windows' question was answered No.", code="ts_install_declined")
        except httpx.HTTPError as exc:
            logger.warning("Tailscale download failed: %s", exc)
            self._set("failed", "The download didn't work. Check your internet connection and try again.", code="ts_download_failed")
        except Exception as exc:  # noqa: BLE001 - every failure is shown to the person
            logger.exception("Tailscale install failed")
            self._set("failed", str(exc) or "Something went wrong. Please try again.")
        finally:
            shutil.rmtree(folder, ignore_errors=True)


def _fetch_index() -> dict[str, Any]:
    response = httpx.get(PACKAGES_URL, params={"mode": "json"}, timeout=20, follow_redirects=True)
    response.raise_for_status()
    return response.json()


def _download(url: str, path: str, progress: Callable[[int, int], None]) -> None:
    timeout = httpx.Timeout(30.0, read=60.0)
    with httpx.stream("GET", url, timeout=timeout, follow_redirects=True) as response:
        response.raise_for_status()
        total = int(response.headers.get("content-length") or 0)
        done = 0
        with open(path, "wb") as handle:
            for chunk in response.iter_bytes(1024 * 256):
                handle.write(chunk)
                done += len(chunk)
                progress(done, total)


_VERIFY_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$s = Get-AuthenticodeSignature -LiteralPath $env:TELEFLIX_FILE
$subject = if ($s.SignerCertificate) { [string]$s.SignerCertificate.Subject } else { '' }
ConvertTo-Json -Compress -InputObject ([ordered]@{ status = [string]$s.Status; subject = $subject })
"""


def signature_is_tailscale(status: str, subject: str) -> bool:
    """True when Windows says the signature is valid and it belongs to Tailscale Inc."""
    parts = {part.strip() for part in subject.split(",")}
    return status == "Valid" and "CN=Tailscale Inc." in parts and "O=Tailscale Inc." in parts


def _verify_signature(path: str) -> tuple[bool, str]:
    env = win_shell.powershell_environment({"TELEFLIX_FILE": path})
    completed = subprocess.run(
        [
            win_shell.powershell_exe(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            win_shell.encode_powershell(_VERIFY_SCRIPT),
        ],
        capture_output=True,
        timeout=120,
        env=env,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    text = completed.stdout.decode("utf-8", errors="replace").strip()
    try:
        result = json.loads(text[text.find("{"):])
    except ValueError:
        return False, f"unreadable result: {text[:200]!r}"
    status = str(result.get("status") or "")
    subject = str(result.get("subject") or "")
    return signature_is_tailscale(status, subject), f"{status}: {subject}"


def _elevate_msiexec(msi_path: str, on_started: Callable[[], None]) -> int:
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    msiexec = os.path.join(system_root, "System32", "msiexec.exe")
    log_path = os.path.join(tempfile.gettempdir(), "TeleFlix-Tailscale-install.log")
    # /passive shows only a progress bar; TS_ONBOARDING_FLOW=hide skips Tailscale's own
    # welcome screens, because TeleFlix walks the person through signing in instead.
    parameters = f'/i "{msi_path}" /passive /norestart TS_ONBOARDING_FLOW=hide /log "{log_path}"'
    return win_shell.run_elevated(msiexec, parameters, timeout_seconds=1800, show_window=True, on_started=on_started)


class TailscaleService:
    """What the Tailscale part of the window needs: status, install and sign-in."""

    def __init__(
        self,
        *,
        platform: str = sys.platform,
        run: Runner = _run_hidden,
        cli_finder: Callable[[], str | None] | None = None,
        installer: TailscaleInstaller | None = None,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
        start_windows_app: Callable[[], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._platform = platform
        self._run = run
        self._find_cli = cli_finder or (lambda: find_cli(platform))
        self._popen = popen
        self._start_windows_app = start_windows_app or self._start_app_default
        self._sleep = sleep
        self.installer = installer or TailscaleInstaller(after_install=self._ensure_app_running)
        self._login_lock = threading.Lock()
        self._login: subprocess.Popen | None = None
        self._login_output: list[str] = []
        self._login_started_at = 0.0

    @property
    def can_install(self) -> bool:
        return self._platform == "win32"

    # -------------------------------------------------------- status

    def status(self) -> dict[str, Any]:
        cli = self._find_cli()
        base: dict[str, Any] = {
            "installed": cli is not None,
            "can_install": self.can_install,
            "install": self.installer.state(),
            "links": {"download": DOWNLOAD_PAGE_URL, "ios": IOS_APP_URL, "android": ANDROID_APP_URL},
        }
        if cli is None:
            return {**base, **parse_status({}), "state": "NotInstalled"}
        try:
            result = self._run([cli, "status", "--json"], timeout=10)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.info("tailscale status failed: %s", exc)
            return {**base, **parse_status({}), "state": "NotRunning"}
        try:
            data = json.loads((result.stdout or b"").decode("utf-8", errors="replace"))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return {**base, **parse_status({}), "state": "NotRunning"}
        return {**base, **parse_status(data)}

    # -------------------------------------------------------- sign in / turn on

    def _start_app_default(self) -> None:
        app = find_windows_app()
        if app:
            os.startfile(app)  # type: ignore[attr-defined]  # Windows only

    def _ensure_app_running(self) -> None:
        """On Windows, Tailscale works only while its app (the icon near the clock) runs."""
        if self._platform != "win32" or windows_app_running(self._run):
            return
        self._start_windows_app()
        for _ in range(20):
            self._sleep(0.5)
            if self.status()["state"] not in ("NotRunning", "NotInstalled"):
                return

    def _login_running(self) -> bool:
        return self._login is not None and self._login.poll() is None

    def _start_login(self, cli: str, command: str) -> None:
        self._login_output = []
        self._login_started_at = time.monotonic()
        process = self._popen(
            [cli, command],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW if self._platform == "win32" else 0,
        )
        self._login = process
        output = self._login_output

        def read() -> None:
            stream = process.stdout
            if stream is None:
                return
            for raw in iter(stream.readline, b""):
                output.append(raw.decode("utf-8", errors="replace"))

        threading.Thread(target=read, name="teleflix-tailscale-login", daemon=True).start()

        def stop_if_still_waiting() -> None:
            if process.poll() is None:
                process.kill()

        # Signing in can wait in the background, but not forever.
        timer = threading.Timer(15 * 60, stop_if_still_waiting)
        timer.daemon = True
        timer.start()

    def _login_url_from_output(self) -> str | None:
        """Find the sign-in link in what `tailscale up` printed ("To authenticate, visit: …")."""
        lines = list(self._login_output)
        for number, line in enumerate(lines):
            match = _URL_IN_TEXT.search(line)
            if not match:
                continue
            nearby = " ".join(lines[max(0, number - 3) : number + 1]).lower()
            url = match.group(0).rstrip(".,)")
            if "authenticate" in nearby or "/a/" in url:
                return url
        return None

    def connect(self) -> dict[str, Any]:
        """Turn Tailscale on, starting a sign-in if needed.

        Returns {"state", "auth_url", "message"}; auth_url is the page where the person signs in.
        """
        cli = self._find_cli()
        if cli is None:
            return {"state": "NotInstalled", "auth_url": None, "message": "Install Tailscale first.", "message_code": "ts_not_installed"}
        self._ensure_app_running()
        current = self.status()
        state = current["state"]
        if state == "Running":
            return {"state": state, "auth_url": None, "message": ""}
        if state == "NeedsMachineAuth":
            return {
                "state": state,
                "auth_url": ADMIN_MACHINES_URL,
                "message": "Approve this computer on the Tailscale website, then come back here.",
                "message_code": "ts_needs_approval",
            }
        if state == "InUseOtherUser":
            return {
                "state": state,
                "auth_url": None,
                "message": "Tailscale is signed in on another Windows account on this PC. Sign in to that account, or sign it out of Tailscale.",
                "message_code": "ts_other_user",
            }
        if state == "NotRunning":
            return {
                "state": state,
                "auth_url": None,
                "message": "Tailscale isn't running. Open the Tailscale app, then try again.",
                "message_code": "ts_not_running",
            }

        with self._login_lock:
            if not self._login_running():
                self._start_login(cli, "up")
            commands_tried = {"up"}
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                current = self.status()
                if current["state"] == "Running":
                    return {"state": "Running", "auth_url": None, "message": ""}
                url = current.get("auth_url") or self._login_url_from_output()
                if url:
                    return {"state": current["state"], "auth_url": url, "message": ""}
                if not self._login_running():
                    text = "".join(self._login_output)
                    if "non-default" in text and "login" not in commands_tried:
                        # `up` refuses to change settings made in the Tailscale app; `login` doesn't.
                        commands_tried.add("login")
                        self._start_login(cli, "login")
                        continue
                    logger.info("tailscale %s ended: %s", "/".join(sorted(commands_tried)), text.strip()[:300])
                    break
                self._sleep(0.5)
        return {
            "state": state,
            "auth_url": None,
            "message": "Tailscale didn't open its sign-in page. Click the Tailscale icon near the clock, then click Log in.",
            "message_code": "ts_no_login_page",
        }
