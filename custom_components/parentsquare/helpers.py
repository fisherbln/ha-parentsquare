from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from parentsquare import CalendarEvent, Post

from .parsers import Notice


def post_event_attributes(post: Post) -> dict[str, Any]:
    """Return the deliberately small, privacy-conscious event payload."""
    return {
        "id": post.id,
        "title": post.title,
        "author": post.author,
        "published_at": post.published_at.isoformat() if post.published_at else None,
        "source_url": post.source_url,
        "school_id": post.school_id,
        "school_name": post.school_name,
        "group_id": post.group_id,
        "group_name": post.group_name,
    }


def notice_event_attributes(notice: Notice) -> dict[str, Any]:
    """Return a small, privacy-conscious notice/alert event payload."""
    return {
        "id": notice.id,
        "title": notice.title,
        "notice_type": notice.notice_type,
        "published_at": notice.published_at.isoformat() if notice.published_at else None,
        "date_text": notice.date_text,
        "source_url": notice.source_url,
        "school_id": notice.school_id,
        "school_name": notice.school_name,
        "school_ids": list(notice.school_ids or (notice.school_id,)),
        "school_names": list(notice.school_names or (notice.school_name,)),
    }


def as_local_datetime(value: date | datetime, tzinfo) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(tzinfo) if value.tzinfo else value.replace(tzinfo=tzinfo)
    return datetime.combine(value, time.min, tzinfo=tzinfo)


def overlaps(event: CalendarEvent, start: datetime, end: datetime, tzinfo) -> bool:
    event_start = as_local_datetime(event.start, tzinfo)
    event_end = as_local_datetime(event.end, tzinfo)
    return event_start < end and event_end > start
