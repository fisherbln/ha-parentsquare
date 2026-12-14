from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import pytest
from parentsquare import AccessDeniedError, AuthenticationError, Group, School

from custom_components.parentsquare.api import ParentSquareClient, session_store_key


@dataclass
class _FakeResponse:
    status_code: int
    url: str
    text: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    json_data: Any = None


def test_default_session_sends_browser_accept_and_user_agent() -> None:
    async def run() -> None:
        client = ParentSquareClient("parent@example.test", "secret")
        try:
            assert client._owns_session is True
            headers = client._session.headers
            assert "text/html" in headers["Accept"]
            assert "Chrome/" in headers["User-Agent"]
            assert headers["Accept-Language"] == "en-US,en;q=0.9"
        finally:
            await client.close()
        assert client._session.closed is True

    asyncio.run(run())


def test_export_and_load_cookies_round_trip() -> None:
    async def run() -> None:
        client = ParentSquareClient(
            "parent@example.test",
            "secret",
            cookies={"ps_s": "synthetic-token", "": "ignored"},
        )
        try:
            assert client.export_cookies() == {"ps_s": "synthetic-token"}
            client.load_cookies({"ps_s": "rotated-token"})
            assert client.export_cookies() == {"ps_s": "rotated-token"}
        finally:
            await client.close()

    asyncio.run(run())


def test_ensure_authenticated_tolerates_front_page_403_and_logs_in() -> None:
    async def run() -> None:
        client = ParentSquareClient("parent@example.test", "secret")
        try:
            login_calls = 0

            async def fake_login() -> None:
                nonlocal login_calls
                login_calls += 1
                client._authenticated = True

            async def fake_request_403(method: str, path: str, **kwargs: Any) -> _FakeResponse:
                raise AccessDeniedError("HTTP 403")

            client.login = fake_login  # type: ignore[method-assign]
            client._request = fake_request_403  # type: ignore[method-assign]
            await client.ensure_authenticated()
            assert login_calls == 1
            assert client._authenticated is True

            client._authenticated = False

            async def fake_request_signed_in(
                method: str, path: str, **kwargs: Any
            ) -> _FakeResponse:
                return _FakeResponse(
                    200,
                    "https://www.parentsquare.com/",
                    text="<script>gon.user_id = 42;</script>",
                )

            client._request = fake_request_signed_in  # type: ignore[method-assign]
            await client.ensure_authenticated()
            assert login_calls == 1
            assert client._authenticated is True
        finally:
            await client.close()

    asyncio.run(run())


def test_check_response_403_includes_safe_url_without_query() -> None:
    async def run() -> None:
        client = ParentSquareClient("parent@example.test", "secret")
        try:
            response = _FakeResponse(
                403,
                "https://www.parentsquare.com/signin?contact_value=secret@example.test",
                text="<html>403 Forbidden</html>",
                headers={"Content-Type": "text/html"},
            )
            with pytest.raises(AccessDeniedError) as exc_info:
                client._check_response(response)
            message = str(exc_info.value)
            assert "https://www.parentsquare.com/signin" in message
            assert "secret@example.test" not in message
        finally:
            await client.close()

    asyncio.run(run())


