from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from parentsquare import School

from custom_components.parentsquare.parsers import parse_feed_posts, parse_notices


def test_parse_feed_posts_reads_enclosing_ps_box_and_strips_read_more() -> None:
    html = """
    <div id="feeds-list">
      <div class="ps-box">
        <div class="feed-title">
          <div class="subject"><a href="/feeds/101"><span role="heading">Snow Day Schedule</span></a></div>
        </div>
        <div class="feed-metadata">
          <a class="user-name" href="/users/9">Principal Office</a>
          <span class="time-ago" data-timestamp="2026-12-14T12:00:00Z">Dec 14</span>
        </div>
        <div class="feed">
          <div id="feed_101">
            <div class="description truncated-text">Short text Read More</div>
            <div class="expanded-text" style="display: none">
              <div class="description">School is closed tomorrow due to winter weather. Read More</div>
            </div>
          </div>
        </div>
      </div>
      <div class="ps-box">
        <div class="feed-title">
          <div class="subject"><a href="/feeds/102">Bus Update</a></div>
        </div>
        <div class="feed-metadata">
          <a href="/users/12">Transportation</a>
          <span class="time-ago" data-timestamp="2026-12-14T13:00:00Z">Dec 14</span>
        </div>
        <div id="feed_102">
          <div class="description">Route 10 is running on time.</div>
        </div>
      </div>
      <div class="ps-box">
        <div id="feed_103">
          <div class="description">Untitled note only</div>
        </div>
      </div>
    </div>
    """
    school = School(10, "School A")
    posts = parse_feed_posts(html, base_url="https://www.parentsquare.com", school=school)

    assert len(posts) == 3

    assert posts[0].id == "101"
    assert posts[0].title == "Snow Day Schedule"
    assert posts[0].author == "Principal Office"
    assert posts[0].published_at == datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    assert posts[0].summary == "School is closed tomorrow due to winter weather."
    assert posts[0].source_url == "https://www.parentsquare.com/feeds/101"

    assert posts[1].id == "102"
    assert posts[1].title == "Bus Update"
    assert posts[1].author == "Transportation"
    assert posts[1].summary == "Route 10 is running on time."

    assert posts[2].id == "103"
    assert posts[2].title == ""
    assert posts[2].author is None
    assert posts[2].summary == "Untitled note only"


def test_parse_notices_extracts_alerts_and_documents_and_ignores_other_boxes() -> None:
    html = """
    <div class="ps-box notice-type-alert">
      <div class="notice-title-icon-container">
        <div class="feed-title">
          <span class="notice-title"><a href="/feeds/501">Alert: School Closed Tuesday</a></span>
        </div>
      </div>
      <div class="feed-metadata">
        <span>2026-12-14T11:30:00Z</span>
        <span>•</span>
        <span class="text-dark">School A</span>
      </div>
      <div class="tab-content">
        <div class="tab-pane active">All campuses are closed due to ice. Read More</div>
      </div>
    </div>
    <div class="ps-box notice-type-document">
      <div class="feed-title">
        <span class="notice-title">Document: Winter Handbook</span>
      </div>
      <div class="feed-metadata">
        <span>Dec 10, 2026</span>
      </div>
      <div class="tab-content">
        <div class="tab-pane">Updated guidelines attached.</div>
      </div>
    </div>
    <div class="ps-box regular-card">
      <span>Not a notice</span>
    </div>
    """
    school = School(10, "School A")
    notices = parse_notices(html, base_url="https://www.parentsquare.com", school=school)

    assert len(notices) == 2

    alert = notices[0]
    assert alert.id == "501"
    assert alert.notice_type == "alert"
    assert alert.title == "School Closed Tuesday"
    assert alert.source_url == "https://www.parentsquare.com/feeds/501"
    assert alert.published_at == datetime(2026, 12, 14, 11, 30, tzinfo=timezone.utc)
    assert alert.date_text == "2026-12-14T11:30:00Z"
    assert alert.summary == "All campuses are closed due to ice."

    doc = notices[1]
    assert doc.id.startswith("notice_")
    assert doc.notice_type == "document"
    assert doc.title == "Winter Handbook"
    assert doc.source_url == "https://www.parentsquare.com/schools/10/notices"
    assert doc.summary == "Updated guidelines attached."


_NEW_YORK = ZoneInfo("America/New_York")
# 17:00 UTC on Monday, Dec 14, 2026 is noon in New York.
_NOW = datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc)


