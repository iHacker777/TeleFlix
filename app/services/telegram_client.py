from __future__ import annotations

import asyncio
import logging
from typing import Any

from telethon import TelegramClient, errors

from app.config import Settings
from app.models import AuthState, AuthStatusResponse, UserSummary

logger = logging.getLogger(__name__)


class TelegramAuthError(Exception):
    """Domain error raised during Telegram authentication or connection."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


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
            device_model="Telegram Video Streamer",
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
                    "Telegram API ID and API Hash are required.",
                    status_code=400,
                )

            credentials_changed = eff_api_id != self._api_id or eff_api_hash != self._api_hash
            if self._client is not None and credentials_changed:
                try:
                    await self._client.disconnect()
                except Exception:
                    pass
                self._client = None

            self._api_id = eff_api_id
            self._api_hash = eff_api_hash
            self._phone = clean_phone
            self.settings.save_credentials(eff_api_id, eff_api_hash, clean_phone)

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
                raise TelegramAuthError("Invalid Telegram API ID or API Hash.", status_code=400) from exc
            except errors.PhoneNumberInvalidError as exc:
                raise TelegramAuthError(
                    "Invalid phone number. Use international format, e.g. +15551234567.",
                    status_code=400,
                ) from exc
            except errors.FloodWaitError as exc:
                raise TelegramAuthError(
                    f"Telegram rate limit hit. Wait {exc.seconds} seconds before requesting another code.",
                    status_code=429,
                ) from exc
            except Exception as exc:
                raise TelegramAuthError(f"Failed to send OTP code: {exc}", status_code=502) from exc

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
                    "No pending OTP login session. Request a verification code first.",
                    status_code=409,
                )

            clean_code = code.strip().replace("-", "").replace(" ", "")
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
            except errors.PhoneCodeInvalidError as exc:
                raise TelegramAuthError("Invalid verification code.", status_code=400) from exc
            except errors.PhoneCodeExpiredError as exc:
                self._state = AuthState.DISCONNECTED
                self._pending_code_hash = None
                raise TelegramAuthError(
                    "Verification code expired. Please request a new code.",
                    status_code=400,
                ) from exc
            except errors.FloodWaitError as exc:
                raise TelegramAuthError(
                    f"Too many attempts. Wait {exc.seconds} seconds.",
                    status_code=429,
                ) from exc
            except Exception as exc:
                raise TelegramAuthError(f"Failed to verify code: {exc}", status_code=502) from exc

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
                    "Two-step verification password is not currently requested.",
                    status_code=409,
                )

            try:
                if not self._client.is_connected():
                    await self._client.connect()
                await self._client.sign_in(password=password)
            except errors.PasswordHashInvalidError as exc:
                raise TelegramAuthError("Incorrect two-step verification password.", status_code=400) from exc
            except errors.FloodWaitError as exc:
                raise TelegramAuthError(
                    f"Too many attempts. Wait {exc.seconds} seconds.",
                    status_code=429,
                ) from exc
            except Exception as exc:
                raise TelegramAuthError(f"Failed to verify 2FA password: {exc}", status_code=502) from exc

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
                        )
        return self._client
