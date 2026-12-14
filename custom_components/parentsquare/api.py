"""ParentSquare client adjustments used by this integration."""

from __future__ import annotations

import logging
import re

from parentsquare import AccessDeniedError, AsyncParentSquareClient, AuthenticationError

LOGGER = logging.getLogger(__name__)

_SIGNED_IN = re.compile(r"gon\.user_id\s*=\s*\d+")


class ParentSquareClient(AsyncParentSquareClient):
    """AsyncParentSquareClient with a session check that tolerates the marketing site.

    The upstream client checks for an existing session by loading
    ``www.parentsquare.com/``. When the browser is not signed in, that address
    serves ParentSquare's public marketing site, which answers scripted
    requests with HTTP 403. Upstream treats that 403 as fatal, so it never
    reaches the sign-in page. Here any answer from the front page other than a
    signed-in app page simply means "not signed in yet", and the client goes on
    to sign in through ``/signin`` (the same rule psquare-mcp uses).
    """

    async def ensure_authenticated(self) -> None:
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