def test_submit_mfa_code_follows_same_origin_redirect_and_ignores_external() -> None:
    async def run() -> None:
        client = ParentSquareClient("parent@example.test", "secret")
        try:
            requested: list[tuple[str, str]] = []

            async def fake_request(method: str, path: str, **kwargs: Any) -> _FakeResponse:
                requested.append((method, path))
                if method == "POST":
                    return _FakeResponse(
                        200,
                        "https://www.parentsquare.com/mfa/submit",
                        json_data={"redirect_url": current_redirect},
                    )
                return _FakeResponse(200, redirect_final_url)

            client._request = fake_request  # type: ignore[method-assign]

            current_redirect = "/feeds"
            redirect_final_url = "https://www.parentsquare.com/feeds"
            client._pending_mfa = {
                "contact_method": "email",
                "contact_hint": "p***@example.test",
                "csrf_token": "csrf-1",
            }
            await client.submit_mfa_code(" 123456 ")
            assert requested == [("POST", "/mfa/submit"), ("GET", "/feeds")]
            assert client._authenticated is True
            assert client._pending_mfa is None

            requested.clear()
            current_redirect = "https://www.parentsquare.com/feeds?welcome=1"
            client._authenticated = False
            client._pending_mfa = {
                "contact_method": "email",
                "contact_hint": "p***@example.test",
                "csrf_token": "csrf-2",
            }
            await client.submit_mfa_code("654321")
            assert requested == [("POST", "/mfa/submit"), ("GET", "/feeds?welcome=1")]
            assert client._authenticated is True

            requested.clear()
            current_redirect = "https://evil.example/phish"
            client._authenticated = False
            client._pending_mfa = {
                "contact_method": "email",
                "contact_hint": "p***@example.test",
                "csrf_token": "csrf-3",
            }
            await client.submit_mfa_code("111222")
            assert requested == [("POST", "/mfa/submit")]
            assert client._authenticated is True

            requested.clear()
            current_redirect = "/feeds"
            redirect_final_url = "https://www.parentsquare.com/signin"
            client._authenticated = False
            client._pending_mfa = {
                "contact_method": "email",
                "contact_hint": "p***@example.test",
                "csrf_token": "csrf-4",
            }
            with pytest.raises(AuthenticationError):
                await client.submit_mfa_code("333444")
        finally:
            await client.close()

    asyncio.run(run())


def test_session_store_key_normalizes_and_hashes_username() -> None:
    key_a = session_store_key(" Alice@Example.Test ")
    key_b = session_store_key("alice@example.test")
    assert key_a == key_b
    assert key_a.startswith("parentsquare.session.")
    assert "alice" not in key_a
    assert "example" not in key_a


def test_fetch_posts_group_posts_and_notices_use_updated_parsers() -> None:
    async def run() -> None:
        client = ParentSquareClient("parent@example.test", "secret")
        try:
            feed_html = """
            <div id="feeds-list">
              <div class="ps-box">
                <div class="feed-title"><span role="heading">Hello Families</span></div>
                <div class="feed-metadata"><a class="user-name">Ms. Smith</a></div>
                <div id="feed_77"><div class="description">Welcome! Read More</div></div>
              </div>
            </div>
            """
            notices_html = """
            <div class="ps-box notice-type-alert">
              <div class="feed-title"><span class="notice-title"><a href="/feeds/88">Alert: Early Dismissal</a></span></div>
              <div class="tab-content"><div class="tab-pane active">Dismissing at 1 PM.</div></div>
            </div>
            """

            async def fake_get(path: str, **kwargs: Any) -> _FakeResponse:
                if path.endswith("/notices"):
                    return _FakeResponse(
                        200, f"https://www.parentsquare.com{path}", text=notices_html
                    )
                return _FakeResponse(200, f"https://www.parentsquare.com{path}", text=feed_html)

            client._authenticated_get = fake_get  # type: ignore[method-assign]

            school = School(10, "School A")
            group = Group(20, "Bus Route 1", 10, "School A")

            school_posts = await client.fetch_posts(school)
            assert len(school_posts) == 1
            assert school_posts[0].title == "Hello Families"
            assert school_posts[0].author == "Ms. Smith"
            assert school_posts[0].summary == "Welcome!"

            group_posts = await client.fetch_group_posts(school, group)
            assert len(group_posts) == 1
            assert group_posts[0].group_id == 20
            assert group_posts[0].group_name == "Bus Route 1"

            notices = await client.fetch_notices(school)
            assert len(notices) == 1
            assert notices[0].id == "88"
            assert notices[0].title == "Early Dismissal"
            assert notices[0].notice_type == "alert"
        finally:
            await client.close()

    asyncio.run(run())
