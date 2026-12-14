from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .parsers import Notice, notice_key


class PostHistory:
    """Bounded post-ID history used to make polling idempotent."""

    def __init__(self, post_ids: Iterable[str] = (), *, limit: int = 500) -> None:
        self.limit = limit
        self._post_ids = list(dict.fromkeys(post_ids))[-limit:]

    @property
    def post_ids(self) -> list[str]:
        return list(self._post_ids)

    def add(self, post_ids: Iterable[str]) -> list[str]:
        new_ids: list[str] = []
        known = set(self._post_ids)
        for post_id in post_ids:
            value = post_id
            if value not in known:
                new_ids.append(value)
                known.add(value)
                self._post_ids.append(value)
        if len(self._post_ids) > self.limit:
            self._post_ids = self._post_ids[-self.limit :]
        return new_ids


class NoticeTracker:
    """Remember seen notices by content key so each alert is reported once.

    Keys come from ``notice_key`` and are stored as ``notice_keys``. Versions
    up to 0.5.0 stored per-school IDs as ``notice_ids``; those are ignored, and
    the first update without ``notice_keys`` is a silent baseline, so notices
    that already existed before an upgrade are not reported again. The baseline
    stays open until a poll reads every school, so a school that failed to load
    cannot make its existing notices look new later.
    """

    def __init__(self, keys: Iterable[str] = (), *, baseline_complete: bool = False) -> None:
        self._history = PostHistory(keys)
        self.baseline_complete = baseline_complete

    @classmethod
    def from_store(cls, stored: Mapping[str, Any]) -> NoticeTracker:
        keys = stored.get("notice_keys")
        if not isinstance(keys, list):
            return cls()
        return cls(
            (key for key in keys if isinstance(key, str)),
            baseline_complete=bool(stored.get("notice_key_baseline_complete", False)),
        )

    @property
    def keys(self) -> list[str]:
        return self._history.post_ids

    def store_data(self) -> dict[str, Any]:
        return {
            "notice_keys": self._history.post_ids,
            "notice_key_baseline_complete": self.baseline_complete,
        }

    def update(self, notices: Sequence[Notice], *, complete: bool = True) -> list[Notice]:
        """Record ``notices`` (already merged) and return those not seen before.

        ``complete`` says whether every school's notices were read in this poll.
        Until the baseline is complete nothing is reported, and it completes only
        after a complete poll.
        """
        keys = [notice_key(notice) for notice in notices]
        if not self.baseline_complete:
            self._history.add(keys)
            self.baseline_complete = complete
            return []
        new_keys = set(self._history.add(keys))
        return [notice for notice, key in zip(notices, keys, strict=True) if key in new_keys]
