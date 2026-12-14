"""HTML parsers for ParentSquare feeds and school notices."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag
from parentsquare import Post, School

_IGNORED_LINK_LABELS = frozenset({"read more", "comment", "appreciate", "print", "download"})
_READ_MORE_RE = re.compile(r"\s*Read More\s*$", re.IGNORECASE)
_NOTICE_PREFIX_RE = re.compile(r"^(Alert|Document):\s*", re.IGNORECASE)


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
    box: Tag, href: str | None, school_id: int, notice_type: str, title: str, date_text: str | None
) -> str:
    box_id = str(box.get("id") or "")
    box_match = re.match(r"notice_(.+)", box_id)
    if box_match:
        return box_match.group(1)
    if href:
        href_match = re.search(r"/(?:notices|feeds)/(\w+)", href)
        if href_match:
            return href_match.group(1)
    raw = f"{school_id}|{notice_type}|{title}|{date_text or ''}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"notice_{digest}"


def parse_notices(
    html: str,
    *,
    base_url: str,
    school: School,
) -> list[Notice]:
    """Parse ``/schools/{id}/notices`` HTML into typed ``Notice`` records."""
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
        published_at = _parse_datetime(timestamp or date_text)
        summary = _extract_notice_summary(box)
        notice_id = _notice_id(box, href, school.id, notice_type, title, date_text)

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
            )
        )
    return notices
