from __future__ import annotations

import asyncio
import logging
from typing import Any

from telethon import TelegramClient, errors

from app.config import Settings
from app.models import AuthState, AuthStatusResponse, UserSummary

logger = logging.getLogger(__name__)


class TelegramAuthError(Exception):
    """Domain error raised during Telegram authentication or connection.

    ``message`` is shown to the user when the page has no translation for it, so it is written in
    plain language. ``code`` is a stable identifier the web UI uses to decide which sign-in step to
    show. ``reason`` names the exact message in the page's language files (it defaults to ``code``)
    and ``params`` fills its blanks.
    """

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        code: str = "telegram_error",
        *,
        reason: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.reason = reason or code
        self.params = params or {}


KEYS_REJECTED_MESSAGE = (
    "Telegram didn't accept this API ID and API Hash. Copy both again from my.telegram.org "
    "(API development tools). The API Hash is 32 letters and numbers."
)
KEYS_PUBLISHED_MESSAGE = (
    "Telegram has blocked this API ID because it was shared publicly. Create your own on "
    "my.telegram.org (API development tools) and use that instead."
)
SIGN_IN_TIMED_OUT_MESSAGE = "Your sign-in timed out. Enter your phone number again to get a new code."


def describe_wait(seconds: int) -> str:
    """Describe a Telegram flood-wait in words, e.g. ``about 5 minutes``."""
    if seconds < 60:
        return "a few seconds" if seconds < 10 else f"about {seconds} seconds"
    minutes = round(seconds / 60)
    if minutes < 60:
        return "about 1 minute" if minutes == 1 else f"about {minutes} minutes"
    hours = round(seconds / 3600)
    return "about 1 hour" if hours == 1 else f"about {hours} hours"


def _flood_wait_error(exc: errors.FloodWaitError) -> TelegramAuthError:
    return TelegramAuthError(
        f"Telegram asks you to wait {describe_wait(exc.seconds)} before trying again.",
        status_code=429,
        code="flood",
        reason="flood_wait",
        params={"seconds": int(exc.seconds)},
    )


def _network_error(exc: Exception) -> TelegramAuthError:
    return TelegramAuthError(
        f"TeleFlix couldn't reach Telegram. Check your internet connection and try again. (Details: {exc})",
        status_code=502,
        code="network",
        params={"details": str(exc)},
    )


