from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from telethon import errors

from app.config import Settings
from app.models import AuthState
from app.services.telegram_client import TelegramAuthError, TelegramSessionManager


class FakeAuthTelethonClient:
    def __init__(self, *, already_authorized: bool = False, require_2fa: bool = True) -> None:
        self._connected = False
        self._authorized = already_authorized
        self._require_2fa = require_2fa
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
        return SimpleNamespace(phone_code_hash="hash_xyz")

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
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
