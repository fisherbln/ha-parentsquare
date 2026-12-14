from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.storage import Store
from parentsquare import (
    AccessDeniedError,
    AuthenticationError,
    MFARequired,
    RateLimitError,
    Student,
)

from .api import ParentSquareClient, session_store_key
from .const import (
    CONF_GROUP_KEYS,
    CONF_INCLUDE_COMBINED_CALENDAR,
    CONF_INCLUDE_UNASSIGNED_GROUPS,
    CONF_SCHOOL_IDS,
    DOMAIN,
    STORAGE_VERSION,
)
from .selection import group_key

LOGGER = logging.getLogger(__name__)


def _error_key(err: Exception, step: str) -> str:
    """Log why a setup step failed and pick the form error to show."""
    if isinstance(err, AuthenticationError):
        LOGGER.warning("ParentSquare %s was rejected: %s", step, err)
        return "invalid_auth"
    if isinstance(err, RateLimitError):
        LOGGER.warning("ParentSquare rate limited the %s: %s", step, err)
        return "rate_limited"
    if isinstance(err, AccessDeniedError):
        LOGGER.warning("ParentSquare refused the %s: %s", step, err)
        return "access_denied"
    LOGGER.exception("ParentSquare %s failed", step)
    return "cannot_connect"


def _session_store(hass: HomeAssistant, username: str) -> Store[dict[str, dict[str, str]]]:
    """Return the Home Assistant Store holding persisted session cookies."""
    return Store(hass, STORAGE_VERSION, session_store_key(username))


async def _async_load_session_cookies(hass: HomeAssistant, username: str) -> dict[str, str]:
    """Load persisted session cookies for an account, if present."""
    stored = await _session_store(hass, username).async_load()
    if not isinstance(stored, dict):
        return {}
    raw_cookies = stored.get("cookies")
    if not isinstance(raw_cookies, dict):
        return {}
    return {
        key: value
        for key, value in raw_cookies.items()
        if isinstance(key, str) and key and isinstance(value, str) and value
    }


async def _async_save_session_cookies(
    hass: HomeAssistant, username: str, cookies: dict[str, str]
) -> None:
    """Persist non-empty session cookies for reuse by the coordinator and options flow."""
    if not cookies:
        return
    await _session_store(hass, username).async_save({"cookies": dict(cookies)})


class ParentSquareConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._client: ParentSquareClient | None = None
        self._credentials: dict[str, str] = {}
        self._reauth_entry = None
        self._mfa_hint = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return ParentSquareOptionsFlow()

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input["username"].strip()
            password = user_input["password"]
            if self._reauth_entry is None:
                await self.async_set_unique_id(username.casefold())
                self._abort_if_unique_id_configured()
            await self._async_close_client()
            self._credentials = {"username": username, "password": password}
            self._client = ParentSquareClient(username, password)
            try:
                await self._client.ensure_authenticated()
            except MFARequired as err:
                self._mfa_hint = err.contact_hint
                return await self.async_step_mfa()
            except Exception as err:  # noqa: BLE001 - mapped to a form error below
                errors["base"] = _error_key(err, "sign-in")
                await self._async_close_client()
            else:
                errors = await self._async_discover(errors)
                if not errors:
                    return await self._async_create_or_update_entry()
                await self._async_close_client()
        username_key = (
            vol.Required("username", default=self._reauth_entry.data.get("username", ""))
            if self._reauth_entry is not None
            else vol.Required("username")
        )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(  # pyrefly: ignore [bad-argument-type]
                {
                    username_key: str,
                    vol.Required("password"): str,
                }
            ),
            errors=errors,
        )

    async def async_step_mfa(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and self._client is not None:
            try:
                await self._client.submit_mfa_code(user_input["code"])
            except Exception as err:  # noqa: BLE001 - mapped to a form error below
                errors["base"] = _error_key(err, "verification code")
            else:
                errors = await self._async_discover(errors)
                if not errors:
                    return await self._async_create_or_update_entry()
        description = f"A code was sent to {self._mfa_hint}" if self._mfa_hint else None
        return self.async_show_form(
            step_id="mfa",
            description_placeholders={"destination": description or "your verified contact"},
            data_schema=vol.Schema({vol.Required("code"): str}),  # pyrefly: ignore [bad-argument-type]
            errors=errors,
        )

    async def _async_discover(self, errors: dict[str, str]) -> dict[str, str]:
        """Read the account after sign-in, reporting a failure separately from sign-in."""
        assert self._client is not None
        try:
            await self._client.discover_account()
        except AuthenticationError as err:
            if "did not expose any schools" in str(err):
                LOGGER.warning("ParentSquare sign-in worked but no schools were found: %s", err)
                errors["base"] = "no_schools"
            else:
                errors["base"] = _error_key(err, "account discovery")
        except Exception as err:  # noqa: BLE001 - mapped to a form error
            errors["base"] = _error_key(err, "account discovery")
        return errors

    async def async_step_reauth(self, user_input=None) -> ConfigFlowResult:
        self._reauth_entry = self._get_reauth_entry()
        return await self.async_step_user(user_input)

    async def _async_close_client(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def _async_create_or_update_entry(self) -> ConfigFlowResult:
        assert self._client is not None
        cookies = self._client.export_cookies()
        await _async_save_session_cookies(self.hass, self._credentials["username"], cookies)
        await self._async_close_client()
        if self._reauth_entry is not None:
            return self.async_update_reload_and_abort(
                self._reauth_entry,
                data_updates=self._credentials,
            )
        return self.async_create_entry(title=self._credentials["username"], data=self._credentials)


class ParentSquareOptionsFlow(config_entries.OptionsFlowWithReload):
    """Select which discovered ParentSquare sources Home Assistant exposes."""

    def __init__(self) -> None:
        self._schools = []
        self._groups = []
        self._students: list[Student] = []

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            school_ids = [str(value) for value in user_input.get(CONF_SCHOOL_IDS, [])]
            if not school_ids:
                errors["base"] = "no_school"
            else:
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_SCHOOL_IDS: school_ids,
                        CONF_INCLUDE_COMBINED_CALENDAR: bool(
                            user_input.get(CONF_INCLUDE_COMBINED_CALENDAR, True)
                        ),
                        CONF_INCLUDE_UNASSIGNED_GROUPS: bool(
                            user_input.get(CONF_INCLUDE_UNASSIGNED_GROUPS, False)
                        ),
                        CONF_GROUP_KEYS: [
                            str(value) for value in user_input.get(CONF_GROUP_KEYS, [])
                        ],
                    },
                )

        try:
            await self._discover_sources()
        except Exception as err:  # noqa: BLE001 - mapped to a form error below
            errors["base"] = _error_key(err, "options discovery")

        options = [{"value": str(school.id), "label": school.name} for school in self._schools]
        include_unassigned = self.config_entry.options.get(CONF_INCLUDE_UNASSIGNED_GROUPS, False)
        eligible_groups = (
            self._groups
            if include_unassigned
            else [group for group in self._groups if group.student_ids]
        )
        group_options = [
            {
                "value": group_key(group),
                "label": self._group_label(group),
            }
            for group in eligible_groups
        ]
        current_school_ids = self.config_entry.options.get(CONF_SCHOOL_IDS)
        if not isinstance(current_school_ids, (list, tuple, set)) or not current_school_ids:
            current_school_ids = [str(school.id) for school in self._schools]
        current_group_keys = self.config_entry.options.get(CONF_GROUP_KEYS)
        if current_group_keys is None:
            current_group_keys = [group_key(group) for group in eligible_groups]
        elif not isinstance(current_group_keys, (list, tuple, set)):
            current_group_keys = []
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(  # pyrefly: ignore [bad-argument-type]
                {
                    vol.Required(
                        CONF_SCHOOL_IDS,
                        default=[str(value) for value in current_school_ids],
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    ),
                    vol.Required(
                        CONF_INCLUDE_COMBINED_CALENDAR,
                        default=self.config_entry.options.get(CONF_INCLUDE_COMBINED_CALENDAR, True),
                    ): bool,
                    vol.Required(
                        CONF_INCLUDE_UNASSIGNED_GROUPS,
                        default=include_unassigned,
                    ): bool,
                    vol.Optional(
                        CONF_GROUP_KEYS,
                        default=[str(value) for value in current_group_keys],
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=group_options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def _discover_sources(self) -> None:
        username = self.config_entry.data["username"]
        saved_cookies = await _async_load_session_cookies(self.hass, username)
        client = ParentSquareClient(
            username,
            self.config_entry.data["password"],
            cookies=saved_cookies,
        )
        try:
            await client.ensure_authenticated()
            account = await client.discover_account(force_refresh=True)
            self._schools = list(account.schools)
            self._students = list(account.students)
            groups = []
            for school in self._schools:
                try:
                    groups.extend(await client.fetch_groups(school, students=account.students))
                except AuthenticationError:
                    raise
                except Exception:
                    # Group pages are optional in the unofficial source. Keep
                    # school selection usable if one school hides that page.
                    LOGGER.debug("Unable to discover groups for school %s", school.id)
            self._groups = groups
            updated_cookies = client.export_cookies()
            if updated_cookies and updated_cookies != saved_cookies:
                await _async_save_session_cookies(self.hass, username, updated_cookies)
        finally:
            await client.close()

    def _group_label(self, group) -> str:
        label = f"{group.school_name or f'School {group.school_id}'} · {group.name}"
        names = [
            student.name
            for student in self._students
            if student.id in group.student_ids and student.name
        ]
        return f"{label} · {', '.join(names)}" if names else label
