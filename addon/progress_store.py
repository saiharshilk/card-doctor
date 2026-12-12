"""Read fix history and reviews from the collection; keep the scan history.

Uses Anki's collection API only, so it can be tested with the `anki` package.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from .engine.progress import (
    FROM_SPLIT_PREFIX,
    FIXED_PREFIX,
    FixResult,
    add_scan,
    events_from_tags,
    fix_tag,
    measure,
)

SCANS_KEY = "cardDoctorScans"
FIX_TAG = "CardDoctor::fix"


def _ids(ids) -> str:
    return "(" + ",".join(str(int(i)) for i in ids) + ")"


def fixed_note_tags(col) -> dict[int, list[str]]:
    search = f'"tag:{FIXED_PREFIX}*" OR "tag:{FROM_SPLIT_PREFIX}*"'
    nids = col.find_notes(search)
    if not nids:
        return {}
    return {nid: tags.split() for nid, tags in col.db.all(f"select id, tags from notes where id in {_ids(nids)}")}


def measure_fixes(col) -> list[FixResult]:
    """Before/after results for every recorded fix, newest first."""
    events = events_from_tags(fixed_note_tags(col))
    if not events:
        return []
    all_notes = {n for e in events for n in e.note_ids + e.new_note_ids}
    cards_by_note: dict[int, list[int]] = {}
    for cid, nid in col.db.all(f"select id, nid from cards where nid in {_ids(all_notes)}"):
        cards_by_note.setdefault(nid, []).append(cid)
    all_cards = [c for cs in cards_by_note.values() for c in cs]
    reviews = col.db.all(
        "select cid, id, ease, time from revlog "
        f"where ease > 0 and type in (0, 1, 2, 3) and cid in {_ids(all_cards)}"
    ) if all_cards else []

    results = []
    for ev in events:
        before = [c for n in ev.note_ids for c in cards_by_note.get(n, [])]
        after = (
            [c for n in ev.new_note_ids for c in cards_by_note.get(n, [])]
            if ev.action == "split"
            else before
        )
        results.append(measure(ev, before, after, reviews))
    return results


def mark_fixed_op(col, note_ids: Sequence[int]):
    """Record that these notes were fixed by hand just now. Undoable."""
    note_ids = sorted(set(note_ids))
    point = col.add_custom_undo_entry("Card Doctor: Mark as fixed")
    col.tags.bulk_add(note_ids, fix_tag("manual", datetime.now()))
    col.tags.bulk_remove(note_ids, FIX_TAG)
    return col.merge_undo_entries(point)


def load_scans(col) -> list[dict]:
    return list(col.get_config(SCANS_KEY, []) or [])


def save_scan(col, entry: dict) -> list[dict]:
    history = add_scan(load_scans(col), entry)
    col.set_config(SCANS_KEY, history)
    return history
