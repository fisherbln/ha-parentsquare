from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace

from parentsquare import Group, Post, School

from .const import CONF_GROUP_KEYS, CONF_INCLUDE_UNASSIGNED_GROUPS, CONF_SCHOOL_IDS
from .parsers import Notice, notice_key


def selected_schools(schools: Iterable[School], options: Mapping[str, object]) -> list[School]:
    """Return configured schools, preserving discovery order.

    Missing options means an entry created before the options flow existed and
    therefore keeps the original all-schools behavior. An empty configured
    selection also falls back to all schools so a stale or hand-edited entry
    cannot silently stop polling.
    """
    discovered = list(schools)
    configured = options.get(CONF_SCHOOL_IDS)
    if not isinstance(configured, (list, tuple, set)) or not configured:
        return discovered
    allowed = {str(value) for value in configured}
    return [school for school in discovered if str(school.id) in allowed]


def group_key(group: Group) -> str:
    """Return a stable option value for a group within its school."""
    return f"{group.school_id}:{group.id}"


def selected_groups(groups: Iterable[Group], options: Mapping[str, object]) -> list[Group]:
    discovered = list(groups)
    include_unassigned = options.get(CONF_INCLUDE_UNASSIGNED_GROUPS, False) is True
    if not include_unassigned:
        discovered = [group for group in discovered if group.student_ids]
    if CONF_GROUP_KEYS not in options:
        # Entries created before group selection existed default to linked
        # student groups. The explicit toggle keeps an all-groups escape hatch.
        return discovered
    configured = options.get(CONF_GROUP_KEYS)
    if not isinstance(configured, (list, tuple, set)):
        return []
    allowed = {str(value) for value in configured}
    return [group for group in discovered if group_key(group) in allowed]


def merge_posts(*post_lists: Iterable[Post]) -> list[Post]:
    """Merge school and selected-group feeds without duplicate post IDs."""
    merged: list[Post] = []
    indexes: dict[str, int] = {}
    for posts in post_lists:
        for post in posts:
            index = indexes.get(post.id)
            if index is None:
                indexes[post.id] = len(merged)
                merged.append(post)
            elif merged[index].group_id is None and post.group_id is not None:
                # A school feed and a group feed can contain the same post.
                # Keep the richer group source metadata when it is available.
                merged[index] = post
    return merged


def merge_notices(notices: Iterable[Notice]) -> list[Notice]:
    """Merge copies of one notice posted to several schools into one record.

    Copies are matched by ``notice_key`` (type, title and date), whatever their
    page IDs. The first copy is kept, so ``school_id``/``school_name`` name the
    first school; ``school_ids``/``school_names`` list every school.
    """
    merged: dict[str, Notice] = {}
    for notice in notices:
        key = notice_key(notice)
        existing = merged.get(key)
        ids = notice.school_ids or (notice.school_id,)
        names = notice.school_names or (notice.school_name,)
        if existing is None:
            merged[key] = replace(notice, school_ids=ids, school_names=names)
            continue
        school_ids = list(existing.school_ids)
        school_names = list(existing.school_names)
        for school_id, school_name in zip(ids, names, strict=False):
            if school_id not in school_ids:
                school_ids.append(school_id)
                school_names.append(school_name)
        merged[key] = replace(
            existing, school_ids=tuple(school_ids), school_names=tuple(school_names)
        )
    return list(merged.values())
