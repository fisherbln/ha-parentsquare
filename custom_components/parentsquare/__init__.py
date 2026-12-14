from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .api import session_store_key
from .const import PLATFORMS, STORAGE_KEY_PREFIX, STORAGE_VERSION
from .coordinator import ParentSquareConfigEntry, ParentSquareCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: ParentSquareConfigEntry) -> bool:
    coordinator = ParentSquareCoordinator(hass, entry)
    try:
        await coordinator.async_initialize()
    except Exception:
        await coordinator.async_shutdown()
        raise
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ParentSquareConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ParentSquareConfigEntry) -> None:
    """Remove stored post history and session cookies when an entry is deleted."""
    await Store(hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}").async_remove()
    username = entry.data.get("username")
    if isinstance(username, str) and username.strip():
        await Store(hass, STORAGE_VERSION, session_store_key(username)).async_remove()
