from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
async def health_check(request: Request) -> dict[str, str]:
    """Return service health and current Telegram authentication state."""
    session_manager = request.app.state.session_manager
    return {
        "status": "ok",
        "auth_state": str(session_manager.state),
    }
