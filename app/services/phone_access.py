"""Help people open TeleFlix on their phone.

This answers the questions behind the "Watch on your phone" window:

1. Which address should the phone open? This computer's address on the home network.
2. Can a phone reach this computer? On Windows that depends on the network type
   (Private or Public) and on Windows Firewall.
3. Has a phone connected yet?

It can also fix the usual Windows problem, but only when the person clicks the button and
says yes when Windows asks: it adds a firewall rule that lets devices on a home network
reach TeleFlix, and switches the network from Public to Private only if they've said it's
their home Wi-Fi.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.services import win_shell

logger = logging.getLogger(__name__)

FIREWALL_RULE_GROUP = "TeleFlix"
FIREWALL_RULE_NAME = "TeleFlix (phones on your home network)"

_CREATE_NO_WINDOW = 0x08000000
_TAILNET_V4 = ipaddress.ip_network("100.64.0.0/10")
_TAILNET_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
_LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
# MSFT_NetConnectionProfile.NetworkCategory
_CATEGORIES = {0: "Public", 1: "Private", 2: "Domain"}
# Words in adapter descriptions that mean "not the home network": VPNs and virtual machines.
_VIRTUAL_WORDS = (
    "virtual",
    "vpn",
    "wireguard",
    "wintun",
    "tap-windows",
    "tailscale",
    "zerotier",
    "nordlynx",
    "hyper-v",
    "vmware",
    "virtualbox",
    "loopback",
    "bluetooth",
)


# ---------------------------------------------------------------- addresses


def parse_ip(value: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse an address the way it arrives from a connection, or return None."""
    text = (value or "").strip().strip("[]").split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_loopback(value: str | None) -> bool:
    if (value or "").strip().lower() == "localhost":
        return True
    ip = parse_ip(value)
    return bool(ip and ip.is_loopback)


def is_tailnet(value: str | None) -> bool:
    """True for addresses Tailscale gives out (100.64.0.0/10 and fd7a:115c:a1e0::/48)."""
    ip = parse_ip(value)
    if ip is None:
        return False
    return ip in (_TAILNET_V4 if ip.version == 4 else _TAILNET_V6)


def host_header_name(host_header: str | None) -> str:
    """Return the host name from a Host header: "[::1]:8000" -> "::1", "a.b:80" -> "a.b"."""
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    if host.count(":") == 1:
        return host.split(":", 1)[0]
    return host


def is_loopback_host_header(host_header: str | None) -> bool:
    return host_header_name(host_header) in _LOOPBACK_NAMES


def udp_route_ipv4() -> str | None:
    """Return the IPv4 address this computer would use to reach the internet.

    Connecting a UDP socket sends nothing; it only asks the system which address it would use.
    VPN addresses and Tailscale's 100.x addresses are useless to a phone at home, so they're
    left out.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            address = sock.getsockname()[0]
    except OSError:
        return None
    ip = parse_ip(address)
    if ip is None or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip in _TAILNET_V4:
        return None
    return address


def listens_on_network(host: str | None) -> bool:
    """True when the server accepts connections from other devices, not only this computer."""
    value = (host or "").strip().strip("[]").lower()
    if value in ("", "0.0.0.0", "::", "*"):
        return True
    return not is_loopback(value)


def qr_svg(text: str) -> str | None:
    """Return a QR code for text as an SVG image, or None if the QR library isn't installed."""
    try:
        import segno
    except ImportError:
        return None
    import io

    out = io.BytesIO()
    # Medium error correction and the standard 4-module quiet zone scan reliably from a screen.
    segno.make(text, error="m", micro=False).save(
        out,
        kind="svg",
        scale=1,
        border=4,
        dark="#000",
        light="#fff",
        xmldecl=False,
        svgns=True,
        omitsize=True,
        svgclass=None,
        lineclass=None,
        title="QR code",
    )
    svg = out.getvalue().decode("utf-8")
    # Draw the squares edge to edge, without blurry seams when the image is scaled.
    return svg.replace("<svg ", '<svg shape-rendering="crispEdges" ', 1)


# ---------------------------------------------------------------- devices


