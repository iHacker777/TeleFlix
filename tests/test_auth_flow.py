from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from telethon import errors

from app.config import Settings
from app.main import create_app
from app.models import AuthState
from app.services.telegram_client import TelegramAuthError, TelegramSessionManager, describe_wait

GOOD_HASH = "0123456789abcdef0123456789abcdef"


class FakeAuthTelethonClient:
    def __init__(
        self,
        *,
        already_authorized: bool = False,
        require_2fa: bool = True,
        send_code_error: Exception | None = None,
        sign_in_error: Exception | None = None,
    ) -> None:
        self._connected = False
        self._authorized = already_authorized
        self._require_2fa = require_2fa
        self._send_code_error = send_code_error
        self._sign_in_error = sign_in_error
        self.send_code_calls = 0

    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def is_user_authorized(self) -> bool:
        return self._authorized

    async def send_code_request(self, phone: str):
        self.send_code_calls += 1
        if self._send_code_error is not None:
            raise self._send_code_error
        return SimpleNamespace(phone_code_hash="hash_xyz")

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
        if password is None and self._sign_in_error is not None:
            raise self._sign_in_error
        if password is not None:
            if password != "correct_2fa":
                raise errors.PasswordHashInvalidError(request=None)
            self._authorized = True
            return SimpleNamespace(id=77, first_name="Alice", username="alice")

        if code != "12345":
            raise errors.PhoneCodeInvalidError(request=None)

        if self._require_2fa:
            raise errors.SessionPasswordNeededError(request=None)
        self._authorized = True
        return SimpleNamespace(id=77, first_name="Alice", username="alice")

    async def get_me(self):
        return SimpleNamespace(id=77, first_name="Alice", last_name=None, username="alice", phone="+15550001111")

    async def log_out(self) -> bool:
        self._authorized = False
        return True


