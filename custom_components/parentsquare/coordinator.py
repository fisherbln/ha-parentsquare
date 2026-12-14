from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from parentsquare import (
    AccessDeniedError,
    AuthenticationError,
    CalendarEvent,
    Group,
    MFARequired,
    Post,
    RateLimitError,
    School,
    Student,
)

from .api import ParentSquareClient, session_store_key
from .const import (
    CONF_INCLUDE_COMBINED_CALENDAR,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
)
from .history import PostHistory
from .selection import merge_posts, selected_groups, selected_schools

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ParentSquareData:
    posts: tuple[Post, ...]
    calendar_events: tuple[CalendarEvent, ...]
    new_posts: tuple[Post, ...]
    schools: tuple[School, ...] = ()
    students: tuple[Student, ...] = ()
    groups: tuple[Group, ...] = ()


class ParentSquareCoordinator(DataUpdateCoordinator[ParentSquareData]):
    """Fetch ParentSquare data and own duplicate suppression."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.client = ParentSquareClient(entry.data["username"], entry.data["password"])
        self._store = Store(
            hass,
            STORAGE_VERSION,
            f"{STORAGE_KEY_PREFIX}.{entry.entry_id}",
        )
        self._session_store: Store[dict[str, dict[str, str]]] = Store(
            hass,
            STORAGE_VERSION,
            session_store_key(entry.data["username"]),
        )
        self._saved_cookies: dict[str, str] = {}
        self._history = PostHistory()
        self._baseline_complete = False
        super().__init__(
            hass,
            logger=LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )

    async def async_initialize(self) -> None:
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self._history = PostHistory(stored.get("post_ids", []))
            self._baseline_complete = bool(stored.get("baseline_complete", False))
        stored_session = await self._session_store.async_load()
        if isinstance(stored_session, dict):
            raw_cookies = stored_session.get("cookies")
            if isinstance(raw_cookies, dict):
                self._saved_cookies = {
                    key: value
                    for key, value in raw_cookies.items()
                    if isinstance(key, str) and key and isinstance(value, str) and value
                }
                if self._saved_cookies:
                    self.client.load_cookies(self._saved_cookies)
        await self.async_config_entry_first_refresh()

    async def _async_update_data(self) -> ParentSquareData:
        try:
            account = await self.client.discover_account()
            schools = selected_schools(account.schools, self.entry.options)
            posts = await self.client.fetch_all_posts(schools)
            events = await self.client.fetch_all_calendar_events(schools)

            selected_group_posts: list[Post] = []
            discovered_groups: list[Group] = []
            for school in schools:
                discovered_groups.extend(
                    await self.client.fetch_groups(school, students=account.students)
                )
            groups = selected_groups(discovered_groups, self.entry.options)
            school_by_id = {school.id: school for school in schools}
            for group in groups:
                school = school_by_id.get(group.school_id)
                if school is None:
                    continue
                try:
                    selected_group_posts.extend(await self.client.fetch_group_posts(school, group))
                except RateLimitError:
                    raise
                except (AccessDeniedError, AuthenticationError):
                    # ParentSquare lists some groups in the picker while
                    # refusing their feed endpoint for this parent.  The
                    # school feed and other accessible groups remain useful;
                    # do not turn one group's permission response into a
                    # credential failure for the whole entry.
                    LOGGER.debug("ParentSquare group %s is not readable", group.id)
                except Exception:
                    LOGGER.debug("Unable to read ParentSquare group %s", group.id, exc_info=True)
            posts = merge_posts(posts, selected_group_posts)
        except MFARequired as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except RateLimitError as err:
            if err.retry_after is not None:
                self.update_interval = timedelta(seconds=min(max(err.retry_after, 60), 6 * 60 * 60))
            raise UpdateFailed(str(err)) from err
        except AccessDeniedError as err:
            LOGGER.warning("ParentSquare refused the update: %s", err)
            raise UpdateFailed(str(err)) from err
        except Exception as err:
            LOGGER.exception("ParentSquare update failed")
            raise UpdateFailed(f"Unable to read ParentSquare: {err}") from err

        self.update_interval = DEFAULT_SCAN_INTERVAL
        post_ids = [post.id for post in posts]
        if not self._baseline_complete:
            self._history.add(post_ids)
            new_posts: list[Post] = []
            self._baseline_complete = True
        else:
            new_ids = set(self._history.add(post_ids))
            new_posts = [post for post in posts if post.id in new_ids]
        await self._store.async_save(
            {
                "post_ids": self._history.post_ids,
                "baseline_complete": self._baseline_complete,
            }
        )
        current_cookies = self.client.export_cookies()
        if current_cookies and current_cookies != self._saved_cookies:
            self._saved_cookies = current_cookies
            await self._session_store.async_save({"cookies": current_cookies})
        return ParentSquareData(
            tuple(posts),
            tuple(events),
            tuple(new_posts),
            tuple(schools),
            account.students,
            tuple(groups),
        )

    async def async_shutdown(self) -> None:
        await self.client.close()

    @property
    def include_combined_calendar(self) -> bool:
        """Whether the all-schools calendar entity should be created."""
        value = self.entry.options.get(CONF_INCLUDE_COMBINED_CALENDAR)
        return value is not False
