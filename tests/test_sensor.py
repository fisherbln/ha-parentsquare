from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from parentsquare import Post

from custom_components.parentsquare.coordinator import ParentSquareData
from custom_components.parentsquare.parsers import Notice
from custom_components.parentsquare.sensor import (
    ParentSquareLatestAlertSensor,
    ParentSquareLatestPostSensor,
    ParentSquareSourceLatestSensor,
    _truncate_state,
)


def _fake_coordinator(data: ParentSquareData) -> SimpleNamespace:
    return SimpleNamespace(
        data=data,
        device_info={"identifiers": {("parentsquare", "entry-1")}},
        last_update_success=True,
    )


def _fake_entry() -> SimpleNamespace:
    return SimpleNamespace(entry_id="entry-1")


def test_truncate_state_collapses_whitespace_and_caps_at_255() -> None:
    assert _truncate_state(None) is None
    assert _truncate_state("   \n\t ") is None
    assert _truncate_state("  Hello   world  ") == "Hello world"

    long_text = "x" * 300
    truncated = _truncate_state(long_text)
    assert truncated is not None
    assert len(truncated) == 255
    assert truncated.endswith("…")


def test_latest_post_sensors_fall_back_to_summary_and_cap_length() -> None:
    untitled = Post(
        id="1",
        title="",
        author=None,
        published_at=datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc),
        source_url="https://example.test/feeds/1",
        school_id=10,
        school_name="School A",
        summary="A" * 280,
    )
    titled = Post(
        id="2",
        title="Short Title",
        author="Office",
        published_at=datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc),
        source_url="https://example.test/feeds/2",
        school_id=11,
        school_name="School B",
        summary="Body text",
    )

    data = ParentSquareData(posts=(untitled, titled), calendar_events=(), new_posts=())
    coordinator = _fake_coordinator(data)
    entry = _fake_entry()

    latest_sensor = ParentSquareLatestPostSensor(coordinator, entry)  # type: ignore[arg-type]
    assert latest_sensor.native_value == "Short Title"

    source_sensor = ParentSquareSourceLatestSensor(
        coordinator,  # type: ignore[arg-type]
        entry,  # type: ignore[arg-type]
        source_kind="school",
        source_id="10",
        source_name="School A",
        school_id=10,
    )
    assert source_sensor.native_value is not None
    assert len(source_sensor.native_value) == 255
    assert source_sensor.native_value.endswith("…")


def test_latest_alert_sensor_filters_alerts_and_bounds_attributes() -> None:
    alerts = tuple(
        Notice(
            id=f"alert-{idx}",
            title=f"Alert {idx}" if idx > 0 else "A" * 270,
            notice_type="alert",
            published_at=datetime(2026, 12, 14, idx, 0, tzinfo=timezone.utc),
            date_text=None,
            source_url=f"https://example.test/feeds/{idx}",
            school_id=10,
            school_name="School A",
            summary="S" * 260,
        )
        for idx in range(12)
    )
    doc = Notice(
        id="doc-1",
        title="Handbook",
        notice_type="document",
        published_at=datetime(2026, 12, 14, 23, 0, tzinfo=timezone.utc),
        date_text=None,
        source_url="https://example.test/notices/doc-1",
        school_id=10,
        school_name="School A",
    )

    data = ParentSquareData(
        posts=(),
        calendar_events=(),
        new_posts=(),
        notices=alerts + (doc,),
    )
    sensor = ParentSquareLatestAlertSensor(_fake_coordinator(data), _fake_entry())  # type: ignore[arg-type]

    assert sensor.native_value == "Alert 11"
    attrs = sensor.extra_state_attributes
    assert attrs["alert_count"] == 12
    assert attrs["notice_count"] == 13
    assert len(attrs["alerts"]) == 10
    assert attrs["alerts"][0]["id"] == "alert-11"
    assert len(attrs["alerts"][0]["excerpt"]) == 241
    assert attrs["alerts"][0]["excerpt"].endswith("…")

    # Verify the longest alert title is also capped at 255 chars when newest
    long_only_data = ParentSquareData(
        posts=(),
        calendar_events=(),
        new_posts=(),
        notices=(alerts[0],),
    )
    long_sensor = ParentSquareLatestAlertSensor(
        _fake_coordinator(long_only_data),  # type: ignore[arg-type]
        _fake_entry(),  # type: ignore[arg-type]
    )
    assert long_sensor.native_value is not None
    assert len(long_sensor.native_value) == 255
    assert long_sensor.native_value.endswith("…")
