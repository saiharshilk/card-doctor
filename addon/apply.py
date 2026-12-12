"""Write an accepted suggestion into the collection, as one undoable step.

Uses Anki's collection API but not its GUI, so it can be tested with the
`anki` package alone.
"""

from __future__ import annotations

from .engine.rewrite import NoteSnapshot, Suggestion

REWRITTEN_TAG = "CardDoctor::rewritten"
SPLIT_ORIGINAL_TAG = "CardDoctor::split-original"
FROM_SPLIT_TAG = "CardDoctor::from-split"
FIX_TAG = "CardDoctor::fix"
CLOZE_TYPE = 1


class NoteChangedError(Exception):
    """The note was edited after the suggestion was made."""


def snapshot_note(col, card_id: int) -> NoteSnapshot:
    card = col.get_card(card_id)
    note = card.note()
    notetype = note.note_type()
    return NoteSnapshot(
        note_id=note.id,
        notetype=notetype["name"],
        is_cloze=notetype.get("type") == CLOZE_TYPE,
        field_names=[f["name"] for f in notetype["flds"]],
        fields=list(note.fields),
        deck_id=card.odid or card.did,  # the home deck, even inside a filtered deck
        deck=col.decks.name(card.odid or card.did),
        card_ord=card.ord,
        tags=list(note.tags),
    )


def apply_suggestion(
    col,
    snapshot: NoteSnapshot,
    suggestion: Suggestion,
    *,
    fresh_start: bool = False,
):
    """Apply a rewrite or split. Returns OpChanges for Anki to refresh with.

    rewrite: edits the note in place, so its cards keep their review history.
    split: adds the new notes to the same deck, then suspends the original and
           tags it, rather than deleting it, so nothing is lost.
    fresh_start: also remove the leech tag and unsuspend the note's cards.
    """
    if suggestion.action not in ("rewrite", "split") or not suggestion.notes:
        raise ValueError("Nothing to apply.")
    note = col.get_note(snapshot.note_id)
    if list(note.fields) != snapshot.fields:
        raise NoteChangedError(
            "This note was edited after the suggestion was made. Ask again to get a fresh one."
        )

    label = "Rewrite card" if suggestion.action == "rewrite" else "Split card"
    undo_point = col.add_custom_undo_entry(f"Card Doctor: {label}")

    if suggestion.action == "rewrite":
        for name, value in suggestion.notes[0].items():
            note[name] = value
        note.remove_tag(FIX_TAG)
        note.add_tag(REWRITTEN_TAG)
        if fresh_start:
            note.remove_tag("leech")
            col.sched.unsuspend_cards(note.card_ids())
        col.update_note(note)
    else:
        keep_tags = [t for t in note.tags if t.lower() not in ("leech", FIX_TAG.lower())]
        for values in suggestion.notes:
            new = col.new_note(note.note_type())
            for name, value in values.items():
                new[name] = value
            new.tags = keep_tags + [FROM_SPLIT_TAG]
            col.add_note(new, snapshot.deck_id)
        note.remove_tag(FIX_TAG)
        note.add_tag(SPLIT_ORIGINAL_TAG)
        col.update_note(note)
        col.sched.suspend_cards(note.card_ids())

    return col.merge_undo_entries(undo_point)
