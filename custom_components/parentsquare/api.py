"""ParentSquare client adjustments used by this integration."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Mapping
from datetime import datetime, tzinfo
from typing import Any
from urllib.parse import urlparse

import aiohttp
from parentsquare import (
    AccessDeniedError,
    AsyncParentSquareClient,
    AuthenticationError,
    Group,
    Post,
    School,
)
from yarl import URL

from .const import SESSION_STORAGE_KEY_PREFIX
from .parsers import Notice, parse_feed_posts, parse_notices

LOGGER = logging.getLogger(__name__)

_SIGNED_IN = re.compile(r"gon\.user_id\s*=\s*\d+")

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def session_store_key(username: str) -> str:
    """Return a stable, privacy-safe HA Store key for one account's session."""
    digest = hashlib.sha256(username.strip().casefold().encode("utf-8")).hexdigest()[:16]
    return f"{SESSION_STORAGE_KEY_PREFIX}.{digest}"


def _safe_url(url: str) -> str:
    """Strip query parameters and fragments before logging or raising URLs."""
    parsed = urlparse(url)
    if parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    return parsed.path


class ParentSquareClient(AsyncParentSquareClient):
    """AsyncParentSquareClient with browser headers, cookie persistence, and MFA fixes."""

    def __init__(
        self,
        username: str,
        password: str,
        *,
        base_url: str = "https://www.parentsquare.com",
        session: aiohttp.ClientSession | None = None,
        cookies: Mapping[str, str] | None = None,
    ) -> None:
        created_session = session is None
        if session is None:
            session = aiohttp.ClientSession(
                base_url=base_url.rstrip("/"),
                headers=_BROWSER_HEADERS,
            )
        super().__init__(username, password, base_url=base_url, session=session)
        # Upstream sets _owns_session = session is None, so restore ownership when
        # we created the session above to ensure close() releases it.
        self._owns_session = created_session
        if cookies:
            self.load_cookies(cookies)

    def export_cookies(self) -> dict[str, str]:
        """Return non-empty session cookies for the configured ParentSquare origin."""
        jar = getattr(self._session, "cookie_jar", None)
        if jar is None:
            return {}
        return {
            name: morsel.value
            for name, morsel in jar.filter_cookies(URL(self.base_url)).items()
            if morsel.value
        }

    def load_cookies(self, cookies: Mapping[str, str]) -> None:
        """Load saved session cookies into the underlying aiohttp cookie jar."""
        jar = getattr(self._session, "cookie_jar", None)
        if jar is None:
            return
        clean = {
            key: value
            for key, value in cookies.items()
            if isinstance(key, str) and key and isinstance(value, str) and value
        }
        if clean:
            jar.update_cookies(clean, response_url=URL(self.base_url))

    def _check_response(self, response: Any) -> None:
        if response.status_code >= 400:
            safe_url = _safe_url(str(response.url))
            LOGGER.debug(
                "ParentSquare HTTP %s from %s (content-type=%s, length=%d)",
                response.status_code,
                safe_url,
                response.headers.get("Content-Type", ""),
                len(response.text),
            )
            if response.status_code == 403:
                raise AccessDeniedError(f"ParentSquare returned HTTP 403 for {safe_url}")
        super()._check_response(response)

    async def ensure_authenticated(self) -> None:
        """Verify an existing session or sign in via /signin."""
        if self._authenticated:
            return
        try:
            response = await self._request("GET", "/")
        except (AccessDeniedError, AuthenticationError) as err:
            LOGGER.debug("ParentSquare front page is not a signed-in session (%s)", err)
        else:
            if "/signin" not in response.url and _SIGNED_IN.search(response.text):
                self._authenticated = True
                return
        await self.login()

    async def submit_mfa_code(self, code: str) -> None:
        """Submit a six-digit MFA code and follow any same-origin redirect_url."""
        stripped_code = code.strip()
        if not self._pending_mfa:
            raise AuthenticationError("No ParentSquare MFA challenge is pending")
        if not re.fullmatch(r"\d{6}", stripped_code):
            raise AuthenticationError("ParentSquare MFA code must contain six digits")
        payload = {"data_value": self._pending_mfa["contact_hint"], "code": stripped_code}
        if self._pending_mfa["contact_method"] == "email":
            payload["email"] = self.username
        else:
            payload["phone"] = self._pending_mfa["contact_hint"]
        response = await self._request(
            "POST",
            "/mfa/submit",
            json=payload,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "X-CSRF-Token": self._pending_mfa["csrf_token"],
                "Referer": f"{self.base_url}/signin",
            },
        )
        if response.status_code == 401:
            raise AuthenticationError("ParentSquare MFA code was rejected")

        data = response.json_data
        if data is None and response.text:
            try:
                data = json.loads(response.text)
            except json.JSONDecodeError:
                data = None

        if isinstance(data, dict):
            redirect_url = data.get("redirect_url")
            if isinstance(redirect_url, str) and redirect_url:
                redirect_path = self._same_origin_path(redirect_url)
                if redirect_path is not None:
                    redirect_response = await self._request("GET", redirect_path)
                    if "/signin" in redirect_response.url:
                        raise AuthenticationError(
                            "ParentSquare MFA verification did not establish a session"
                        )

        self._authenticated = True
        self._pending_mfa = None

    def _same_origin_path(self, target_url: str) -> str | None:
        """Return a relative path+query if target_url is relative or same-origin."""
        if target_url.startswith("/"):
            return target_url
        parsed = urlparse(target_url)
        base = urlparse(self.base_url)
        if parsed.scheme == base.scheme and parsed.netloc == base.netloc:
            path = parsed.path or "/"
            return f"{path}?{parsed.query}" if parsed.query else path
        return None

    async def fetch_posts(self, school: School | int, *, pages: int = 1) -> list[Post]:
        """Fetch a school feed using the enclosing-card post parser."""
        school_obj = school if isinstance(school, School) else School(school, f"School {school}")
        results: list[Post] = []
        for page in range(1, max(1, pages) + 1):
            response = await self._authenticated_get(
                f"/schools/{school_obj.id}/feeds", params={"page": page}
            )
            page_posts = parse_feed_posts(
                response.text,
                base_url=self.base_url,
                school=school_obj,
            )
            results.extend(page_posts)
            if not page_posts:
                break
        return results

    async def fetch_group_posts(
        self, school: School | int, group: Group | int, *, pages: int = 1
    ) -> list[Post]:
        """Fetch a group feed using the enclosing-card post parser."""
        school_obj = school if isinstance(school, School) else School(school, f"School {school}")
        group_id = group.id if isinstance(group, Group) else group
        group_name = group.name if isinstance(group, Group) else None
        results: list[Post] = []
        for page in range(1, max(1, pages) + 1):
            response = await self._authenticated_get(
                f"/schools/{school_obj.id}/groups/{group_id}/feeds",
                params={"page": page},
            )
            page_posts = parse_feed_posts(
                response.text,
                base_url=self.base_url,
                school=school_obj,
                group_id=group_id,
                group_name=group_name,
            )
            results.extend(page_posts)
            if not page_posts:
                break
        return results

    async def fetch_notices(
        self,
        school: School | int,
        *,
        tz: tzinfo | None = None,
        now: datetime | None = None,
    ) -> list[Notice]:
        """Fetch alerts and secure document notices for a school.

        ``tz`` is the timezone of the page's local display dates; ``now`` helps
        infer the year of dates shown without one.
        """
        school_obj = school if isinstance(school, School) else School(school, f"School {school}")
        response = await self._authenticated_get(f"/schools/{school_obj.id}/notices")
        return parse_notices(
            response.text,
            base_url=self.base_url,
            school=school_obj,
            tz=tz,
            now=now,
        )