def describe_device(user_agent: str | None) -> str:
    """Name the kind of device from its browser's User-Agent, in words people use."""
    ua = (user_agent or "").lower()
    if "iphone" in ua:
        return "iPhone"
    if "ipad" in ua:
        return "iPad"
    if any(word in ua for word in ("smart-tv", "smarttv", "tizen", "web0s", "webos", "crkey", "hbbtv", "roku", "aftb", "aftm", "afts", "bravia", "googletv", "android tv")):
        return "TV"
    if "android" in ua:
        return "Android phone" if "mobile" in ua else "Android tablet"
    if "vlc" in ua:
        return "VLC"
    if "macintosh" in ua or "mac os x" in ua:
        # Safari on an iPad asks for the desktop site, so an iPad looks like a Mac here.
        return "Mac or iPad"
    if "windows" in ua:
        return "Windows PC"
    if "cros" in ua:
        return "Chromebook"
    if "linux" in ua:
        return "Computer"
    return "Device"


_GENERIC_DEVICES = {"VLC", "Device"}


# Why "Allow my phone" didn't start, in English; the page translates the code.
FIX_REFUSALS = {
    "windows_only": "This fix is only for Windows.",
    "home_network_only": "Phones can only connect on your home network.",
    "already_working": "Already working on it.",
}


@dataclass
class _Visit:
    device: str
    via: str
    first_seen: float
    last_seen: float


class VisitorLog:
    """Remember which other devices opened TeleFlix recently, so the window can say "Connected".

    Addresses stay in memory only and are never sent to the browser.
    """

    def __init__(self, max_devices: int = 50, clock: Callable[[], float] = time.time) -> None:
        self._visits: OrderedDict[str, _Visit] = OrderedDict()
        self._max = max_devices
        self._clock = clock
        self._lock = threading.Lock()

    def record(self, client_host: str | None, server_host: str | None, user_agent: str | None) -> None:
        client = parse_ip(client_host)
        if client is None or client.is_loopback:
            return
        server = parse_ip(server_host)
        if server is not None and server == client:
            return  # this computer, opened through its own network address
        key = str(client)
        device = describe_device(user_agent)
        now = self._clock()
        with self._lock:
            visit = self._visits.get(key)
            if visit is None:
                visit = _Visit(device=device, via="tailscale" if is_tailnet(key) else "wifi", first_seen=now, last_seen=now)
                self._visits[key] = visit
            else:
                visit.last_seen = now
                if device not in _GENERIC_DEVICES or visit.device in _GENERIC_DEVICES:
                    visit.device = device
            self._visits.move_to_end(key)
            while len(self._visits) > self._max:
                self._visits.popitem(last=False)

    def recent(self, within_seconds: float = 24 * 3600) -> list[dict[str, Any]]:
        """Devices seen recently, most recent first, without their addresses."""
        now = self._clock()
        with self._lock:
            visits = list(self._visits.values())
        return [
            {
                "device": v.device,
                "via": v.via,
                "seconds_ago": max(0, int(now - v.last_seen)),
                "first_seen_seconds_ago": max(0, int(now - v.first_seen)),
            }
            for v in sorted(visits, key=lambda v: v.last_seen, reverse=True)
            if now - v.last_seen <= within_seconds
        ]


# ---------------------------------------------------------------- Windows network check

