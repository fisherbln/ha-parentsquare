"""HTML parsers for ParentSquare feeds and school notices.

``parse_notices`` is adapted from the notices parser in psquare-mcp
(https://github.com/thehesiod/psquare-mcp), Copyright (c) 2026 Alexander Mohr,
MIT License, and ``parse_feed_posts`` follows the page selectors of its feed
parser. See THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag
from parentsquare import Post, School

_IGNORED_LINK_LABELS = frozenset({"read more", "comment", "appreciate", "print", "download"})
_READ_MORE_RE = re.compile(r"\s*Read More\s*$", re.IGNORECASE)
_NOTICE_PREFIX_RE = re.compile(r"^(Alert|Document):\s*", re.IGNORECASE)

_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_TIME_PATTERN = (
    r"(?:,?\s+(?:at\s+)?(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>[ap])\.?m\.?)?"
)
# "Monday, Dec 14 at 5:10 AM", "Dec 14, 2026 at 5:10 AM", "December 14 5:10 pm", "Dec 10, 2026"
_DISPLAY_DATE_RE = re.compile(
    r"^(?:(?P<weekday>[a-z]+)\.?,?\s+)?(?P<month>[a-z]+)\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?"
    r"(?:,?\s+(?P<year>\d{4}))?" + _TIME_PATTERN + r"$",
    re.IGNORECASE,
)
# "Today at 5:10 AM", "Yesterday at 5:10 AM"
_RELATIVE_DATE_RE = re.compile(
    r"^(?P<relative>today|yesterday)" + _TIME_PATTERN + r"$", re.IGNORECASE
)
# Display dates without a year may be at most this far ahead of "now".
_FUTURE_TOLERANCE = timedelta(days=1, hours=12)


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    if raw.isdigit():
        number = float(raw)
        if number > 10_000_000_000:
            number /= 1000
        return datetime.fromtimestamp(number, tz=timezone.utc)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _name_index(value: str | None, names: tuple[str, ...]) -> int | None:
    """Return the index of a full or abbreviated (3+ letters) month/weekday name."""
    if not value:
        return None
    word = value.casefold()
    if len(word) < 3:
        return None
    for index, name in enumerate(names):
        if name.startswith(word):
            return index
    return None


def _wall_time(match: re.Match[str]) -> tuple[int, int] | None:
    """Return (hour, minute) from a 12-hour time group, (0, 0) when absent."""
    if match.group("hour") is None:
        return (0, 0)
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or 0)
    if not 1 <= hour <= 12 or minute > 59:
        return None
    if match.group("ampm").casefold() == "p":
        hour = hour % 12 + 12
    else:
        hour %= 12
    return hour, minute


def _parse_display_datetime(
    value: str, *, tz: tzinfo, now: datetime | None = None
) -> datetime | None:
    """Parse ParentSquare's local display dates such as ``Monday, Dec 14 at 5:10 AM``.

    The text is a wall-clock time in ``tz``. A missing year is inferred so the
    result is in the past (or at most about a day ahead of ``now``); a weekday,
    when present, picks the year it matches.
    """
    raw = " ".join(value.split())
    local_now = (now or datetime.now(tz)).astimezone(tz)

    relative = _RELATIVE_DATE_RE.match(raw)
    if relative:
        wall = _wall_time(relative)
        if wall is None:
            return None
        day = local_now.date()
        if relative.group("relative").casefold() == "yesterday":
            day -= timedelta(days=1)
        return datetime(day.year, day.month, day.day, *wall, tzinfo=tz)

    match = _DISPLAY_DATE_RE.match(raw)
    if not match:
        return None
    month = _name_index(match.group("month"), _MONTHS)
    weekday = _name_index(match.group("weekday"), _WEEKDAYS)
    wall = _wall_time(match)
    if month is None or wall is None or (match.group("weekday") and weekday is None):
        return None
    day = int(match.group("day"))

    def build(year: int) -> datetime | None:
        try:
            return datetime(year, month + 1, day, *wall, tzinfo=tz)
        except ValueError:
            return None

    if match.group("year"):
        return build(int(match.group("year")))

    latest = local_now + _FUTURE_TOLERANCE
    candidates = [
        candidate
        for year in range(local_now.year + 1, local_now.year - 2, -1)
        if (candidate := build(year)) is not None and candidate <= latest
    ]
    if weekday is not None:
        matching = [candidate for candidate in candidates if candidate.weekday() == weekday]
        if matching:
            return matching[0]
    return candidates[0] if candidates else None


def _parse_notice_datetime(
    value: str | None, *, tz: tzinfo | None = None, now: datetime | None = None
) -> datetime | None:
    """Parse a notice timestamp: epoch/ISO/RFC 2822 first, then local display text."""
    parsed = _parse_datetime(value)
    if parsed is not None or not value:
        return parsed
    try:
        return _parse_display_datetime(value, tz=tz or timezone.utc, now=now)
    except (OverflowError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class Notice:
    """A ParentSquare school alert or secure document notice."""

    id: str
    title: str
    notice_type: str
    published_at: datetime | None
    date_text: str | None
    source_url: str
    school_id: int
    school_name: str
    summary: str | None = None
    # Every school the notice was posted to; filled when copies are merged.
    school_ids: tuple[int, ...] = ()
    school_names: tuple[str, ...] = ()


def notice_key(notice: Notice) -> str:
    """Return a school-independent key for one notice's content.

    A district-wide alert appears once per school, sometimes with a different
    page ID per school, so notices are matched by type, title and date. The
    parsed time is preferred over the display text, which can change between
    polls (for example from "Today at ..." to "Monday, Dec 14 at ...").
    """
    if notice.published_at is not None:
        when = notice.published_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    else:
        when = " ".join((notice.date_text or "").split()).casefold()
    title = " ".join(notice.title.split()).casefold()
    raw = f"{notice.notice_type}|{title}|{when}"
    return f"{notice.notice_type}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def _clean_text(raw: str | None) -> str:
    return " ".join((raw or "").split())


def _extract_post_title(container: Tag, post_id: str) -> str:
    """Find a post title in the enclosing card container."""
    selectors = (
        '[role="heading"]',
        ".feed-title .subject a",
        ".subject a",
        ".subject",
        ".feed-title",
        "h1",
        "h2",
        "h3",
        "h4",
    )
    for selector in selectors:
        element = container.select_one(selector)
        if element is not None:
            text = _clean_text(element.get_text(" ", strip=True))
            if text:
                return text

    feed_link_re = re.compile(rf"/feeds/{re.escape(post_id)}(?:\b|[/?#])")
    for link in container.find_all("a", href=True):
        href = str(link.get("href") or "")
        if not feed_link_re.search(href):
            continue
        text = _clean_text(link.get_text(" ", strip=True))
        if text and text.casefold() not in _IGNORED_LINK_LABELS:
            return text
    return ""


def _extract_post_author(container: Tag) -> str | None:
    """Find the post author in the enclosing card container."""
    author_el = container.select_one("a.user-name") or container.find(
        class_=re.compile(r"user-name")
    )
    if author_el is None:
        author_el = container.select_one('.feed-metadata a[href*="/users/"]') or (
            container.select_one(".author")
        )
    if author_el is None:
        return None
    author = _clean_text(author_el.get_text(" ", strip=True))
    return author or None


def _extract_post_summary(container: Tag) -> str | None:
    """Extract summary text, preferring expanded text and stripping 'Read More'."""
    text = ""
    expanded_el = container.select_one(".expanded-text")
    if expanded_el is not None:
        expanded_desc = expanded_el.select_one(".description") or expanded_el
        text = _clean_text(expanded_desc.get_text(" ", strip=True))
    if not text:
        desc_el = container.select_one(".description") or container.find(
            class_=re.compile(r"description")
        )
        if desc_el is not None:
            text = _clean_text(desc_el.get_text(" ", strip=True))
    if not text:
        return None
    cleaned = _READ_MORE_RE.sub("", text).strip()
    return cleaned or None


def parse_feed_posts(
    html: str,
    *,
    base_url: str,
    school: School,
    group_id: int | None = None,
    group_name: str | None = None,
) -> list[Post]:
    """Parse ParentSquare feed HTML, looking at enclosing ``div.ps-box`` cards."""
    soup = BeautifulSoup(html, "html.parser")
    posts: list[Post] = []
    seen_ids: set[str] = set()
    for feed in soup.find_all(id=re.compile(r"^feed_")):
        match = re.match(r"feed_(.+)", str(feed.get("id") or ""))
        if not match:
            continue
        post_id = match.group(1)
        if post_id in seen_ids:
            continue
        seen_ids.add(post_id)

        container = feed.find_parent("div", class_="ps-box") or feed
        title = _extract_post_title(container, post_id)
        author = _extract_post_author(container)
        time_el = container.find(class_=re.compile(r"time-ago"))
        timestamp = str(time_el.get("data-timestamp") or "") if time_el else ""
        published_at = _parse_datetime(
            timestamp or (time_el.get_text(" ", strip=True) if time_el else None)
        )
        summary = _extract_post_summary(container)

        href = None
        for link in container.find_all("a", href=True):
            link_href = str(link.get("href") or "")
            if re.search(r"/feeds/\w+", link_href):
                href = link_href
                break
        source_url = urljoin(base_url, href or f"/feeds/{post_id}")
        posts.append(
            Post(
                id=str(post_id),
                title=title,
                author=author,
                published_at=published_at,
                source_url=source_url,
                school_id=school.id,
                school_name=school.name,
                summary=summary,
                group_id=group_id,
                group_name=group_name,
            )
        )
    return posts


def _extract_notice_summary(box: Tag) -> str | None:
    """Extract summary text from active tab panes or notice description."""
    candidates = [
        box.select_one(".tab-content .tab-pane.active"),
        *box.select(".tab-content .tab-pane"),
        box.select_one(".description"),
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        text = _clean_text(candidate.get_text(" ", strip=True))
        cleaned = _READ_MORE_RE.sub("", text).strip()
        if cleaned:
            return cleaned
    return None


def _notice_id(
    box: Tag, href: str | None, notice_type: str, title: str, date_text: str | None
) -> str:
    box_id = str(box.get("id") or "")
    box_match = re.match(r"notice_(.+)", box_id)
    if box_match:
        return box_match.group(1)
    if href:
        href_match = re.search(r"/(?:notices|feeds)/(\w+)", href)
        if href_match:
            return href_match.group(1)
    # No school ID here: the same alert posted to several schools shares one ID.
    raw = f"{notice_type}|{title}|{date_text or ''}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"notice_{digest}"


def parse_notices(
    html: str,
    *,
    base_url: str,
    school: School,
    tz: tzinfo | None = None,
    now: datetime | None = None,
) -> list[Notice]:
    """Parse ``/schools/{id}/notices`` HTML into typed ``Notice`` records.

    Display dates without a UTC offset are read as wall-clock times in ``tz``
    (UTC when not given); ``now`` is used to infer a missing year.
    """
    soup = BeautifulSoup(html, "html.parser")
    notices: list[Notice] = []
    for box in soup.find_all("div", class_="ps-box"):
        raw_classes = box.get("class")
        classes = set(raw_classes) if isinstance(raw_classes, list) else set()
        if "notice-type-alert" in classes:
            notice_type = "alert"
        elif "notice-type-document" in classes:
            notice_type = "document"
        else:
            continue

        title_el = box.select_one("span.notice-title") or box.select_one(".feed-title")
        raw_title = _clean_text(title_el.get_text(" ", strip=True)) if title_el else ""
        title = _NOTICE_PREFIX_RE.sub("", raw_title).strip()

        link = title_el.find("a", href=True) if title_el else None
        href = str(link.get("href") or "") if link else None
        source_url = urljoin(base_url, href or f"/schools/{school.id}/notices")

        time_el = box.find(class_=re.compile(r"time-ago"))
        timestamp = str(time_el.get("data-timestamp") or "") if time_el else ""
        date_text: str | None = _clean_text(time_el.get_text(" ", strip=True)) if time_el else None
        if not date_text:
            metadata = box.find("div", class_="feed-metadata")
            if metadata is not None:
                for span in metadata.find_all("span", recursive=False):
                    text = _clean_text(span.get_text(" ", strip=True))
                    if not text or text == "•":
                        continue
                    span_classes = span.get("class")
                    if isinstance(span_classes, list) and "text-dark" in span_classes:
                        continue
                    date_text = text
                    break
        published_at = _parse_notice_datetime(timestamp or date_text, tz=tz, now=now)
        summary = _extract_notice_summary(box)
        notice_id = _notice_id(box, href, notice_type, title, date_text)

        notices.append(
            Notice(
                id=notice_id,
                title=title,
                notice_type=notice_type,
                published_at=published_at,
                date_text=date_text or None,
                source_url=source_url,
                school_id=school.id,
                school_name=school.name,
                summary=summary,
                school_ids=(school.id,),
                school_names=(school.name,),
            )
        )
    return notices
