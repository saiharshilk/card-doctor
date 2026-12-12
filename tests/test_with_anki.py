"""Run against a real Anki collection. Skipped if the anki package is missing.

Install it with: pip install anki
"""

import pytest

anki_collection = pytest.importorskip("anki.collection")
from anki.scheduler.v3 import CardAnswer  # noqa: E402

from addon.engine import analyze, collect_cards  # noqa: E402


@pytest.fixture
def col(tmp_path):
    col = anki_collection.Collection(str(tmp_path / "test.anki2"))
    col.set_config("fsrs", True)
    yield col
    col.close()


def add(col, notetype, deck, *fields):
    note = col.new_note(col.models.by_name(notetype))
    for i, value in enumerate(fields):
        note.fields[i] = value
    col.add_note(note, col.decks.id(deck))


def review_everything(col, fail_if):
    for _ in range(300):
        queued = col.sched.get_queued_cards()
        if not queued.cards:
            return
        q = queued.cards[0]
        card = col.get_card(q.card.id)
        card.start_timer()
        failing = fail_if in card.note().fields[0]
        card.timer_started -= 45 if failing else 10  # pretend time passed
        rating = CardAnswer.AGAIN if failing else CardAnswer.GOOD
        col.sched.answer_card(col.sched.build_answer(card=card, states=q.states, rating=rating))


def test_real_collection_end_to_end(col):
    add(col, "Basic", "Pharm", "Drug of choice for absence seizures in children", "Ethosuximide")
    add(col, "Basic", "Pharm", "Drug of choice for absence seizures in adults", "Valproate")
    add(col, "Cloze", "Pharm", "{{c1::Hypotension}}, {{c1::JVD}} and {{c1::muffled heart sounds}} form Beck's triad")
    col.decks.select(col.decks.id("Pharm"))
    review_everything(col, fail_if="triad")

    records = collect_cards(col, "deck:Pharm")
    assert len(records) == 3
    triad = next(r for r in records if r.is_cloze)
    assert triad.question == "[...], [...] and [...] form Beck's triad"
    assert triad.review_count > 10 and triad.again_count == triad.review_count
    assert triad.difficulty is not None and triad.difficulty > 9  # read from FSRS state

    report = analyze(records)
    worst = report.diagnoses[0]
    assert worst.card.card_id == triad.card_id
    assert {"many-blanks", "high-again-rate", "high-difficulty"} <= {f.code for f in worst.findings}
    assert [p.kind for p in report.pairs] == ["confusable"]


# Applying suggestions -------------------------------------------------------

from addon.apply import (  # noqa: E402
    FROM_SPLIT_TAG,
    REWRITTEN_TAG,
    SPLIT_ORIGINAL_TAG,
    NoteChangedError,
    apply_suggestion,
    snapshot_note,
)
from addon.engine.rewrite import Suggestion  # noqa: E402


def first_card(col, search):
    return col.find_cards(search)[0]


def test_rewrite_keeps_history_and_undoes(col):
    add(col, "Basic", "Anatomy", "List the cranial nerves", "olfactory, optic, oculomotor")
    col.decks.select(col.decks.id("Anatomy"))
    review_everything(col, fail_if="nothing")
    cid = first_card(col, "deck:Anatomy")
    reviews_before = col.db.scalar("select count() from revlog where cid = ?", cid)

    snap = snapshot_note(col, cid)
    assert snap.field_names == ["Front", "Back"] and snap.deck == "Anatomy"
    fix = Suggestion("rewrite", "", "", [{"Front": "Cranial nerve I?", "Back": "Olfactory"}])
    apply_suggestion(col, snap, fix)

    note = col.get_note(snap.note_id)
    assert note["Front"] == "Cranial nerve I?" and note.has_tag(REWRITTEN_TAG)
    assert col.find_cards("deck:Anatomy") == [cid]  # same card, history kept
    assert col.db.scalar("select count() from revlog where cid = ?", cid) == reviews_before

    col.undo()
    assert col.get_note(snap.note_id)["Front"] == "List the cranial nerves"
    assert not col.get_note(snap.note_id).has_tag(REWRITTEN_TAG)


