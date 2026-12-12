"""Groups of notes that should not be reviewed on the same day.

A group is stored as a tag on each of its notes, CardDoctor::apart::<id>,
so it syncs to every device and shows up in the browser. A note can belong
to several groups. This module only works out tag names; keep_apart.py
reads and writes the collection.
"""

from __future__ import annotations

from collections.abc import Iterable

PREFIX = "CardDoctor::apart::"


def group_tag(group_id: str) -> str:
    return f"{PREFIX}{group_id}"


def groups_of(tags: Iterable[str]) -> set[str]:
    """Group ids found in a note's tags (tags compare case-insensitively)."""
    p = PREFIX.lower()
    return {t[len(PREFIX):] for t in tags if t.lower().startswith(p) and len(t) > len(PREFIX)}


def choose_group(note_ids: Iterable[int], tags_by_note: dict[int, list[str]]) -> str:
    """The group to put these notes in.

    If any of them is already in a group, join it, so picking A+B and then
    B+C gives one group {A, B, C}. Otherwise start a new group named after
    the smallest note id, which is unique and stable.
    """
    existing: set[str] = set()
    for nid in note_ids:
        existing |= groups_of(tags_by_note.get(nid, []))
    if existing:
        return min(existing)
    return str(min(note_ids))


def kept_apart(tags_a: Iterable[str], tags_b: Iterable[str]) -> bool:
    return bool(groups_of(tags_a) & groups_of(tags_b))
