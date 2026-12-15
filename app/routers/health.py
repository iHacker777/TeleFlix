from __future__ import annotations

import ipaddress
import socket
import subprocess
import sys
from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api", tags=["health"])


def _detect_lan_ipv4() -> str | None:
    """Determine the primary local network IPv4 address without sending any packets."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip_str = sock.getsockname()[0]
        ip_obj = ipaddress.ip_address(ip_str)
        if ip_obj.version == 4 and not ip_obj.is_loopback and not ip_obj.is_unspecified:
            return ip_str
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip_str = str(info[4][0])
            ip_obj = ipaddress.ip_address(ip_str)
            if not ip_obj.is_loopback and not ip_obj.is_link_local and not ip_obj.is_unspecified:
                return ip_str
    except OSError:
        pass

    return None


def _detect_mdns_hostname() -> str | None:
    """Return the host's `.local` mDNS / Bonjour name when available."""
    raw_name: str | None = None
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(
                ["scutil", "--get", "LocalHostName"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=1.0,
            ).strip()
            if out:
                raw_name = out
        except (OSError, subprocess.SubprocessError):
            raw_name = None

    if not raw_name:
        try:
            raw_name = socket.gethostname().split(".")[0].strip()
        except OSError:
            return None

    if not raw_name:
        return None

    clean = raw_name.removesuffix(".local")
    return f"{clean}.local" if clean else None


@router.get("/health")
async def health_check(request: Request) -> dict[str, str]:
    """Return service health and current Telegram authentication state."""
    session_manager = request.app.state.session_manager
    return {
        "status": "ok",
        "auth_state": str(session_manager.state),
    }


@router.get("/network-info")
async def get_network_info(request: Request) -> dict[str, Any]:
    """Return local Wi-Fi URLs so phones/TVs on the same network can connect or save as a PWA."""
    settings = request.app.state.settings
    port = request.url.port or settings.port
    lan_ip = _detect_lan_ipv4()
    mdns_host = _detect_mdns_hostname()

    lan_url = f"http://{lan_ip}:{port}" if lan_ip else None
    mdns_url = f"http://{mdns_host}:{port}" if mdns_host else None
    # On macOS/iOS, `.local` Bonjour survives DHCP IP changes; elsewhere prefer direct LAN IP.
    recommended_url = (
        (mdns_url or lan_url) if sys.platform == "darwin" else (lan_url or mdns_url)
    ) or f"http://127.0.0.1:{port}"

    return {
        "port": port,
        "lan_ip": lan_ip,
        "mdns_hostname": mdns_host,
        "lan_url": lan_url,
        "mdns_url": mdns_url,
        "recommended_url": recommended_url,
        "platform": sys.platform,
    }
