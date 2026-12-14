from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from parentsquare import Post

from .coordinator import ParentSquareConfigEntry, ParentSquareCoordinator
from .helpers import notice_event_attributes, post_event_attributes
from .parsers import Notice

_RECENT_POST_LIMIT = 20
_RECENT_ALERT_LIMIT = 10
_STATE_MAX_LENGTH = 255


def _truncate_state(value: str | None, *, limit: int = _STATE_MAX_LENGTH) -> str | None:
    """Collapse whitespace and cap sensor state strings at Home Assistant's 255-char limit."""
    collapsed = " ".join((value or "").split())
    if not collapsed:
        return None
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1] + "…"


def _post_display_title(post: Post) -> str | None:
    """Return a bounded sensor state for a post, falling back to its summary."""
    return _truncate_state(post.title or post.summary)


def _post_sort_key(post: Post) -> datetime:
    return post.published_at or datetime.min.replace(tzinfo=timezone.utc)


def _latest_post(posts: tuple[Post, ...] | list[Post]) -> Post | None:
    return max(posts, key=_post_sort_key) if posts else None


def _post_record(post: Post, *, include_excerpt: bool = False) -> dict[str, Any]:
    record = post_event_attributes(post)
    if include_excerpt and post.summary:
        excerpt = " ".join(post.summary.split())
        record["excerpt"] = excerpt[:240] + ("…" if len(excerpt) > 240 else "")
    return record


def _notice_sort_key(notice: Notice) -> datetime:
    return notice.published_at or datetime.min.replace(tzinfo=timezone.utc)


def _notice_record(notice: Notice, *, include_excerpt: bool = False) -> dict[str, Any]:
    record = notice_event_attributes(notice)
    if include_excerpt and notice.summary:
        excerpt = " ".join(notice.summary.split())
        record["excerpt"] = excerpt[:240] + ("…" if len(excerpt) > 240 else "")
    return record


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParentSquareConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        ParentSquareLatestPostSensor(coordinator, entry),
        ParentSquarePostCountSensor(coordinator, entry),
        ParentSquareRecentPostsSensor(coordinator, entry),
        ParentSquareLatestAlertSensor(coordinator, entry),
    ]
    for school in coordinator.data.schools:
        entities.extend(
            (
                ParentSquareSourceLatestSensor(
                    coordinator,
                    entry,
                    source_kind="school",
                    source_id=str(school.id),
                    source_name=school.name,
                    school_id=school.id,
                ),
                ParentSquareSourceCountSensor(
                    coordinator,
                    entry,
                    source_kind="school",
                    source_id=str(school.id),
                    source_name=school.name,
                    school_id=school.id,
                ),
            )
        )
    for group in coordinator.data.groups:
        entities.extend(
            (
                ParentSquareSourceLatestSensor(
                    coordinator,
                    entry,
                    source_kind="group",
                    source_id=f"{group.school_id}_{group.id}",
                    source_name=group.name,
                    school_id=group.school_id,
                    group_id=group.id,
                    student_ids=group.student_ids,
                ),
                ParentSquareSourceCountSensor(
                    coordinator,
                    entry,
                    source_kind="group",
                    source_id=f"{group.school_id}_{group.id}",
                    source_name=group.name,
                    school_id=group.school_id,
                    group_id=group.id,
                    student_ids=group.student_ids,
                ),
            )
        )
    async_add_entities(entities)


