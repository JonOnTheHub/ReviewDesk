import logging
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 4096


class NotifyError(Exception):
    """A notification could not be delivered."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Notifier(Protocol):
    def send(self, chat_id: str, text: str) -> None: ...


class ConsoleNotifier:
    def send(self, chat_id: str, text: str) -> None:
        logger.warning("ALERT (no Telegram configured):\n%s", text)


class TelegramNotifier:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None) -> None:
        self._url = f"https://api.telegram.org/bot{token}/sendMessage"
        self._client = httpx.Client(timeout=10.0, transport=transport)

    def send(self, chat_id: str, text: str) -> None:
        payload = {
            "chat_id": chat_id,
            "text": text[:MAX_MESSAGE_CHARS],
            "disable_web_page_preview": True,
        }
        try:
            response = self._client.post(self._url, json=payload)
        except httpx.HTTPError as exc:
            raise NotifyError(f"Telegram request failed: {type(exc).__name__}") from None
        if response.status_code == 200:
            return
        description = "unknown error"
        retry_after: float | None = None
        try:
            data = response.json()
            description = str(data.get("description", description))
            value = data.get("parameters", {}).get("retry_after")
            retry_after = float(value) if value else None
        except (ValueError, AttributeError):
            pass
        raise NotifyError(
            f"Telegram error {response.status_code}: {description}", retry_after=retry_after
        )
