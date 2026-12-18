"""The "Watch on your phone" window: addresses, QR codes, Windows fixes and Tailscale."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.errors import AppError
from app.services import phone_access as pa
from app.services import tailscale as ts

router = APIRouter(prefix="/api/mobile", tags=["mobile"])

ONLY_ON_THIS_COMPUTER = "This only works in TeleFlix on the computer where TeleFlix is installed."


def _origin_matches(request: Request) -> bool:
    """False when another website's page made the request (browsers then send its Origin)."""
    origin = request.headers.get("origin")
    if origin is None:
        return True
    expected = f"{request.url.scheme}://{request.headers.get('host', '')}"
    return origin.rstrip("/").lower() == expected.lower()


def opened_on_this_computer(request: Request) -> bool:
    """True when TeleFlix's own page on this computer (http://127.0.0.1 or localhost) asks.

    The Host check stops other websites from reaching these actions through a look-alike
    domain that points at 127.0.0.1 (DNS rebinding).
    """
    client = request.client.host if request.client else None
    return (
        pa.is_loopback(client)
        and pa.is_loopback_host_header(request.headers.get("host"))
        and _origin_matches(request)
    )


async def not_from_other_websites(request: Request) -> None:
    if not _origin_matches(request):
        raise AppError("Not available to other websites.", status_code=403, code="other_website")


async def this_computer_to_read(request: Request) -> None:
    if not opened_on_this_computer(request):
        raise AppError(ONLY_ON_THIS_COMPUTER, status_code=403, code="only_on_this_computer")


async def this_computer_to_change(request: Request) -> None:
    # Browsers always send Origin with POST requests, so a missing one isn't a browser page.
    if request.headers.get("origin") is None or not opened_on_this_computer(request):
        raise AppError(ONLY_ON_THIS_COMPUTER, status_code=403, code="only_on_this_computer")


def _port(request: Request) -> int:
    return request.url.port or request.app.state.settings.port


def _phone_access(request: Request) -> pa.PhoneAccess:
    return request.app.state.phone_access


def _tailscale(request: Request) -> ts.TailscaleService:
    return request.app.state.tailscale


@router.get("/info", dependencies=[Depends(not_from_other_websites)])
async def phone_info(request: Request) -> dict[str, Any]:
    """Everything the window shows about watching on a phone at home."""
    return _phone_access(request).describe(_port(request), on_this_computer=opened_on_this_computer(request))


class AllowPhonesRequest(BaseModel):
    # True when the person said the network is their home Wi-Fi.
    home_network: bool = False
    # True for Tailscale: allow TeleFlix through the firewall, leave the Wi-Fi's network type alone.
    tailscale_only: bool = False


@router.post("/allow-phones", dependencies=[Depends(this_computer_to_change)])
async def allow_phones(request: Request, body: AllowPhonesRequest) -> dict[str, Any]:
    """Let phones on the home network reach TeleFlix (Windows asks for permission first)."""
    access = _phone_access(request)
    started, reason = access.start_fix(
        _port(request), home_network_confirmed=body.home_network, tailscale_only=body.tailscale_only
    )
    if not started and access.fix.state()["phase"] not in ("waiting_for_permission", "working"):
        raise AppError(pa.FIX_REFUSALS.get(reason, reason), status_code=409, code=reason)
    return {"fix": access.fix.state()}


_STORE_LINKS = {"ios-app": ts.IOS_APP_URL, "android-app": ts.ANDROID_APP_URL}


@router.get("/qr.svg", dependencies=[Depends(not_from_other_websites)])
async def qr_code(request: Request, target: str = Query("lan")) -> Response:
    """A QR code for the phone's camera. It only ever holds TeleFlix's or Tailscale's own links."""
    port = _port(request)
    text: str | None
    if target == "lan":
        lan = _phone_access(request).describe(port, on_this_computer=False).get("lan") or {}
        text = lan.get("url")
    elif target == "tailscale":
        status = await asyncio.to_thread(_tailscale(request).status)
        text = f"http://{status['ip']}:{port}" if status.get("ip") else None
    elif target in _STORE_LINKS:
        text = _STORE_LINKS[target]
    else:
        raise AppError("Unknown QR code.", status_code=404, code="qr_unknown")
    if not text:
        raise AppError("There's no address to show yet.", status_code=404, code="qr_no_address")
    svg = pa.qr_svg(text)
    if svg is None:
        raise AppError("QR codes aren't available. Type the address instead.", status_code=503, code="qr_unavailable")
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.get("/tailscale", dependencies=[Depends(this_computer_to_read)])
async def tailscale_status(request: Request) -> dict[str, Any]:
    """Whether Tailscale is installed and signed in, and the address phones use through it."""
    status = await asyncio.to_thread(_tailscale(request).status)
    status["url"] = f"http://{status['ip']}:{_port(request)}" if status.get("ip") else None
    return status


@router.post("/tailscale/install", dependencies=[Depends(this_computer_to_change)])
async def tailscale_install(request: Request) -> dict[str, Any]:
    """Download Tailscale's signed installer and install it (Windows asks for permission)."""
    service = _tailscale(request)
    if not service.can_install:
        raise AppError("Download Tailscale from tailscale.com/download.", status_code=400, code="ts_download_manually")
    service.installer.start()
    return {"install": service.installer.state()}


@router.post("/tailscale/connect", dependencies=[Depends(this_computer_to_change)])
async def tailscale_connect(request: Request) -> dict[str, Any]:
    """Turn Tailscale on and, if needed, get the page where the person signs in."""
    return await asyncio.to_thread(_tailscale(request).connect)