class ParentSquareLatestPostSensor(CoordinatorEntity[ParentSquareCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Latest post"
    _attr_icon = "mdi:message-text-outline"

    def __init__(
        self, coordinator: ParentSquareCoordinator, entry: ParentSquareConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info
        self._attr_unique_id = f"{entry.entry_id}_latest_post"

    @property
    def _latest(self) -> Post | None:
        return _latest_post(self.coordinator.data.posts) if self.coordinator.data else None

    @property
    def native_value(self) -> str | None:
        latest = self._latest
        return _post_display_title(latest) if latest else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self._latest
        return _post_record(latest) if latest else {}


class ParentSquarePostCountSensor(CoordinatorEntity[ParentSquareCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Recent post count"
    _attr_icon = "mdi:counter"

    def __init__(
        self, coordinator: ParentSquareCoordinator, entry: ParentSquareConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info
        self._attr_unique_id = f"{entry.entry_id}_recent_post_count"

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.posts) if self.coordinator.data else 0


class ParentSquareRecentPostsSensor(CoordinatorEntity[ParentSquareCoordinator], SensorEntity):
    """A bounded, clickable feed for dashboards and templates."""

    _attr_has_entity_name = True
    _attr_name = "Recent posts"
    _attr_icon = "mdi:message-text-multiple-outline"

    def __init__(
        self, coordinator: ParentSquareCoordinator, entry: ParentSquareConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info
        self._attr_unique_id = f"{entry.entry_id}_recent_posts"

    @property
    def native_value(self) -> int:
        return (
            min(len(self.coordinator.data.posts), _RECENT_POST_LIMIT)
            if self.coordinator.data
            else 0
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {"posts": []}
        posts = sorted(self.coordinator.data.posts, key=_post_sort_key, reverse=True)
        return {
            "posts": [
                _post_record(post, include_excerpt=True) for post in posts[:_RECENT_POST_LIMIT]
            ]
        }


class ParentSquareLatestAlertSensor(CoordinatorEntity[ParentSquareCoordinator], SensorEntity):
    """Latest ParentSquare school alert with a bounded history of recent alerts."""

    _attr_has_entity_name = True
    _attr_name = "Latest alert"
    _attr_icon = "mdi:alert-outline"

    def __init__(
        self, coordinator: ParentSquareCoordinator, entry: ParentSquareConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info
        self._attr_unique_id = f"{entry.entry_id}_latest_alert"

    @property
    def _ordered_alerts(self) -> list[Notice]:
        if not self.coordinator.data:
            return []
        alerts = [
            notice for notice in self.coordinator.data.notices if notice.notice_type == "alert"
        ]
        if any(alert.published_at is not None for alert in alerts):
            return sorted(alerts, key=_notice_sort_key, reverse=True)
        return alerts

    @property
    def native_value(self) -> str | None:
        alerts = self._ordered_alerts
        if not alerts:
            return None
        latest = alerts[0]
        return _truncate_state(latest.title or latest.summary)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {"alert_count": 0, "notice_count": 0, "alerts": []}
        alerts = self._ordered_alerts
        attrs: dict[str, Any] = _notice_record(alerts[0]) if alerts else {}
        attrs["alert_count"] = len(alerts)
        attrs["notice_count"] = len(self.coordinator.data.notices)
        attrs["alerts"] = [
            _notice_record(alert, include_excerpt=True) for alert in alerts[:_RECENT_ALERT_LIMIT]
        ]
        return attrs


class _ParentSquareSourceSensor(CoordinatorEntity[ParentSquareCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ParentSquareCoordinator,
        entry: ParentSquareConfigEntry,
        *,
        source_kind: str,
        source_id: str,
        source_name: str,
        school_id: int,
        group_id: int | None = None,
        student_ids: tuple[int, ...] = (),
    ) -> None:
        super().__init__(coordinator)
        self._source_kind = source_kind
        self._source_id = source_id
        self._school_id = school_id
        self._group_id = group_id
        self._student_ids = student_ids
        self._attr_device_info = coordinator.device_info
        self._attr_name = f"{source_name} {self._name_suffix}"
        self._attr_unique_id = f"{entry.entry_id}_{source_kind}_{source_id}_{self._unique_suffix}"

    @property
    def _name_suffix(self) -> str:
        return "posts"

    @property
    def _unique_suffix(self) -> str:
        return "posts"

    @property
    def _posts(self) -> tuple[Post, ...]:
        if not self.coordinator.data:
            return ()
        if self._group_id is not None:
            return tuple(
                post
                for post in self.coordinator.data.posts
                if post.school_id == self._school_id and post.group_id == self._group_id
            )
        return tuple(
            post for post in self.coordinator.data.posts if post.school_id == self._school_id
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = _latest_post(self._posts)
        attrs: dict[str, Any] = {
            "source_type": self._source_kind,
            "source_id": self._source_id,
            "school_id": self._school_id,
        }
        if self._group_id is not None:
            attrs["group_id"] = self._group_id
            attrs["student_ids"] = list(self._student_ids)
        if latest:
            attrs.update(_post_record(latest))
        return attrs


class ParentSquareSourceLatestSensor(_ParentSquareSourceSensor):
    _attr_icon = "mdi:message-text-outline"

    @property
    def _name_suffix(self) -> str:
        return "latest post"

    @property
    def _unique_suffix(self) -> str:
        return "latest_post"

    @property
    def native_value(self) -> str | None:
        latest = _latest_post(self._posts)
        return _post_display_title(latest) if latest else None


class ParentSquareSourceCountSensor(_ParentSquareSourceSensor):
    _attr_icon = "mdi:counter"

    @property
    def _name_suffix(self) -> str:
        return "post count"

    @property
    def _unique_suffix(self) -> str:
        return "post_count"

    @property
    def native_value(self) -> int:
        return len(self._posts)