def _alert_html(date_text: str, *, title: str = "Snow Day: Dec. 14, 2026") -> str:
    return f"""
    <div class="ps-box notice-type-alert">
      <div class="feed-title"><span class="notice-title">Alert: {title}</span></div>
      <div class="feed-metadata">
        <span>{date_text}</span>
        <span>•</span>
        <span class="text-dark">Example Elementary</span>
      </div>
      <div class="tab-content"><div class="tab-pane active">No school today.</div></div>
    </div>
    """


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Monday, Dec 14 at 5:10 AM", datetime(2026, 12, 14, 5, 10)),
        ("Dec 14 at 5:10 AM", datetime(2026, 12, 14, 5, 10)),
        ("monday,  DECEMBER 14   at 5:10 am", datetime(2026, 12, 14, 5, 10)),
        ("Mon, Dec 14 5:10 PM", datetime(2026, 12, 14, 17, 10)),
        ("Dec 14, 2026 at 5:10 AM", datetime(2026, 12, 14, 5, 10)),
        ("Sunday, Dec 13, 2026 at 12:05 AM", datetime(2026, 12, 13, 0, 5)),
        ("Saturday, Dec 12 at 12:30 PM", datetime(2026, 12, 12, 12, 30)),
        ("Sept 3 at 7 AM", datetime(2026, 9, 3, 7, 0)),
        ("Dec 10, 2026", datetime(2026, 12, 10, 0, 0)),
        ("Today at 5:10 AM", datetime(2026, 12, 14, 5, 10)),
        ("Yesterday at 9:45 PM", datetime(2026, 12, 13, 21, 45)),
        # Tomorrow is within the small future tolerance; next week is not, so last year.
        ("Dec 15 at 7:00 AM", datetime(2026, 12, 15, 7, 0)),
        ("Dec 21 at 7:00 AM", datetime(2025, 12, 21, 7, 0)),
    ],
)
def test_parse_notices_reads_local_display_dates(text: str, expected: datetime) -> None:
    school = School(111, "Example Elementary")
    notices = parse_notices(
        _alert_html(text),
        base_url="https://www.parentsquare.com",
        school=school,
        tz=_NEW_YORK,
        now=_NOW,
    )

    assert len(notices) == 1
    assert notices[0].date_text == " ".join(text.split())
    assert notices[0].published_at == expected.replace(tzinfo=_NEW_YORK)
    assert notices[0].published_at.utcoffset() is not None


def test_display_dates_are_local_wall_clock_times_in_the_given_timezone() -> None:
    school = School(111, "Example Elementary")
    html = _alert_html("Monday, Dec 14 at 5:10 AM")

    local = parse_notices(html, base_url="https://x.test", school=school, tz=_NEW_YORK, now=_NOW)
    assert local[0].published_at == datetime(2026, 12, 14, 10, 10, tzinfo=timezone.utc)

    utc_default = parse_notices(html, base_url="https://x.test", school=school, now=_NOW)
    assert utc_default[0].published_at == datetime(2026, 12, 14, 5, 10, tzinfo=timezone.utc)

    # Summer dates use daylight time.
    summer = parse_notices(
        _alert_html("Jul 4, 2026 at 9:00 AM"),
        base_url="https://x.test",
        school=school,
        tz=_NEW_YORK,
        now=_NOW,
    )
    assert summer[0].published_at == datetime(2026, 7, 4, 13, 0, tzinfo=timezone.utc)


def test_display_dates_infer_the_year_across_new_year() -> None:
    school = School(111, "Example Elementary")
    # 12:30 AM on New Year's Day in New York.
    new_year = datetime(2027, 1, 1, 5, 30, tzinfo=timezone.utc)

    def parse(text: str) -> datetime | None:
        notices = parse_notices(
            _alert_html(text), base_url="https://x.test", school=school, tz=_NEW_YORK, now=new_year
        )
        return notices[0].published_at

    assert parse("Thursday, Dec 31 at 11:50 PM") == datetime(2026, 12, 31, 23, 50, tzinfo=_NEW_YORK)
    assert parse("Dec 31 at 11:50 PM") == datetime(2026, 12, 31, 23, 50, tzinfo=_NEW_YORK)
    assert parse("Friday, Jan 1 at 12:15 AM") == datetime(2027, 1, 1, 0, 15, tzinfo=_NEW_YORK)
    assert parse("Yesterday at 11:50 PM") == datetime(2026, 12, 31, 23, 50, tzinfo=_NEW_YORK)

    # Without a weekday the most recent past Dec 14 is used; a weekday can pick an
    # earlier year when only that year matches it.
    late = datetime(2027, 12, 20, 12, 0, tzinfo=timezone.utc)
    notices = parse_notices(
        _alert_html("Monday, Dec 14 at 5:10 AM"),
        base_url="https://x.test",
        school=school,
        tz=_NEW_YORK,
        now=late,
    )
    assert notices[0].published_at == datetime(2026, 12, 14, 5, 10, tzinfo=_NEW_YORK)
    notices = parse_notices(
        _alert_html("Dec 14 at 5:10 AM"),
        base_url="https://x.test",
        school=school,
        tz=_NEW_YORK,
        now=late,
    )
    assert notices[0].published_at == datetime(2027, 12, 14, 5, 10, tzinfo=_NEW_YORK)


@pytest.mark.parametrize(
    "text",
    [
        "Posted recently",
        "Funday, Dec 14 at 5:10 AM",
        "Smarch 14 at 5:10 AM",
        "Dec 32 at 5:10 AM",
        "Feb 30, 2026",
        "Dec 14 at 13:10 PM",
        "Dec 14 at 5:61 AM",
        "Dec 14, 99999 at 5:10 AM",
        "Today at noon",
        "12/14/2026",
    ],
)
def test_unparseable_display_dates_keep_text_without_timestamp(text: str) -> None:
    notices = parse_notices(
        _alert_html(text),
        base_url="https://x.test",
        school=School(111, "Example Elementary"),
        tz=_NEW_YORK,
        now=_NOW,
    )
    assert len(notices) == 1
    assert notices[0].published_at is None
    assert notices[0].date_text == text


def test_fallback_notice_id_does_not_depend_on_school() -> None:
    html = _alert_html("Monday, Dec 14 at 5:10 AM")
    first = parse_notices(html, base_url="https://x.test", school=School(111, "Example Elementary"))
    second = parse_notices(html, base_url="https://x.test", school=School(222, "Example Middle"))

    assert first[0].id == second[0].id
    assert first[0].school_ids == (111,)
    assert second[0].school_names == ("Example Middle",)
