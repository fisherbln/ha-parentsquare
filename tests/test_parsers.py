from __future__ import annotations

from datetime import datetime, timezone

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
