"""Redacted diagnostics for ParentSquare config entries."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .coordinator import ParentSquareConfigEntry

TO_REDACT = {"username", "password", "cookies"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ParentSquareConfigEntry
) -> dict[str, Any]:
    """Return non-sensitive operational diagnostics for a ParentSquare config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    posts = data.posts if data else ()
    notices = data.notices if data else ()
    posts_with_title = sum(1 for post in posts if post.title)

    return {
        "entry": {
            "version": entry.version,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval is not None
                else None
            ),
            "has_saved_cookies": coordinator.has_saved_cookies,
            "saved_cookie_count": coordinator.saved_cookie_count,
            "baseline_complete": coordinator.baseline_complete,
            "history_count": coordinator.history_count,
            "notice_history_count": coordinator.notice_history_count,
            "groups_cached": coordinator.groups_cached,
        },
        "counts": {
            "schools": len(data.schools) if data else 0,
            "students": len(data.students) if data else 0,
            "groups": len(data.groups) if data else 0,
            "posts": len(posts),
            "posts_with_title": posts_with_title,
            "posts_without_title": len(posts) - posts_with_title,
            "notices": len(notices),
            "alerts": sum(1 for notice in notices if notice.notice_type == "alert"),
            "calendar_events": len(data.calendar_events) if data else 0,
        },
        "school_ids": [school.id for school in data.schools] if data else [],
    }
