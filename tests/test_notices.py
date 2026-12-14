"""One alert posted to several schools is reported once, across polls and upgrades."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from parentsquare import School

from custom_components.parentsquare.coordinator import ParentSquareCoordinator, ParentSquareData
from custom_components.parentsquare.event import ParentSquareAlertEvent
from custom_components.parentsquare.history import NoticeTracker
from custom_components.parentsquare.parsers import Notice, notice_key, parse_notices
from custom_components.parentsquare.selection import merge_notices
from custom_components.parentsquare.sensor import ParentSquareLatestAlertSensor

_TZ = ZoneInfo("America/Chicago")
_NOW = datetime(2026, 12, 14, 18, 0, tzinfo=timezone.utc)
_SCHOOL_A = School(111, "Example Elementary")
_SCHOOL_B = School(222, "Example Middle")


def _page(*boxes: str) -> str:
    return "\n".join(boxes)


def _alert_box(title: str, date_text: str, *, box_id: str | None = None) -> str:
    id_attr = f' id="notice_{box_id}"' if box_id else ""
    return f"""
    <div class="ps-box notice-type-alert"{id_attr}>
      <div class="feed-title"><span class="notice-title">Alert: {title}</span></div>
      <div class="feed-metadata"><span>{date_text}</span></div>
      <div class="tab-content"><div class="tab-pane active">Invented alert text.</div></div>
    </div>
    """


def _document_box(title: str, date_text: str) -> str:
    return f"""
    <div class="ps-box notice-type-document">
      <div class="feed-title"><span class="notice-title">Document: {title}</span></div>
      <div class="feed-metadata"><span>{date_text}</span></div>
    </div>
    """


_SNOW_DAY = _alert_box("Snow Day: Dec. 14, 2026", "Monday, Dec 14 at 5:10 AM")


def _parse(html: str, school: School) -> list[Notice]:
    return parse_notices(
        html, base_url="https://www.parentsquare.com", school=school, tz=_TZ, now=_NOW
    )


def _poll(
    tracker: NoticeTracker, *pages: tuple[str, School], complete: bool = True
) -> tuple[list[Notice], list[Notice]]:
    """Mimic one coordinator update: parse each school, merge, then track.

    ``complete=False`` means some other school's page failed in this poll.
    """
    parsed: list[Notice] = []
    for html, school in pages:
        parsed.extend(_parse(html, school))
    notices = merge_notices(parsed)
    return notices, tracker.update(notices, complete=complete)


def _fired_alerts(new_notices: list[Notice]) -> list[dict[str, Any]]:
    """Run the 'New alert' event entity and return the payloads it fired."""
    coordinator = SimpleNamespace(
        data=ParentSquareData(
            posts=(), calendar_events=(), new_posts=(), new_notices=tuple(new_notices)
        ),
        device_info={"identifiers": {("parentsquare", "entry-1")}},
        last_update_success=True,
    )
    entity = ParentSquareAlertEvent(coordinator, SimpleNamespace(entry_id="entry-1"))  # type: ignore[arg-type]
    fired: list[dict[str, Any]] = []
    entity._trigger_event = lambda event_type, attrs=None: fired.append(attrs or {})  # type: ignore[method-assign]
    entity.async_write_ha_state = lambda: None  # type: ignore[method-assign]
    entity._handle_coordinator_update()
    return fired


def test_same_alert_from_two_schools_is_one_notice_listing_both_schools() -> None:
    notices = merge_notices([*_parse(_SNOW_DAY, _SCHOOL_A), *_parse(_SNOW_DAY, _SCHOOL_B)])

    assert len(notices) == 1
    alert = notices[0]
    assert alert.school_id == 111
    assert alert.school_name == "Example Elementary"
    assert alert.school_ids == (111, 222)
    assert alert.school_names == ("Example Elementary", "Example Middle")
    assert alert.published_at == datetime(2026, 12, 14, 5, 10, tzinfo=_TZ)

    sensor = ParentSquareLatestAlertSensor(
        SimpleNamespace(  # type: ignore[arg-type]
            data=ParentSquareData(
                posts=(), calendar_events=(), new_posts=(), notices=tuple(notices)
            ),
            device_info={},
            last_update_success=True,
        ),
        SimpleNamespace(entry_id="entry-1"),  # type: ignore[arg-type]
    )
    attrs = sensor.extra_state_attributes
    assert attrs["alert_count"] == 1
    assert attrs["notice_count"] == 1
    assert len(attrs["alerts"]) == 1
    assert attrs["school_id"] == 111
    assert attrs["school_ids"] == [111, 222]
    assert attrs["alerts"][0]["school_names"] == ["Example Elementary", "Example Middle"]


def test_merge_ignores_differing_page_ids_and_keeps_documents_and_distinct_alerts() -> None:
    page_a = _page(
        _alert_box("Snow Day: Dec. 14, 2026", "Monday, Dec 14 at 5:10 AM", box_id="9001"),
        _alert_box("Late Start", "Monday, Dec 14 at 5:10 AM"),
        _document_box("Winter Handbook", "Dec 10, 2026"),
    )
    page_b = _page(
        _alert_box("Snow Day: Dec. 14, 2026", "Monday, Dec 14 at 5:10 AM", box_id="9002"),
        _alert_box("Snow Day: Dec. 14, 2026", "Monday, Dec 7 at 5:10 AM"),
        _document_box("Winter Handbook", "Dec 10, 2026"),
    )
    notices = merge_notices([*_parse(page_a, _SCHOOL_A), *_parse(page_b, _SCHOOL_B)])

    assert [(n.notice_type, n.title, n.school_ids) for n in notices] == [
        ("alert", "Snow Day: Dec. 14, 2026", (111, 222)),
        ("alert", "Late Start", (111,)),
        ("document", "Winter Handbook", (111, 222)),
        ("alert", "Snow Day: Dec. 14, 2026", (222,)),
    ]
    # The first school's page ID is kept for the merged record.
    assert notices[0].id == "9001"


def test_notice_key_survives_relative_date_text_changes() -> None:
    today = _parse(_alert_box("Early Dismissal", "Today at 5:10 AM"), _SCHOOL_A)[0]
    later = _parse(_alert_box("Early Dismissal", "Monday, Dec 14 at 5:10 AM"), _SCHOOL_A)[0]
    assert notice_key(today) == notice_key(later)


def test_new_alert_event_fires_once_for_a_multi_school_alert() -> None:
    tracker = NoticeTracker()
    _poll(tracker, ("", _SCHOOL_A), ("", _SCHOOL_B))  # baseline, nothing posted yet

    _, new_notices = _poll(tracker, (_SNOW_DAY, _SCHOOL_A), (_SNOW_DAY, _SCHOOL_B))
    fired = _fired_alerts(new_notices)

    assert len(fired) == 1
    assert fired[0]["title"] == "Snow Day: Dec. 14, 2026"
    assert fired[0]["school_id"] == 111
    assert fired[0]["school_ids"] == [111, 222]
    assert fired[0]["school_names"] == ["Example Elementary", "Example Middle"]
    assert fired[0]["published_at"] == "2026-12-14T05:10:00-06:00"


def test_second_school_copy_in_a_later_poll_does_not_fire_again() -> None:
    tracker = NoticeTracker()
    _poll(tracker, ("", _SCHOOL_A), ("", _SCHOOL_B))

    # School B's page failed (or lagged) in this poll.
    _, first = _poll(tracker, (_SNOW_DAY, _SCHOOL_A))
    assert len(_fired_alerts(first)) == 1

    notices, second = _poll(tracker, (_SNOW_DAY, _SCHOOL_A), (_SNOW_DAY, _SCHOOL_B))
    assert _fired_alerts(second) == []
    assert notices[0].school_ids == (111, 222)

    # Only school B's copy is visible now; still the same alert.
    _, third = _poll(tracker, (_SNOW_DAY, _SCHOOL_B))
    assert _fired_alerts(third) == []


def _legacy_notice_id(school_id: int) -> str:
    """The per-school fallback ID 0.5.0 gave the snow-day alert."""
    raw = f"{school_id}|alert|Snow Day: Dec. 14, 2026|Monday, Dec 14 at 5:10 AM"
    return f"notice_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def test_upgrade_from_per_school_notice_ids_does_not_refire_existing_alerts() -> None:
    # What 0.5.0 stored: per-school IDs and a completed baseline.
    stored = {
        "post_ids": ["101"],
        "baseline_complete": True,
        "notice_ids": [_legacy_notice_id(111), _legacy_notice_id(222)],
        "notice_baseline_complete": True,
    }
    tracker = NoticeTracker.from_store(stored)
    assert tracker.baseline_complete is False

    _, first = _poll(tracker, (_SNOW_DAY, _SCHOOL_A), (_SNOW_DAY, _SCHOOL_B))
    assert _fired_alerts(first) == []
    assert tracker.store_data() == {
        "notice_keys": tracker.keys,
        "notice_key_baseline_complete": True,
    }
    assert len(tracker.keys) == 1

    # After a restart the new keys are loaded and only genuinely new alerts fire.
    reloaded = NoticeTracker.from_store({**stored, **tracker.store_data()})
    assert reloaded.baseline_complete is True
    _, second = _poll(reloaded, (_SNOW_DAY, _SCHOOL_A), (_SNOW_DAY, _SCHOOL_B))
    assert _fired_alerts(second) == []

    closing = _alert_box("Early Dismissal", "Monday, Dec 14 at 11:00 AM")
    _, third = _poll(reloaded, (_page(_SNOW_DAY, closing), _SCHOOL_A), (_SNOW_DAY, _SCHOOL_B))
    fired = _fired_alerts(third)
    assert [payload["title"] for payload in fired] == ["Early Dismissal"]
    assert fired[0]["school_ids"] == [111]


def test_tracker_ignores_malformed_stored_keys() -> None:
    assert NoticeTracker.from_store({"notice_keys": "oops"}).baseline_complete is False
    tracker = NoticeTracker.from_store(
        {"notice_keys": ["alert_x", 3, None], "notice_key_baseline_complete": True}
    )
    assert tracker.keys == ["alert_x"]
    assert tracker.baseline_complete is True


def test_baseline_waits_for_a_poll_that_reads_every_school() -> None:
    tracker = NoticeTracker()
    old_b_only = _alert_box("Book Fair Moved", "Friday, Dec 11 at 3:00 PM")

    # First poll: school B's notices page failed, so only school A was read.
    _, first = _poll(tracker, (_SNOW_DAY, _SCHOOL_A), complete=False)
    assert _fired_alerts(first) == []
    assert tracker.baseline_complete is False

    # Second poll reads both schools: B's older alert is not news.
    _, second = _poll(tracker, (_SNOW_DAY, _SCHOOL_A), (_page(_SNOW_DAY, old_b_only), _SCHOOL_B))
    assert _fired_alerts(second) == []
    assert tracker.baseline_complete is True

    closing = _alert_box("Early Dismissal", "Monday, Dec 14 at 11:00 AM")
    _, third = _poll(
        tracker,
        (_page(_SNOW_DAY, closing), _SCHOOL_A),
        (_page(_SNOW_DAY, old_b_only, closing), _SCHOOL_B),
    )
    fired = _fired_alerts(third)
    assert [payload["title"] for payload in fired] == ["Early Dismissal"]
    assert fired[0]["school_ids"] == [111, 222]


def test_baseline_waits_when_every_school_failed() -> None:
    tracker = NoticeTracker.from_store({"notice_ids": ["old"], "notice_baseline_complete": True})

    _, first = _poll(tracker, complete=False)
    assert first == []
    assert tracker.baseline_complete is False

    _, second = _poll(tracker, (_SNOW_DAY, _SCHOOL_A), (_SNOW_DAY, _SCHOOL_B))
    assert _fired_alerts(second) == []
    assert tracker.baseline_complete is True


def test_partial_poll_after_baseline_still_reports_new_alerts() -> None:
    tracker = NoticeTracker()
    _poll(tracker, (_SNOW_DAY, _SCHOOL_A), (_SNOW_DAY, _SCHOOL_B))

    closing = _alert_box("Early Dismissal", "Monday, Dec 14 at 11:00 AM")
    _, new = _poll(tracker, (_page(_SNOW_DAY, closing), _SCHOOL_A), complete=False)
    assert [payload["title"] for payload in _fired_alerts(new)] == ["Early Dismissal"]


def test_fetch_notices_reports_whether_every_school_was_read() -> None:
    async def fetch(school: School, **kwargs: Any) -> list[Notice]:
        if school.id == 222:
            raise RuntimeError("synthetic failure")
        if school.id == 333:
            return []
        return _parse(_SNOW_DAY, school)

    fake = SimpleNamespace(client=SimpleNamespace(fetch_notices=fetch))

    def run(schools: list[School]) -> tuple[list[Notice], bool]:
        return asyncio.run(ParentSquareCoordinator._async_fetch_notices(fake, schools))  # type: ignore[arg-type]

    empty_school = School(333, "Example High")
    notices, complete = run([_SCHOOL_A, empty_school])
    assert complete is True
    assert [notice.school_ids for notice in notices] == [(111,)]

    notices, complete = run([_SCHOOL_A, _SCHOOL_B])
    assert complete is False
    assert len(notices) == 1

    assert run([]) == ([], True)