class TelegramSessionManager:
    """Manages a single Telethon client lifecycle, session persistence, and auth flow."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = asyncio.Lock()
        self._client: TelegramClient | None = None
        self._api_id: int | None = None
        self._api_hash: str | None = None
        self._phone: str | None = None
        self._pending_phone: str | None = None
        self._pending_code_hash: str | None = None
        self._state: AuthState = AuthState.UNCONFIGURED
        self._user: UserSummary | None = None
        self._last_message: str | None = None

    @property
    def state(self) -> AuthState:
        return self._state

    def _build_client(self, api_id: int, api_hash: str) -> TelegramClient:
        self.settings.ensure_directories()
        client = TelegramClient(
            str(self.settings.session_path),
            api_id,
            api_hash,
            device_model="TeleFlix",
            system_version="Python 3.12+",
            app_version="0.1.0",
            connection_retries=5,
            retry_delay=2,
            auto_reconnect=True,
        )
        return client

    @staticmethod
    def _to_user_summary(me: Any) -> UserSummary | None:
        if me is None:
            return None
        return UserSummary(
            id=int(me.id),
            first_name=getattr(me, "first_name", None),
            last_name=getattr(me, "last_name", None),
            username=getattr(me, "username", None),
            phone=getattr(me, "phone", None),
        )

    async def startup(self) -> None:
        """Initialize Telethon on server startup and reuse persisted session if authorized."""
        async with self._lock:
            self.settings.ensure_directories()
            api_id, api_hash, phone = self.settings.get_effective_credentials()
            self._api_id = api_id
            self._api_hash = api_hash
            self._phone = phone

            if not api_id or not api_hash:
                self._state = AuthState.UNCONFIGURED
                self._last_message = "Configure Telegram API ID and API Hash to sign in."
                return

            self._client = self._build_client(api_id, api_hash)
            try:
                await self._client.connect()
                self.settings.secure_session_permissions()
                if await self._client.is_user_authorized():
                    me = await self._client.get_me()
                    self._user = self._to_user_summary(me)
                    self._state = AuthState.AUTHORIZED
                    self._last_message = "Connected using persisted Telegram session."
                    logger.info("Telethon authorized as user_id=%s", getattr(me, "id", None))
                else:
                    self._state = AuthState.DISCONNECTED
                    self._last_message = "Session not authorized yet. Request an OTP code to sign in."
            except Exception as exc:
                logger.warning("Failed to connect Telegram client on startup: %s", exc)
                self._state = AuthState.DISCONNECTED
                self._last_message = f"Telegram connection failed on startup: {exc}"

    async def shutdown(self) -> None:
        """Disconnect Telethon cleanly on application shutdown."""
        async with self._lock:
            if self._client is not None:
                try:
                    await self._client.disconnect()
                except Exception as exc:
                    logger.warning("Error disconnecting Telethon client: %s", exc)
                finally:
                    self._client = None

    async def get_status(self) -> AuthStatusResponse:
        """Return current authentication state without triggering OTP flows."""
        async with self._lock:
            if self._client is not None and self._state == AuthState.AUTHORIZED:
                try:
                    if not self._client.is_connected():
                        await self._client.connect()
                    if self._user is None and await self._client.is_user_authorized():
                        self._user = self._to_user_summary(await self._client.get_me())
                except Exception as exc:
                    logger.debug("Status refresh warning: %s", exc)

            return AuthStatusResponse(
                state=self._state,
                has_credentials=bool(self._api_id and self._api_hash),
                has_session_file=self.settings.session_file.exists(),
                phone=self._pending_phone or self._phone,
                user=self._user,
                message=self._last_message,
            )

    async def _discard_client(self) -> None:
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                pass
            self._client = None

    async def _forget_rejected_keys(self, api_id: int, api_hash: str) -> None:
        """Drop API keys Telegram rejected, so the sign-in screen asks for new ones."""
        await self._discard_client()
        saved = self.settings.load_saved_credentials()
        if saved.get("api_id") == api_id and saved.get("api_hash") == api_hash:
            self.settings.clear_saved_credentials()
        self._api_id, self._api_hash, _ = self.settings.get_effective_credentials()
        self._pending_phone = None
        self._pending_code_hash = None
        self._state = AuthState.DISCONNECTED if (self._api_id and self._api_hash) else AuthState.UNCONFIGURED

    async def start_login(
        self,
        phone: str,
        api_id: int | None = None,
        api_hash: str | None = None,
    ) -> AuthStatusResponse:
        """Initialize client credentials and request an OTP login code."""
        async with self._lock:
            eff_api_id = api_id or self._api_id
            eff_api_hash = (api_hash.strip() if api_hash else None) or self._api_hash
            clean_phone = phone.strip()

            if not eff_api_id or not eff_api_hash:
                raise TelegramAuthError(
                    "Enter your API ID and API Hash first.",
                    status_code=400,
                    code="keys_missing",
                )

            credentials_changed = eff_api_id != self._api_id or eff_api_hash != self._api_hash
            if self._client is not None and credentials_changed:
                await self._discard_client()

            self._api_id = eff_api_id
            self._api_hash = eff_api_hash
            self._phone = clean_phone

            if self._client is None:
                self._client = self._build_client(eff_api_id, eff_api_hash)

            try:
                if not self._client.is_connected():
                    await self._client.connect()
                if await self._client.is_user_authorized():
                    me = await self._client.get_me()
                    self._user = self._to_user_summary(me)
                    self._state = AuthState.AUTHORIZED
                    self._pending_phone = None
                    self._pending_code_hash = None
                    self._last_message = "Already authorized via saved session."
                    self.settings.save_credentials(eff_api_id, eff_api_hash, clean_phone)
                    self.settings.secure_session_permissions()
                    return AuthStatusResponse(
                        state=self._state,
                        has_credentials=True,
                        has_session_file=self.settings.session_file.exists(),
                        phone=clean_phone,
                        user=self._user,
                        message=self._last_message,
                    )

                sent = await self._client.send_code_request(clean_phone)
            except errors.ApiIdInvalidError as exc:
                await self._forget_rejected_keys(eff_api_id, eff_api_hash)
                raise TelegramAuthError(
                    KEYS_REJECTED_MESSAGE, status_code=400, code="api_id_invalid", reason="api_keys_rejected"
                ) from exc
            except errors.ApiIdPublishedFloodError as exc:
                await self._forget_rejected_keys(eff_api_id, eff_api_hash)
                raise TelegramAuthError(
                    KEYS_PUBLISHED_MESSAGE, status_code=400, code="api_id_invalid", reason="api_id_published"
                ) from exc
            except errors.PhoneNumberInvalidError as exc:
                raise TelegramAuthError(
                    "Telegram doesn't recognize this phone number. Check it, and make sure it starts "
                    "with + and your country code (for example +1 for the USA or +91 for India).",
                    status_code=400,
                    code="phone_invalid",
                ) from exc
            except errors.PhoneNumberBannedError as exc:
                raise TelegramAuthError(
                    "Telegram has blocked this phone number, so TeleFlix can't sign in with it.",
                    status_code=400,
                    code="phone_invalid",
                    reason="phone_banned",
                ) from exc
            except (errors.PhoneNumberFloodError, errors.PhonePasswordFloodError) as exc:
                raise TelegramAuthError(
                    "Telegram has seen too many sign-in attempts for this number. Wait a few hours, then try again.",
                    status_code=429,
                    code="flood",
                    reason="phone_flood",
                ) from exc
            except errors.SendCodeUnavailableError as exc:
                raise TelegramAuthError(
                    "Telegram can't send another code right now. Use the last code you received, "
                    "or wait a few minutes and try again.",
                    status_code=429,
                    code="flood",
                    reason="send_code_unavailable",
                ) from exc
            except errors.FloodWaitError as exc:
                raise _flood_wait_error(exc) from exc
            except Exception as exc:
                raise _network_error(exc) from exc

            # Telegram accepted the keys, so remember them for next time.
            self.settings.save_credentials(eff_api_id, eff_api_hash, clean_phone)
            self._pending_phone = clean_phone
            self._pending_code_hash = sent.phone_code_hash
            self._state = AuthState.AWAITING_CODE
            self._last_message = f"Verification code sent to {clean_phone}."
            self.settings.secure_session_permissions()

            return AuthStatusResponse(
                state=self._state,
                has_credentials=True,
                has_session_file=self.settings.session_file.exists(),
                phone=clean_phone,
                user=None,
                message=self._last_message,
            )

    async def verify_code(self, code: str) -> AuthStatusResponse:
        """Complete OTP verification or transition to 2FA password step if required."""
        async with self._lock:
            if self._client is None or self._state != AuthState.AWAITING_CODE:
                raise TelegramAuthError(
                    SIGN_IN_TIMED_OUT_MESSAGE, status_code=409, code="no_pending_login", reason="sign_in_timed_out"
                )

            clean_code = "".join(ch for ch in code if ch.isdigit()) or code.strip()
            try:
                if not self._client.is_connected():
                    await self._client.connect()
                await self._client.sign_in(
                    phone=self._pending_phone,
                    code=clean_code,
                    phone_code_hash=self._pending_code_hash,
                )
            except errors.SessionPasswordNeededError:
                self._state = AuthState.AWAITING_PASSWORD
                self._last_message = "Two-step verification password required."
                return AuthStatusResponse(
                    state=self._state,
                    has_credentials=True,
                    has_session_file=self.settings.session_file.exists(),
                    phone=self._pending_phone or self._phone,
                    user=None,
                    message=self._last_message,
                )
            except (errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError) as exc:
                raise TelegramAuthError(
                    "That code isn't right. Check the newest message from Telegram and type the code again.",
                    status_code=400,
                    code="code_invalid",
                ) from exc
            except (errors.PhoneCodeExpiredError, errors.AuthRestartError) as exc:
                self._state = AuthState.DISCONNECTED
                self._pending_code_hash = None
                raise TelegramAuthError(
                    "That code has expired. Click “Send me a code” to get a new one.",
                    status_code=400,
                    code="code_expired",
                ) from exc
            except (errors.PhoneNumberUnoccupiedError, errors.PhoneNumberAppSignupForbiddenError) as exc:
                self._state = AuthState.DISCONNECTED
                self._pending_code_hash = None
                raise TelegramAuthError(
                    "There's no Telegram account with this phone number yet. Sign up in the Telegram app "
                    "first, then come back.",
                    status_code=400,
                    code="phone_invalid",
                    reason="phone_unregistered",
                ) from exc
            except errors.FloodWaitError as exc:
                raise _flood_wait_error(exc) from exc
            except Exception as exc:
                raise _network_error(exc) from exc

            me = await self._client.get_me()
            self._user = self._to_user_summary(me)
            self._state = AuthState.AUTHORIZED
            self._pending_code_hash = None
            self._pending_phone = None
            self._last_message = "Successfully signed in to Telegram."
            self.settings.secure_session_permissions()

            return AuthStatusResponse(
                state=self._state,
                has_credentials=True,
                has_session_file=self.settings.session_file.exists(),
                phone=self._phone,
                user=self._user,
                message=self._last_message,
            )

    async def verify_password(self, password: str) -> AuthStatusResponse:
        """Complete 2FA password verification."""
        async with self._lock:
            if self._client is None or self._state != AuthState.AWAITING_PASSWORD:
                raise TelegramAuthError(
                    SIGN_IN_TIMED_OUT_MESSAGE, status_code=409, code="no_pending_login", reason="sign_in_timed_out"
                )

            try:
                if not self._client.is_connected():
                    await self._client.connect()
                await self._client.sign_in(password=password)
            except errors.PasswordHashInvalidError as exc:
                raise TelegramAuthError(
                    "That password isn't right. It's the Two-Step Verification password you set in "
                    "Telegram, not the login code.",
                    status_code=400,
                    code="password_invalid",
                ) from exc
            except errors.FloodWaitError as exc:
                raise _flood_wait_error(exc) from exc
            except Exception as exc:
                raise _network_error(exc) from exc

            me = await self._client.get_me()
            self._user = self._to_user_summary(me)
            self._state = AuthState.AUTHORIZED
            self._pending_code_hash = None
            self._pending_phone = None
            self._last_message = "Successfully signed in with two-step verification."
            self.settings.secure_session_permissions()

            return AuthStatusResponse(
                state=self._state,
                has_credentials=True,
                has_session_file=self.settings.session_file.exists(),
                phone=self._phone,
                user=self._user,
                message=self._last_message,
            )

    async def logout(self) -> AuthStatusResponse:
        """Log out from Telegram and clear the persisted session file."""
        async with self._lock:
            if self._client is not None:
                try:
                    if not self._client.is_connected():
                        await self._client.connect()
                    if await self._client.is_user_authorized():
                        await self._client.log_out()
                except Exception as exc:
                    logger.warning("Error during Telegram logout: %s", exc)
                finally:
                    try:
                        await self._client.disconnect()
                    except Exception:
                        pass
                    self._client = None

            if self.settings.session_file.exists():
                self.settings.session_file.unlink()
            self.settings.clear_saved_credentials()

            self._user = None
            self._pending_code_hash = None
            self._pending_phone = None
            api_id, api_hash, phone = self.settings.get_effective_credentials()
            self._api_id = api_id
            self._api_hash = api_hash
            self._phone = phone
            self._state = AuthState.DISCONNECTED if (api_id and api_hash) else AuthState.UNCONFIGURED
            self._last_message = "Signed out and session cleared."

            return AuthStatusResponse(
                state=self._state,
                has_credentials=bool(api_id and api_hash),
                has_session_file=False,
                phone=phone,
                user=None,
                message=self._last_message,
            )

    async def get_authorized_client(self) -> TelegramClient:
        """Return a connected, authorized TelegramClient or raise TelegramAuthError."""
        if self._client is None or self._state != AuthState.AUTHORIZED:
            raise TelegramAuthError(
                "Telegram client is not authenticated. Please sign in first.",
                status_code=401,
                reason="not_signed_in",
            )

        if not self._client.is_connected():
            async with self._lock:
                if not self._client.is_connected():
                    await self._client.connect()
                    if not await self._client.is_user_authorized():
                        self._state = AuthState.DISCONNECTED
                        raise TelegramAuthError(
                            "Telegram session expired or was revoked. Please sign in again.",
                            status_code=401,
                            reason="session_expired",
                        )
        return self._client
