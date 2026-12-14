from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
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
    DEFAULT_GROUP_REFRESH_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
)
from .history import PostHistory
from .parsers import Notice
from .selection import merge_posts, selected_groups, selected_schools

LOGGER = logging.getLogger(__name__)

type ParentSquareConfigEntry = ConfigEntry[ParentSquareCoordinator]


@dataclass(frozen=True, slots=True)
class ParentSquareData:
    posts: tuple[Post, ...]
    calendar_events: tuple[CalendarEvent, ...]
    new_posts: tuple[Post, ...]
    schools: tuple[School, ...] = ()
    students: tuple[Student, ...] = ()
    groups: tuple[Group, ...] = ()
    notices: tuple[Notice, ...] = ()
    new_notices: tuple[Notice, ...] = ()


class ParentSquareCoordinator(DataUpdateCoordinator[ParentSquareData]):
    """Fetch ParentSquare data and own duplicate suppression."""

    def __init__(self, hass: HomeAssistant, entry: ParentSquareConfigEntry) -> None:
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
        self._notice_history = PostHistory()
        self._notice_baseline_complete = False
        self._cached_groups: tuple[Group, ...] | None = None
        self._cached_group_school_ids: tuple[int, ...] = ()
        self._groups_fetched_at: float | None = None
        super().__init__(
            hass,
            logger=LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Return the service device grouping entities for this account."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.entry.entry_id)},
            name="ParentSquare",
            manufacturer="ParentSquare",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def has_saved_cookies(self) -> bool:
        return bool(self._saved_cookies)

    @property
    def saved_cookie_count(self) -> int:
        return len(self._saved_cookies)

    @property
    def baseline_complete(self) -> bool:
        return self._baseline_complete

    @property
    def history_count(self) -> int:
        return len(self._history.post_ids)

    @property
    def notice_history_count(self) -> int:
        return len(self._notice_history.post_ids)

    @property
    def groups_cached(self) -> bool:
        return self._cached_groups is not None

    async def async_initialize(self) -> None:
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self._history = PostHistory(stored.get("post_ids", []))
            self._baseline_complete = bool(stored.get("baseline_complete", False))
            self._notice_history = PostHistory(stored.get("notice_ids", []))
            self._notice_baseline_complete = bool(stored.get("notice_baseline_complete", False))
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

    async def _async_discover_groups(
        self, schools: list[School], students: tuple[Student, ...]
    ) -> list[Group]:
        """Return school groups, reusing a cached catalog between refreshes."""
        school_ids = tuple(school.id for school in schools)
        now = time.monotonic()
        if (
            self._cached_groups is not None
            and school_ids == self._cached_group_school_ids
            and self._groups_fetched_at is not None
            and (now - self._groups_fetched_at) < DEFAULT_GROUP_REFRESH_INTERVAL.total_seconds()
        ):
            return list(self._cached_groups)

        discovered_groups: list[Group] = []
        cached_by_school = self._cached_groups or ()
        for school in schools:
            try:
                discovered_groups.extend(await self.client.fetch_groups(school, students=students))
            except (MFARequired, AuthenticationError, RateLimitError):
                raise
            except Exception:
                LOGGER.debug(
                    "Unable to refresh ParentSquare groups for school %s",
                    school.id,
                    exc_info=True,
                )
                discovered_groups.extend(
                    group for group in cached_by_school if group.school_id == school.id
                )

        self._cached_groups = tuple(discovered_groups)
        self._cached_group_school_ids = school_ids
        self._groups_fetched_at = now
        return discovered_groups

    async def _async_fetch_notices(self, schools: list[School]) -> list[Notice]:
        """Fetch alerts and document notices across selected schools."""
        notices: list[Notice] = []
        seen_ids: set[str] = set()
        for school in schools:
            try:
                school_notices = await self.client.fetch_notices(school)
            except (MFARequired, AuthenticationError, RateLimitError):
                raise
            except (AccessDeniedError, Exception):
                LOGGER.debug(
                    "Unable to read ParentSquare notices for school %s",
                    school.id,
                    exc_info=True,
                )
                continue
            for notice in school_notices:
                if notice.id not in seen_ids:
                    seen_ids.add(notice.id)
                    notices.append(notice)
        return notices

    async def _async_update_data(self) -> ParentSquareData:
        try:
            account = await self.client.discover_account()
            schools = selected_schools(account.schools, self.entry.options)
            posts = await self.client.fetch_all_posts(schools)
            events = await self.client.fetch_all_calendar_events(schools)
            notices = await self._async_fetch_notices(schools)

            selected_group_posts: list[Post] = []
            discovered_groups = await self._async_discover_groups(schools, account.students)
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

        notice_ids = [notice.id for notice in notices]
        if not self._notice_baseline_complete:
            self._notice_history.add(notice_ids)
            new_notices: list[Notice] = []
            self._notice_baseline_complete = True
        else:
            new_notice_ids = set(self._notice_history.add(notice_ids))
            new_notices = [notice for notice in notices if notice.id in new_notice_ids]

        await self._store.async_save(
            {
                "post_ids": self._history.post_ids,
                "baseline_complete": self._baseline_complete,
                "notice_ids": self._notice_history.post_ids,
                "notice_baseline_complete": self._notice_baseline_complete,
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
            tuple(notices),
            tuple(new_notices),
        )

    async def async_shutdown(self) -> None:
        await self.client.close()

    @property
    def include_combined_calendar(self) -> bool:
        """Whether the all-schools calendar entity should be created."""
        value = self.entry.options.get(CONF_INCLUDE_COMBINED_CALENDAR)
        return value is not False