def test_split_adds_notes_and_suspends_original_in_one_undo(col):
    add(col, "Basic", "Anatomy", "List the cranial nerves", "olfactory, optic")
    cid = first_card(col, "deck:Anatomy")
    snap = snapshot_note(col, cid)
    fix = Suggestion("split", "", "", [
        {"Front": "Cranial nerve I?", "Back": "Olfactory"},
        {"Front": "Cranial nerve II?", "Back": "Optic"},
    ])
    apply_suggestion(col, snap, fix)

    assert len(col.find_notes(f"tag:{FROM_SPLIT_TAG} deck:Anatomy")) == 2
    assert col.get_note(snap.note_id).has_tag(SPLIT_ORIGINAL_TAG)
    assert col.get_card(cid).queue == -1  # suspended

    col.undo()
    assert col.find_notes(f"tag:{FROM_SPLIT_TAG}") == []
    assert col.get_card(cid).queue != -1


def test_fresh_start_clears_leech(col):
    add(col, "Basic", "Anatomy", "Q", "A")
    cid = first_card(col, "deck:Anatomy")
    note = col.get_card(cid).note()
    note.add_tag("leech")
    col.update_note(note)
    col.sched.suspend_cards([cid])
    snap = snapshot_note(col, cid)
    apply_suggestion(col, snap, Suggestion("rewrite", "", "", [{"Front": "Q2", "Back": "A"}]),
                     fresh_start=True)
    assert not col.get_note(snap.note_id).has_tag("leech")
    assert col.get_card(cid).queue != -1


def test_refuses_to_overwrite_a_note_edited_meanwhile(col):
    add(col, "Basic", "Anatomy", "Q", "A")
    cid = first_card(col, "deck:Anatomy")
    snap = snapshot_note(col, cid)
    note = col.get_card(cid).note()
    note["Back"] = "edited by hand"
    col.update_note(note)
    with pytest.raises(NoteChangedError):
        apply_suggestion(col, snap, Suggestion("rewrite", "", "", [{"Front": "Q2", "Back": "A"}]))


# Keeping confusable notes apart ---------------------------------------------

from addon.keep_apart import bury_partners, link_notes, unlink_notes  # noqa: E402


def answer_next(col):
    queued = col.sched.get_queued_cards()
    q = queued.cards[0]
    card = col.get_card(q.card.id)
    card.start_timer()
    col.sched.answer_card(col.sched.build_answer(card=card, states=q.states, rating=CardAnswer.GOOD))
    return col.get_card(card.id)


def queued_note_ids(col):
    return {col.get_card(q.card.id).nid for q in col.sched.get_queued_cards(fetch_limit=50).cards}


def test_linked_notes_are_not_shown_the_same_day(col):
    add(col, "Basic", "Neuro", "Absence seizures in children: drug of choice?", "Ethosuximide")
    add(col, "Basic", "Neuro", "Absence seizures in adults: drug of choice?", "Valproate")
    add(col, "Basic", "Neuro", "Unrelated card", "x")
    col.decks.select(col.decks.id("Neuro"))
    kids, adults, other = sorted(col.find_notes("deck:Neuro"))
    group = link_notes(col, [kids, adults])
    assert group == str(kids)

    answered = answer_next(col)
    assert answered.nid == kids
    buried = bury_partners(col, answered)
    assert [col.get_card(c).nid for c in buried] == [adults]
    assert adults not in queued_note_ids(col)
    assert other in queued_note_ids(col)

    # One Undo reverts both the answer and the bury.
    col.undo()
    assert {kids, adults} <= queued_note_ids(col)
    assert col.get_card(answered.id).queue == 0  # new again


def test_unlinked_and_unrelated_cards_are_left_alone(col):
    add(col, "Basic", "Neuro", "A", "1")
    add(col, "Basic", "Neuro", "B", "2")
    col.decks.select(col.decks.id("Neuro"))
    a, b = sorted(col.find_notes("deck:Neuro"))
    link_notes(col, [a, b])
    unlink_notes(col, [a, b])
    assert col.get_note(a).tags == [] and col.get_note(b).tags == []
    assert bury_partners(col, answer_next(col)) == []


def test_picking_overlapping_pairs_makes_one_group(col):
    for q in ("A", "B", "C"):
        add(col, "Basic", "Neuro", q, q)
    a, b, c = sorted(col.find_notes("deck:Neuro"))
    first = link_notes(col, [a, b])
    second = link_notes(col, [c, b])
    assert first == second
    assert len(col.find_notes(f'"tag:CardDoctor::apart::{first}"')) == 3
