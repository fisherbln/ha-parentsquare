from datetime import datetime, timezone

from parentsquare import Post

from custom_components.parentsquare.helpers import (
    notice_event_attributes,
    post_event_attributes,
)
from custom_components.parentsquare.parsers import Notice


def test_event_attributes_do_not_include_body_or_attachments() -> None:
    post = Post(
        id="123",
        title="Field trip",
        author="School Office",
        published_at=datetime(2026, 10, 20, tzinfo=timezone.utc),
        source_url="https://www.parentsquare.com/feeds/123",
        school_id=101,
        school_name="School",
        summary="Private body text",
    )
    attrs = post_event_attributes(post)
    assert attrs["id"] == "123"
    assert "summary" not in attrs
    assert "body" not in attrs
    assert "attachments" not in attrs
    assert "group_name" in attrs


def test_notice_event_attributes_do_not_include_body_or_attachments() -> None:
    notice = Notice(
        id="456",
        title="Weather alert",
        notice_type="alert",
        published_at=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
        date_text="2026-12-14T12:00:00Z",
        source_url="https://www.parentsquare.com/feeds/456",
        school_id=101,
        school_name="School",
        summary="Private alert body text",
    )
    attrs = notice_event_attributes(notice)
    assert attrs["id"] == "456"
    assert attrs["notice_type"] == "alert"
    assert "summary" not in attrs
    assert "body" not in attrs
    assert "attachments" not in attrs
