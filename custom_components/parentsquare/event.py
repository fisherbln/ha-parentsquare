from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import EVENT_TYPE_ALERT, EVENT_TYPE_POST
from .coordinator import ParentSquareConfigEntry, ParentSquareCoordinator
from .helpers import notice_event_attributes, post_event_attributes


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParentSquareConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ParentSquarePostEvent(coordinator, entry),
            ParentSquareAlertEvent(coordinator, entry),
        ]
    )


class ParentSquarePostEvent(CoordinatorEntity[ParentSquareCoordinator], EventEntity):
    _attr_has_entity_name = True
    _attr_name = "New post"
    _attr_icon = "mdi:school-outline"
    _attr_event_types = [EVENT_TYPE_POST]

    def __init__(
        self, coordinator: ParentSquareCoordinator, entry: ParentSquareConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info
        self._attr_unique_id = f"{entry.entry_id}_new_post"

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.data:
            for post in self.coordinator.data.new_posts:
                self._trigger_event(EVENT_TYPE_POST, post_event_attributes(post))
            if self.coordinator.data.new_posts:
                self.async_write_ha_state()
        super()._handle_coordinator_update()


class ParentSquareAlertEvent(CoordinatorEntity[ParentSquareCoordinator], EventEntity):
    _attr_has_entity_name = True
    _attr_name = "New alert"
    _attr_icon = "mdi:alert-outline"
    _attr_event_types = [EVENT_TYPE_ALERT]

    def __init__(
        self, coordinator: ParentSquareCoordinator, entry: ParentSquareConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info
        self._attr_unique_id = f"{entry.entry_id}_new_alert"

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.data:
            new_alerts = [
                notice
                for notice in self.coordinator.data.new_notices
                if notice.notice_type == "alert"
            ]
            for notice in new_alerts:
                self._trigger_event(EVENT_TYPE_ALERT, notice_event_attributes(notice))
            if new_alerts:
                self.async_write_ha_state()
        super()._handle_coordinator_update()
