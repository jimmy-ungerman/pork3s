"""Send-only Pushover platform: `deliver: pushover` on a cron job."""

import os

import httpx

from gateway.config import Platform
from gateway.platforms.base import BasePlatformAdapter, SendResult

API = "https://api.pushover.net/1/messages.json"
LIMIT = 1024  # Pushover's message limit


def _env(name: str) -> str:
    from gateway.platforms._shared import get_scoped_secret

    return (get_scoped_secret(name, "") or os.environ.get(name, "")).strip()


def _chunks(message: str) -> list[str]:
    out, current = [], ""
    for line in message.splitlines(keepends=True):
        while len(line) > LIMIT:
            out, current, line = out + ([current] if current else []) + [line[:LIMIT]], "", line[LIMIT:]
        if len(current) + len(line) > LIMIT:
            out.append(current)
            current = ""
        current += line
    return [chunk for chunk in out + [current] if chunk.strip()]


async def _post(message: str) -> dict:
    token, user = _env("PUSHOVER_TOKEN"), _env("PUSHOVER_USER_KEY")
    if not token or not user:
        return {"error": "pushover: PUSHOVER_TOKEN and PUSHOVER_USER_KEY must be set"}
    chunks = _chunks(message)
    async with httpx.AsyncClient(timeout=15.0) as client:
        for index, chunk in enumerate(chunks, 1):
            title = "Hermes" if len(chunks) == 1 else f"Hermes ({index}/{len(chunks)})"
            response = await client.post(os.environ.get("PUSHOVER_API_URL", API),
                                         data={"token": token, "user": user, "title": title, "message": chunk})
            if response.status_code >= 300:
                return {"error": f"pushover HTTP {response.status_code}: {response.text[:200]}"}
    return {"success": True, "platform": "pushover", "message_id": str(len(chunks))}


async def _standalone_send(pconfig, chat_id, message, *, thread_id=None, media_files=None, force_document=False):
    return await _post(message)


class PushoverAdapter(BasePlatformAdapter):
    def __init__(self, config):
        super().__init__(config=config, platform=Platform("pushover"))

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        self._mark_connected()
        return True

    async def disconnect(self) -> None:
        self._mark_disconnected()

    async def send(self, chat_id, content, reply_to=None, metadata=None) -> SendResult:
        result = await _post(content)
        return SendResult(success="error" not in result, error=result.get("error"),
                          message_id=result.get("message_id"))

    async def get_chat_info(self, chat_id):
        return {"name": "Pushover", "type": "dm"}


def _configured(config=None) -> bool:
    return bool(_env("PUSHOVER_TOKEN") and _env("PUSHOVER_USER_KEY"))


def register(ctx) -> None:
    ctx.register_platform(
        name="pushover", label="Pushover",
        adapter_factory=PushoverAdapter,
        check_fn=_configured, validate_config=_configured, is_connected=_configured,
        required_env=["PUSHOVER_TOKEN", "PUSHOVER_USER_KEY"],
        env_enablement_fn=lambda: {"home_channel": {"chat_id": "jimmy", "name": "Jimmy"}} if _configured() else None,
        cron_deliver_env_var="PUSHOVER_HOME_CHANNEL",
        standalone_sender_fn=_standalone_send,
        max_message_length=LIMIT * 4,
    )
