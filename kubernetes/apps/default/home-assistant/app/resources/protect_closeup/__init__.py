"""Save UniFi Protect detection close-ups where LLM Vision can read them.

LLM Vision cannot authenticate to Protect, and the close-ups are only 360 px.
This reuses the connection of the UniFi Protect integration, so no access token
is needed, and enlarges the image because the local model reads it better.
"""

from io import BytesIO
from pathlib import Path
import time

from PIL import Image
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

DOMAIN = "protect_closeup"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

CLOSEUP_DIR = Path("/media/llmvision/closeups")
KEEP_SECONDS = 7 * 24 * 60 * 60
SIZE = 1024

SAVE_SCHEMA = vol.Schema(
    {
        # The ID becomes a file name, so allow nothing that could leave the folder.
        vol.Required("event_id"): vol.All(cv.string, vol.Match(r"^[0-9A-Za-z-]+\Z")),
        vol.Optional("timeout", default=60): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=300)
        ),
    }
)


def _save(event_id: str, data: bytes) -> str:
    """Enlarge and write one close-up, and delete old ones."""
    CLOSEUP_DIR.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - KEEP_SECONDS
    for old in CLOSEUP_DIR.glob("*.jpg"):
        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)

    path = CLOSEUP_DIR / f"{event_id}.jpg"
    with Image.open(BytesIO(data)) as image:
        scale = SIZE / max(image.size)
        size = (round(image.width * scale), round(image.height * scale))
        image.convert("RGB").resize(size, Image.Resampling.LANCZOS).save(
            path, "JPEG", quality=92
        )
    return str(path)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the save action."""

    async def save(call: ServiceCall) -> ServiceResponse:
        event_id = call.data["event_id"]
        entries = hass.config_entries.async_loaded_entries("unifiprotect")
        if not entries:
            raise HomeAssistantError("UniFi Protect is not loaded")

        try:
            data = await entries[0].runtime_data.api.get_event_thumbnail(
                event_id, retry_timeout=call.data["timeout"]
            )
            if not data:
                raise HomeAssistantError(f"No close-up for event {event_id}")
            path = await hass.async_add_executor_job(_save, event_id, data)
        except HomeAssistantError:
            raise
        except Exception as err:
            # Automations can continue past HomeAssistantError, but not past others.
            raise HomeAssistantError(
                f"Could not save the close-up for event {event_id}: {err}"
            ) from err
        return {"path": path}

    hass.services.async_register(
        DOMAIN,
        "save",
        save,
        schema=SAVE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the entry. The action is registered in async_setup."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the entry."""
    return True
