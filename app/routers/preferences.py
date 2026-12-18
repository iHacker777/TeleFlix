"""TeleFlix-wide preferences that don't need Telegram: the language of the web page."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/preferences", tags=["preferences"])

# BCP 47 language tags of the page's translations (app/static/locales/<tag>.json).
SUPPORTED_LANGUAGES = ("en", "ml", "hi")
LANGUAGE_KEY = "ui_language"

LanguageTag = Literal["en", "ml", "hi"]


class PreferencesResponse(BaseModel):
    # None until someone picks a language; the page then follows the browser's language.
    language: LanguageTag | None = None
    supported_languages: list[str] = list(SUPPORTED_LANGUAGES)


class PreferencesUpdate(BaseModel):
    language: LanguageTag


def _read(request: Request) -> PreferencesResponse:
    stored = request.app.state.hub_store.get_config(LANGUAGE_KEY)
    return PreferencesResponse(language=stored if stored in SUPPORTED_LANGUAGES else None)


@router.get("", response_model=PreferencesResponse)
async def get_preferences(request: Request) -> PreferencesResponse:
    """The language chosen for TeleFlix, used on every device that opens it."""
    return _read(request)


@router.put("", response_model=PreferencesResponse)
async def update_preferences(payload: PreferencesUpdate, request: Request) -> PreferencesResponse:
    """Save the language chosen for TeleFlix."""
    request.app.state.hub_store.set_config(LANGUAGE_KEY, payload.language)
    return _read(request)