# Read-only, and works without administrator rights. Prints one line of JSON.
_DIAGNOSTICS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$exe = $env:TELEFLIX_EXE
$out = [ordered]@{ adapters = @(); firewall_profiles = @(); app_rules = @(); firewall_products = @(); errors = @() }
try {
    $gateways = @{}
    foreach ($r in @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetRoute -Filter "DestinationPrefix='0.0.0.0/0'")) {
        $gateways[[int]$r.InterfaceIndex] = [string]$r.NextHop
    }
    $adapters = @{}
    foreach ($a in @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetAdapter)) { $adapters[[int]$a.InterfaceIndex] = $a }
    $profiles = @{}
    foreach ($p in @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetConnectionProfile -ErrorAction SilentlyContinue)) { $profiles[[int]$p.InterfaceIndex] = $p }
    foreach ($ip in @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetIPAddress -Filter "AddressFamily=2")) {
        $address = [string]$ip.IPAddress
        if ($address.StartsWith('127.') -or $address.StartsWith('169.254.')) { continue }
        $idx = [int]$ip.InterfaceIndex
        $a = $adapters[$idx]
        $p = $profiles[$idx]
        $out.adapters += [ordered]@{
            index = $idx
            alias = [string]$ip.InterfaceAlias
            description = if ($a) { [string]$a.InterfaceDescription } else { '' }
            ip = $address
            prefix = [int]$ip.PrefixLength
            gateway = if ($gateways.ContainsKey($idx)) { $gateways[$idx] } else { '' }
            up = if ($a) { [int]$a.InterfaceOperationalStatus -eq 1 } else { $false }
            wireless = if ($a) { [int]$a.NdisPhysicalMedium -eq 9 } else { $false }
            hardware = if ($a) { [bool]$a.HardwareInterface } else { $false }
            virtual = if ($a) { [bool]$a.Virtual } else { $false }
            network_name = if ($p) { [string]$p.Name } else { '' }
            category = if ($p) { [int]$p.NetworkCategory } else { -1 }
        }
    }
} catch { $out.errors += "adapters: $($_.Exception.Message)" }
try {
    foreach ($f in @(Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetFirewallProfile)) {
        $out.firewall_profiles += [ordered]@{
            name = [string]$f.Name
            enabled = [int]$f.Enabled
            default_inbound = [int]$f.DefaultInboundAction
            allow_inbound_rules = [int]$f.AllowInboundRules
        }
    }
} catch { $out.errors += "firewall_profiles: $($_.Exception.Message)" }
if ($exe) {
    try {
        foreach ($r in @(Get-NetFirewallApplicationFilter -Program $exe -PolicyStore ActiveStore | Get-NetFirewallRule)) {
            $pf = $r | Get-NetFirewallPortFilter
            $out.app_rules += [ordered]@{
                name = [string]$r.DisplayName
                enabled = [string]$r.Enabled
                direction = [string]$r.Direction
                action = [string]$r.Action
                profile = [string]$r.Profile
                protocol = [string]$pf.Protocol
                local_port = @($pf.LocalPort | ForEach-Object { [string]$_ })
                group = [string]$r.Group
            }
        }
    } catch { $out.errors += "app_rules: $($_.Exception.Message)" }
}
try {
    foreach ($p in @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct)) {
        $out.firewall_products += [ordered]@{ name = [string]$p.displayName; state = [int]$p.productState }
    }
} catch { }
ConvertTo-Json -InputObject $out -Depth 5 -Compress
"""


def run_windows_diagnostics(program: str, timeout_seconds: float = 30) -> dict[str, Any]:
    """Look at this computer's network adapters and Windows Firewall. Takes about 2 seconds."""
    env = win_shell.powershell_environment({"TELEFLIX_EXE": program})
    completed = subprocess.run(
        [
            win_shell.powershell_exe(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            win_shell.encode_powershell(_DIAGNOSTICS_SCRIPT),
        ],
        capture_output=True,
        timeout=timeout_seconds,
        env=env,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    text = completed.stdout.decode("utf-8", errors="replace").lstrip("\ufeff").strip()
    start = text.find("{")
    if completed.returncode != 0 or start < 0:
        error = completed.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise RuntimeError(f"The network check didn't finish (exit code {completed.returncode}): {error}")
    data = json.loads(text[start:])
    if not isinstance(data, dict):
        raise RuntimeError("The network check returned something unexpected.")
    return data


@dataclass(frozen=True)
class NetworkAdapter:
    index: int
    alias: str
    description: str
    ip: str
    prefix: int
    gateway: str
    up: bool
    wireless: bool
    hardware: bool
    virtual: bool
    network_name: str
    category: str | None  # "Public", "Private", "Domain" or None when Windows doesn't say


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def parse_adapters(diagnostics: dict[str, Any] | None) -> list[NetworkAdapter]:
    adapters: list[NetworkAdapter] = []
    for raw in _as_list((diagnostics or {}).get("adapters")):
        if not isinstance(raw, dict):
            continue
        try:
            category_code = int(raw.get("category", -1))
        except (TypeError, ValueError):
            category_code = -1
        try:
            adapters.append(
                NetworkAdapter(
                    index=int(raw.get("index", -1)),
                    alias=str(raw.get("alias") or ""),
                    description=str(raw.get("description") or ""),
                    ip=str(raw.get("ip") or ""),
                    prefix=int(raw.get("prefix") or 0),
                    gateway=str(raw.get("gateway") or ""),
                    up=bool(raw.get("up")),
                    wireless=bool(raw.get("wireless")),
                    hardware=bool(raw.get("hardware")),
                    virtual=bool(raw.get("virtual")),
                    network_name=str(raw.get("network_name") or ""),
                    category=_CATEGORIES.get(category_code),
                )
            )
        except (TypeError, ValueError):
            continue
    return adapters


def _looks_virtual(adapter: NetworkAdapter) -> bool:
    text = f"{adapter.alias} {adapter.description}".lower()
    return adapter.virtual or any(word in text for word in _VIRTUAL_WORDS)


def choose_lan_adapter(adapters: list[NetworkAdapter]) -> NetworkAdapter | None:
    """Pick the network a phone at home can use to reach this computer.

    Prefers a connected Wi-Fi or Ethernet adapter with a router (default gateway) over VPNs,
    virtual machines and WSL, which have addresses a phone can't reach.
    """
    candidates = []
    for adapter in adapters:
        ip = parse_ip(adapter.ip)
        if (
            not adapter.up
            or ip is None
            or ip.version != 4
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_unspecified
            or ip in _TAILNET_V4
        ):
            continue
        candidates.append(adapter)
    if not candidates:
        return None

    def preference(adapter: NetworkAdapter) -> tuple[bool, bool, bool, bool, bool]:
        ip = parse_ip(adapter.ip)
        has_router = adapter.gateway not in ("", "0.0.0.0")
        return (
            has_router,
            not _looks_virtual(adapter),
            adapter.hardware,
            bool(ip and ip.is_private),
            adapter.wireless,
        )

    return max(candidates, key=preference)


# ---------------------------------------------------------------- Windows Firewall


@dataclass(frozen=True)
class FirewallProfile:
    name: str
    enabled: bool
    default_inbound_block: bool
    allow_inbound_rules: bool


def parse_firewall_profiles(diagnostics: dict[str, Any] | None) -> dict[str, FirewallProfile]:
    """Firewall settings per profile (Domain, Private, Public).

    The values are CIM codes: GpoBoolean 0 = False, 1 = True, 2 = not configured; inbound
    action 0 = not configured, 2 = Allow, 4 = Block. "Not configured" means Windows' defaults:
    firewall on, incoming connections blocked unless a rule allows them.
    """
    profiles: dict[str, FirewallProfile] = {}
    for raw in _as_list((diagnostics or {}).get("firewall_profiles")):
        if not isinstance(raw, dict) or not raw.get("name"):
            continue
        try:
            enabled = int(raw.get("enabled", 2))
            inbound = int(raw.get("default_inbound", 0))
            allow_rules = int(raw.get("allow_inbound_rules", 2))
        except (TypeError, ValueError):
            continue
        name = str(raw["name"])
        profiles[name] = FirewallProfile(
            name=name,
            enabled=enabled != 0,
            default_inbound_block=inbound != 2,
            allow_inbound_rules=allow_rules != 0,
        )
    return profiles


def _rule_profiles(value: str) -> set[str]:
    names = {part.strip() for part in (value or "").split(",") if part.strip()}
    if not names or "Any" in names:
        return {"Domain", "Private", "Public"}
    return names


def _rule_covers_port(protocol: str, local_ports: list[str], port: int) -> bool:
    if (protocol or "Any").strip().upper() not in ("ANY", "TCP", "6"):
        return False
    ports = [str(p).strip() for p in local_ports] or ["Any"]
    for entry in ports:
        if entry.lower() == "any":
            return True
        if "-" in entry:
            low, _, high = entry.partition("-")
            if low.strip().isdigit() and high.strip().isdigit() and int(low) <= port <= int(high):
                return True
        elif entry.isdigit() and int(entry) == port:
            return True
    return False


def evaluate_firewall(
    profile_name: str | None,
    profiles: dict[str, FirewallProfile],
    rules: list[dict[str, Any]],
    port: int,
) -> str:
    """Say whether Windows Firewall lets devices on this kind of network reach TeleFlix.

    Returns "off", "allowed", "blocked" (a rule blocks TeleFlix), "not_allowed" (no rule
    allows it, so Windows blocks it), "blocks_all" ("Block all incoming connections" is on)
    or "unknown".
    """
    if not profile_name:
        return "unknown"
    profile = profiles.get(profile_name)
    if profile is None:
        return "unknown"
    if not profile.enabled:
        return "off"
    if not profile.allow_inbound_rules:
        return "blocks_all"

    matching = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        if str(rule.get("direction", "")).lower() != "inbound":
            continue
        if str(rule.get("enabled", "")).lower() != "true":
            continue
        if profile_name not in _rule_profiles(str(rule.get("profile", ""))):
            continue
        if not _rule_covers_port(str(rule.get("protocol", "")), [str(p) for p in _as_list(rule.get("local_port"))], port):
            continue
        matching.append(str(rule.get("action", "")).lower())

    # Windows applies block rules before allow rules.
    if "block" in matching:
        return "blocked"
    if "allow" in matching:
        return "allowed"
    return "not_allowed" if profile.default_inbound_block else "allowed"


def other_firewalls(diagnostics: dict[str, Any] | None) -> list[str]:
    """Names of security apps that run their own firewall instead of Windows Firewall."""
    names = []
    for raw in _as_list((diagnostics or {}).get("firewall_products")):
        if not isinstance(raw, dict):
            continue
        try:
            state = int(raw.get("state", 0))
        except (TypeError, ValueError):
            state = 0
        name = str(raw.get("name") or "").strip()
        if name and (state >> 8) & 0x10:
            names.append(name)
    return names


# ---------------------------------------------------------------- "Allow my phone"

_ALLOW_PHONES_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$program = __PROGRAM__
$port = __PORT__
$interfaceIndex = __INTERFACE_INDEX__
$log = __LOG__
try {
    if ($interfaceIndex -ge 0) {
        Set-NetConnectionProfile -InterfaceIndex $interfaceIndex -NetworkCategory Private
    }
    # Windows applies block rules first, so an earlier "Cancel" on its firewall question
    # would keep blocking TeleFlix at home. Turn those off; rules for Public networks stay.
    Get-NetFirewallApplicationFilter -Program $program -PolicyStore PersistentStore -ErrorAction SilentlyContinue |
        Get-NetFirewallRule |
        Where-Object { $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' -and $_.Enabled -eq 'True' -and (([int]$_.Profile -eq 0) -or ([int]$_.Profile -band 3)) } |
        Disable-NetFirewallRule
    Get-NetFirewallRule -Group __GROUP__ -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName __NAME__ -Group __GROUP__ -Description __DESCRIPTION__ -Direction Inbound -Action Allow -Program $program -Protocol TCP -LocalPort $port -Profile Private,Domain | Out-Null
    Set-Content -LiteralPath $log -Value 'ok' -Encoding UTF8
    exit 0
} catch {
    Set-Content -LiteralPath $log -Value ($_ | Out-String) -Encoding UTF8
    exit 2
}
"""

_FIX_IDLE = "idle"


class AllowPhonesTask:
    """Run the one-time Windows fix in the background and report how it went."""

    def __init__(self, on_finished: Callable[[], None] | None = None) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {"phase": _FIX_IDLE, "message": "", "message_code": None}
        self._on_finished = on_finished
        self.finished_at = float("-inf")  # time.monotonic() when the last fix ended

    def state(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def _set(self, phase: str, message: str = "", code: str | None = None) -> None:
        """``code`` names ``message`` in the page's language files."""
        with self._lock:
            self._state = {"phase": phase, "message": message, "message_code": code if message else None}

    def start(self, program: str, port: int, make_private_interface: int | None) -> bool:
        """Start the fix. Returns False if it's already running."""
        with self._lock:
            if self._state["phase"] == "waiting_for_permission" or self._state["phase"] == "working":
                return False
            self._state = {"phase": "waiting_for_permission", "message": "", "message_code": None}
        threading.Thread(
            target=self._run,
            args=(program, port, make_private_interface),
            name="teleflix-allow-phones",
            daemon=True,
        ).start()
        return True

    def _run(self, program: str, port: int, make_private_interface: int | None) -> None:
        folder = tempfile.mkdtemp(prefix="TeleFlix-allow-phones-")
        try:
            script_path = os.path.join(folder, "allow-phones.ps1")
            log_path = os.path.join(folder, "result.txt")
            replacements = {
                "__PROGRAM__": win_shell.quote_powershell(program),
                "__PORT__": str(int(port)),
                "__INTERFACE_INDEX__": str(int(make_private_interface) if make_private_interface is not None else -1),
                "__LOG__": win_shell.quote_powershell(log_path),
                "__GROUP__": win_shell.quote_powershell(FIREWALL_RULE_GROUP),
                "__NAME__": win_shell.quote_powershell(FIREWALL_RULE_NAME),
                "__DESCRIPTION__": win_shell.quote_powershell(
                    "Lets phones and other devices on your home network open TeleFlix. "
                    "Added by TeleFlix when you clicked Allow my phone."
                ),
            }
            script = _ALLOW_PHONES_SCRIPT
            for token, value in replacements.items():
                script = script.replace(token, value)
            data = ("\ufeff" + script).encode("utf-8")  # a BOM tells Windows PowerShell it's UTF-8
            with open(script_path, "wb") as handle:
                handle.write(data)
            # Keep the script from being changed between this check and the moment it runs
            # with administrator rights.
            with win_shell.hold_read_only(script_path):
                with open(script_path, "rb") as handle:
                    if handle.read() != data:
                        raise RuntimeError("The fix script changed before it could run.")
                exit_code = win_shell.run_elevated(
                    win_shell.powershell_exe(),
                    f'-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script_path}"',
                    timeout_seconds=120,
                    on_started=lambda: self._set("working"),
                )
            if exit_code == 0:
                self._set("done")
            else:
                detail = ""
                try:
                    with open(log_path, encoding="utf-8-sig", errors="replace") as handle:
                        detail = handle.read().strip()
                except OSError:
                    pass
                logger.warning("The phone access fix failed (exit code %s): %s", exit_code, detail)
                self._set("failed", "Windows couldn't change the setting. Please try again.", code="fix_failed")
        except win_shell.ElevationCancelled:
            self._set("cancelled", "Nothing was changed, because Windows' question was answered No.", code="fix_declined")
        except TimeoutError:
            self._set("failed", "That took too long. Please try again.", code="fix_timeout")
        except Exception:  # noqa: BLE001 - report every failure to the person, log the details
            logger.exception("The phone access fix failed")
            self._set("failed", "Something went wrong. Please try again.", code="fix_error")
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            self.finished_at = time.monotonic()
            if self._on_finished is not None:
                self._on_finished()


# ---------------------------------------------------------------- cached checks


class BackgroundCheck:
    """Keep the latest result of a slow check and refresh it in a worker thread when old.

    get() never waits: it returns the last result (or None) right away.
    """

    def __init__(self, check: Callable[[], Any], max_age_seconds: float = 30, retry_seconds: float = 15) -> None:
        self._check = check
        self._max_age = max_age_seconds
        self._retry = retry_seconds
        self._lock = threading.Lock()
        self._value: Any = None
        self._checked_at = float("-inf")
        self._failed_at = float("-inf")
        self._running = False

    def get(self) -> tuple[Any, bool]:
        """Return (latest result or None, whether a check is running now)."""
        with self._lock:
            now = time.monotonic()
            stale = now - self._checked_at > self._max_age
            may_retry = now - self._failed_at > self._retry
            if stale and may_retry and not self._running:
                self._running = True
                threading.Thread(target=self._run, name="teleflix-network-check", daemon=True).start()
            return self._value, self._running

    @property
    def checked_at(self) -> float:
        """time.monotonic() of the latest successful check."""
        with self._lock:
            return self._checked_at

    def refresh_soon(self) -> None:
        with self._lock:
            self._checked_at = float("-inf")
            self._failed_at = float("-inf")

    def refresh_now(self) -> Any:
        """Run the check in this thread (used by tests and after a fix)."""
        with self._lock:
            self._running = True
        self._run()
        return self._value

    def _run(self) -> None:
        try:
            value = self._check()
        except Exception as exc:  # noqa: BLE001 - a failed check must never break the page
            logger.info("Network check failed: %s", exc)
            with self._lock:
                self._failed_at = time.monotonic()
                self._running = False
            return
        with self._lock:
            self._value = value
            self._checked_at = time.monotonic()
            self._running = False


# ---------------------------------------------------------------- the whole picture


class PhoneAccess:
    """Everything the "Watch on your phone" window shows about the home network."""

    def __init__(
        self,
        settings: Any,
        *,
        platform: str = sys.platform,
        program: str | None = None,
        diagnostics: Callable[[str], dict[str, Any]] | None = None,
        fallback_ip: Callable[[], str | None] = udp_route_ipv4,
    ) -> None:
        self._settings = settings
        self._platform = platform
        self.program = program or win_shell.own_executable()
        self._fallback_ip = fallback_ip
        self.visitors = VisitorLog()
        run = diagnostics or run_windows_diagnostics
        self.network_check = BackgroundCheck(lambda: run(self.program))
        self.fix = AllowPhonesTask(on_finished=self.network_check.refresh_soon)

    @property
    def on_windows(self) -> bool:
        return self._platform == "win32"

    def describe(self, port: int, *, on_this_computer: bool) -> dict[str, Any]:
        listening = listens_on_network(getattr(self._settings, "host", "0.0.0.0"))
        diagnostics, checking = self.network_check.get() if self.on_windows else (None, False)
        waiting_for_first_check = self.on_windows and diagnostics is None and checking

        adapter = choose_lan_adapter(parse_adapters(diagnostics))
        ip = adapter.ip if adapter else (None if waiting_for_first_check else self._fallback_ip())

        lan: dict[str, Any] | None = None
        if ip:
            lan = {
                "ip": ip,
                "url": f"http://{ip}:{port}",
                "network_name": adapter.network_name if adapter else "",
                "wireless": adapter.wireless if adapter else None,
                "category": adapter.category if adapter else None,
            }

        firewall_state = "unknown"
        private_firewall_state = "unknown"
        products: list[str] = []
        if diagnostics is not None:
            profiles = parse_firewall_profiles(diagnostics)
            rules = [r for r in _as_list(diagnostics.get("app_rules")) if isinstance(r, dict)]
            firewall_state = evaluate_firewall(adapter.category if adapter else None, profiles, rules, port)
            private_firewall_state = evaluate_firewall("Private", profiles, rules, port)
            products = other_firewalls(diagnostics)
        elif not self.on_windows:
            firewall_state = private_firewall_state = "not_windows"

        problem = None
        if not listening:
            problem = "this_computer_only"
        elif waiting_for_first_check:
            problem = None
        elif lan is None:
            problem = "no_network"
        elif firewall_state == "blocks_all":
            problem = "blocks_all"
        elif firewall_state in ("blocked", "not_allowed"):
            problem = "public_network" if lan.get("category") == "Public" else "firewall"

        can_fix = bool(
            self.on_windows
            and on_this_computer
            and listening
            and adapter is not None
            and problem in ("firewall", "public_network")
        )
        fix = self.fix.state()
        if fix["phase"] == "done" and self.on_windows and self.network_check.checked_at < self.fix.finished_at:
            fix = {**fix, "phase": "rechecking"}  # the change is made; the next check confirms it
        return {
            "platform": self._platform,
            "port": port,
            "on_this_computer": on_this_computer,
            "listening_on_network": listening,
            "checking": waiting_for_first_check,
            "lan": lan,
            "firewall": {
                "state": firewall_state,
                "private_state": private_firewall_state,
                "other_firewalls": products,
            },
            "problem": problem,
            "can_fix": can_fix,
            "fix": fix,
            "devices": self.visitors.recent(),
        }

    def start_fix(self, port: int, *, home_network_confirmed: bool, tailscale_only: bool = False) -> tuple[bool, str]:
        """Start "Allow my phone". Returns (started, the code in FIX_REFUSALS when not).

        tailscale_only adds the firewall rule without touching the Wi-Fi's network type:
        Tailscale's own network is always Private, so the rule covers it on any Wi-Fi.
        """
        if not self.on_windows:
            return False, "windows_only"
        diagnostics, _ = self.network_check.get()
        adapter = choose_lan_adapter(parse_adapters(diagnostics))
        make_private: int | None = None
        if adapter is not None and adapter.category == "Public" and not tailscale_only:
            if not home_network_confirmed:
                return False, "home_network_only"
            make_private = adapter.index
        if not self.fix.start(self.program, port, make_private):
            return False, "already_working"
        return True, ""
