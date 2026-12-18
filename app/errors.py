"""Errors the web page shows to people.

Every error response carries ``detail``: an English sentence, shown as-is when the page has no
translation for it. ``code`` (and for Telegram sign-in errors ``reason``) is a stable identifier
the page looks up in its own language files (app/static/locales); ``params`` fills the blanks
in that translation, for example the number of seconds to wait.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """An error with a plain-language English message and a stable code for translations."""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        code: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.params = params or {}


def error_body(message: str, code: str | None = None, reason: str | None = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """The JSON body of an error response."""
    body: dict[str, Any] = {"detail": message, "code": code}
    if reason:
        body["reason"] = reason
    if params:
        body["params"] = params
    return body
