"""SMS sending for the SMS Center (Report 07).

Only a test gateway exists today: it records every message in the SMS log and
sends nothing. A real Bangladeshi provider (BulkSMSBD, SSL Wireless, Alpha
SMS, ...) is added by writing one more ``Gateway`` subclass and selecting it
with ``SMS_PROVIDER`` once the account and API key are available.

Settings (.env):
    SMS_PROVIDER   test (default). Any other value is rejected until its gateway exists.
    SMS_SENDER_ID  optional sender name shown by real providers.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

TEST_MODE = "test"


@dataclass(frozen=True)
class SendResult:
    status: str                  # "test_logged", "sent" or "failed"
    provider_message_id: Optional[str] = None
    error: Optional[str] = None


class Gateway:
    name = "base"
    sends_real_messages = False

    def send(self, phone: str, message: str) -> SendResult:  # pragma: no cover - interface
        raise NotImplementedError


class TestGateway(Gateway):
    """Logs only. Nothing leaves the server."""

    name = TEST_MODE
    sends_real_messages = False

    def send(self, phone: str, message: str) -> SendResult:
        return SendResult(status="test_logged")


_GATEWAYS = {TEST_MODE: TestGateway}


class SmsConfigError(RuntimeError):
    """SMS_PROVIDER names a gateway that does not exist yet."""


def configured_provider() -> str:
    return (os.getenv("SMS_PROVIDER") or TEST_MODE).strip().lower()


def get_gateway() -> Gateway:
    provider = configured_provider()
    gateway_cls = _GATEWAYS.get(provider)
    if gateway_cls is None:
        raise SmsConfigError(
            f"SMS provider '{provider}' is not set up in this app yet. Use SMS_PROVIDER=test "
            "or add a gateway for that provider."
        )
    return gateway_cls()


def describe() -> dict:
    """Safe description for the page: never includes keys or secrets."""
    try:
        gateway = get_gateway()
        return {"provider": gateway.name, "test_mode": not gateway.sends_real_messages, "ready": True, "message": ""}
    except SmsConfigError as exc:
        return {"provider": configured_provider(), "test_mode": True, "ready": False, "message": str(exc)}