@pytest.mark.asyncio
async def test_auth_otp_and_2fa_flow_then_restart_reuse(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data")
    manager = TelegramSessionManager(settings)
    fake_client = FakeAuthTelethonClient(already_authorized=False, require_2fa=True)
    manager._build_client = lambda api_id, api_hash: fake_client  # type: ignore[method-assign]

    await manager.startup()
    assert manager.state == AuthState.UNCONFIGURED

    s1 = await manager.start_login(phone="+15550001111", api_id=12345, api_hash="abcdef1234567890")
    assert s1.state == AuthState.AWAITING_CODE
    assert fake_client.send_code_calls == 1

    s2 = await manager.verify_code("12345")
    assert s2.state == AuthState.AWAITING_PASSWORD

    with pytest.raises(TelegramAuthError):
        await manager.verify_password("wrong")

    s3 = await manager.verify_password("correct_2fa")
    assert s3.state == AuthState.AUTHORIZED
    assert s3.user is not None and s3.user.username == "alice"

    # Simulate server restart reusing persisted credentials + authorized session without OTP
    restarted_manager = TelegramSessionManager(settings)
    restarted_client = FakeAuthTelethonClient(already_authorized=True)
    restarted_manager._build_client = lambda api_id, api_hash: restarted_client  # type: ignore[method-assign]

    await restarted_manager.startup()
    assert restarted_manager.state == AuthState.AUTHORIZED
    assert restarted_client.send_code_calls == 0


def _manager_with(tmp_path: Path, client: FakeAuthTelethonClient) -> tuple[Settings, TelegramSessionManager]:
    settings = Settings(data_dir=tmp_path / "data")
    manager = TelegramSessionManager(settings)
    manager._build_client = lambda api_id, api_hash: client  # type: ignore[method-assign]
    return settings, manager


@pytest.mark.asyncio
async def test_accepted_api_keys_are_saved(tmp_path: Path) -> None:
    settings, manager = _manager_with(tmp_path, FakeAuthTelethonClient())
    await manager.startup()

    await manager.start_login(phone="+15550001111", api_id=12345, api_hash=GOOD_HASH)

    assert settings.load_saved_credentials() == {"api_id": 12345, "api_hash": GOOD_HASH, "phone": "+15550001111"}


@pytest.mark.asyncio
async def test_rejected_api_keys_are_not_saved(tmp_path: Path) -> None:
    rejecting = FakeAuthTelethonClient(send_code_error=errors.ApiIdInvalidError(request=None))
    settings, manager = _manager_with(tmp_path, rejecting)
    await manager.startup()

    with pytest.raises(TelegramAuthError) as caught:
        await manager.start_login(phone="+15550001111", api_id=12345, api_hash=GOOD_HASH)

    assert caught.value.code == "api_id_invalid"
    assert "my.telegram.org" in caught.value.message
    assert not settings.credentials_file.exists()
    status = await manager.get_status()
    assert status.state == AuthState.UNCONFIGURED
    assert status.has_credentials is False


@pytest.mark.asyncio
async def test_rejected_saved_keys_are_forgotten(tmp_path: Path) -> None:
    """Keys saved by an older version and later rejected must not lock the user out."""
    rejecting = FakeAuthTelethonClient(send_code_error=errors.ApiIdInvalidError(request=None))
    settings, manager = _manager_with(tmp_path, rejecting)
    settings.save_credentials(12345, GOOD_HASH, "+15550001111")
    await manager.startup()
    assert manager.state == AuthState.DISCONNECTED

    with pytest.raises(TelegramAuthError) as caught:
        await manager.start_login(phone="+15550001111")

    assert caught.value.code == "api_id_invalid"
    assert not settings.credentials_file.exists()
    assert (await manager.get_status()).has_credentials is False


@pytest.mark.asyncio
async def test_wrong_phone_number_keeps_keys_unsaved_and_explains(tmp_path: Path) -> None:
    client = FakeAuthTelethonClient(send_code_error=errors.PhoneNumberInvalidError(request=None))
    settings, manager = _manager_with(tmp_path, client)
    await manager.startup()

    with pytest.raises(TelegramAuthError) as caught:
        await manager.start_login(phone="98765", api_id=12345, api_hash=GOOD_HASH)

    assert caught.value.code == "phone_invalid"
    assert "country code" in caught.value.message
    assert not settings.credentials_file.exists()


@pytest.mark.asyncio
async def test_flood_wait_is_described_in_words(tmp_path: Path) -> None:
    client = FakeAuthTelethonClient(send_code_error=errors.FloodWaitError(request=None, capture=300))
    _, manager = _manager_with(tmp_path, client)
    await manager.startup()

    with pytest.raises(TelegramAuthError) as caught:
        await manager.start_login(phone="+15550001111", api_id=12345, api_hash=GOOD_HASH)

    assert caught.value.status_code == 429
    assert caught.value.code == "flood"
    assert "about 5 minutes" in caught.value.message


@pytest.mark.asyncio
async def test_unregistered_number_is_explained(tmp_path: Path) -> None:
    client = FakeAuthTelethonClient(sign_in_error=errors.PhoneNumberUnoccupiedError(request=None))
    _, manager = _manager_with(tmp_path, client)
    await manager.startup()
    await manager.start_login(phone="+15550001111", api_id=12345, api_hash=GOOD_HASH)

    with pytest.raises(TelegramAuthError) as caught:
        await manager.verify_code("12345")

    assert caught.value.code == "phone_invalid"
    assert "Sign up in the Telegram app" in caught.value.message
    assert manager.state == AuthState.DISCONNECTED


@pytest.mark.asyncio
async def test_code_with_spaces_and_dashes_is_accepted(tmp_path: Path) -> None:
    _, manager = _manager_with(tmp_path, FakeAuthTelethonClient(require_2fa=False))
    await manager.startup()
    await manager.start_login(phone="+15550001111", api_id=12345, api_hash=GOOD_HASH)

    status = await manager.verify_code(" 12-3 45 ")

    assert status.state == AuthState.AUTHORIZED


@pytest.mark.asyncio
async def test_code_without_pending_sign_in_asks_to_start_again(tmp_path: Path) -> None:
    _, manager = _manager_with(tmp_path, FakeAuthTelethonClient())
    await manager.startup()

    with pytest.raises(TelegramAuthError) as caught:
        await manager.verify_code("12345")

    assert caught.value.status_code == 409
    assert caught.value.code == "no_pending_login"


def test_describe_wait() -> None:
    assert describe_wait(5) == "a few seconds"
    assert describe_wait(45) == "about 45 seconds"
    assert describe_wait(60) == "about 1 minute"
    assert describe_wait(300) == "about 5 minutes"
    assert describe_wait(3600) == "about 1 hour"
    assert describe_wait(3 * 3600) == "about 3 hours"


@pytest.mark.asyncio
async def test_auth_error_responses_include_a_code_for_the_web_ui(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path / "data"))
    rejecting = FakeAuthTelethonClient(send_code_error=errors.ApiIdInvalidError(request=None))
    app.state.session_manager._build_client = lambda api_id, api_hash: rejecting

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/auth/start",
            json={"phone": "+15550001111", "api_id": 12345, "api_hash": GOOD_HASH},
        )

    assert resp.status_code == 400
    assert resp.json()["code"] == "api_id_invalid"
    assert "my.telegram.org" in resp.json()["detail"]
