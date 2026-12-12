"""Keep confusable notes from being reviewed on the same day.

After you answer a card, any card from another note in the same group that
is still waiting for today is buried until tomorrow. Like Anki's sibling
burying, but for notes you choose. Uses Anki's collection API only (no
GUI), so it can be tested with the `anki` package.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from .engine.apart import PREFIX, choose_group, group_tag, groups_of
from .engine.progress import fix_tag


def group_for(col, note_ids: Sequence[int]) -> str:
    note_ids = sorted(set(note_ids))
    if len(note_ids) < 2:
        raise ValueError("Pick at least two notes to keep apart.")
    return choose_group(note_ids, {nid: col.get_note(nid).tags for nid in note_ids})


def link_op(col, note_ids: Sequence[int]):
    """Put these notes in one keep-apart group. Returns Anki's OpChanges.

    Also adds a dated fix tag, so the progress tab can tell whether the
    notes got easier once they stopped appearing together.
    """
    tags = f"{group_tag(group_for(col, note_ids))} {fix_tag('apart', datetime.now())}"
    return col.tags.bulk_add(sorted(set(note_ids)), tags)


def link_notes(col, note_ids: Sequence[int]) -> str:
    """Like link_op, but returns the group id."""
    group = group_for(col, note_ids)
    link_op(col, note_ids)
    return group


def unlink_notes(col, note_ids: Sequence[int]):
    """Take these notes out of every keep-apart group."""
    tags = set()
    for nid in note_ids:
        tags |= {group_tag(g) for g in groups_of(col.get_note(nid).tags)}
    if not tags:
        return None
    return col.tags.bulk_remove(list(note_ids), " ".join(sorted(tags)))


def partners_due_today(col, card) -> list[int]:
    """Cards from other notes in the same groups that are still due today."""
    groups = groups_of(card.note().tags)
    if not groups:
        return []
    in_group = " OR ".join(f'"tag:{group_tag(g)}"' for g in sorted(groups))
    # New cards and review cards due today; cards in the middle of learning
    # steps are left alone so short-term learning isn't interrupted.
    search = (
        f"({in_group}) -nid:{card.nid} (is:new OR (is:review is:due -is:learn)) "
        "-is:buried -is:suspended"
    )
    return list(col.find_cards(search))


def bury_partners(col, card) -> list[int]:
    """Bury today's partners of a card that was just answered.

    The bury is merged into the answer's undo step, so one Undo restores
    both the answer and the buried partners.
    """
    ids = partners_due_today(col, card)
    if not ids:
        return []
    answer_step = col.undo_status().last_step
    col.sched.bury_cards(ids, manual=False)
    if answer_step:
        col.merge_undo_entries(answer_step)
    return ids


def is_group_tag(tag: str) -> bool:
    return tag.lower().startswith(PREFIX.lower())
