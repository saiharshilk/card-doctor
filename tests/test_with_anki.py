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
    NoteChangedError,
    apply_suggestion,
    snapshot_note,
)
from addon.engine.rewrite import Suggestion  # noqa: E402

REWRITTEN_TAG = "CardDoctor::fixed::rewrite::*"
SPLIT_ORIGINAL_TAG = "CardDoctor::fixed::split::*"
FROM_SPLIT_TAG = "CardDoctor::from-split::*"


def has_tag(col, nid, pattern):
    return nid in col.find_notes(f'"tag:{pattern}"')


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
    assert note["Front"] == "Cranial nerve I?" and has_tag(col, note.id, REWRITTEN_TAG)
    assert col.find_cards("deck:Anatomy") == [cid]  # same card, history kept
    assert col.db.scalar("select count() from revlog where cid = ?", cid) == reviews_before

    col.undo()
    assert col.get_note(snap.note_id)["Front"] == "List the cranial nerves"
    assert not has_tag(col, snap.note_id, REWRITTEN_TAG)


def test_split_adds_notes_and_suspends_original_in_one_undo(col):
    add(col, "Basic", "Anatomy", "List the cranial nerves", "olfactory, optic")
    cid = first_card(col, "deck:Anatomy")
    snap = snapshot_note(col, cid)
    fix = Suggestion("split", "", "", [
        {"Front": "Cranial nerve I?", "Back": "Olfactory"},
        {"Front": "Cranial nerve II?", "Back": "Optic"},
    ])
    apply_suggestion(col, snap, fix)

    assert len(col.find_notes(f'"tag:{FROM_SPLIT_TAG}" deck:Anatomy')) == 2
    assert has_tag(col, snap.note_id, SPLIT_ORIGINAL_TAG)
    assert col.get_card(cid).queue == -1  # suspended

    col.undo()
    assert col.find_notes(f'"tag:{FROM_SPLIT_TAG}"') == []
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

from addon.engine.apart import kept_apart  # noqa: E402
from addon.keep_apart import bury_partners, link_notes, unlink_notes  # noqa: E402
from addon.progress_store import measure_fixes  # noqa: E402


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
    # Both the group tag and the keep-apart fix tag are gone, so the
    # Progress tab no longer lists the link.
    assert not any("apart::" in t for t in col.get_note(a).tags + col.get_note(b).tags)
    assert measure_fixes(col) == []
    assert bury_partners(col, answer_next(col)) == []


def test_stop_keeping_apart_is_one_undo_step(col):
    add(col, "Basic", "Neuro", "A", "1")
    add(col, "Basic", "Neuro", "B", "2")
    a, b = sorted(col.find_notes("deck:Neuro"))
    link_notes(col, [a, b])
    before = {n: sorted(col.get_note(n).tags) for n in (a, b)}
    unlink_notes(col, [a, b])
    col.undo()
    assert {n: sorted(col.get_note(n).tags) for n in (a, b)} == before


def test_unlinking_keeps_other_links_and_frees_a_lone_note(col):
    for q in ("A", "B", "C", "D"):
        add(col, "Basic", "Neuro", q, q)
    a, b, c, d = sorted(col.find_notes("deck:Neuro"))
    link_notes(col, [a, b, c])
    link_notes(col, [c, d])  # joins the same group
    unlink_notes(col, [a, b])
    # C and D are still kept apart, and keep their fix tags.
    assert kept_apart(col.get_note(c).tags, col.get_note(d).tags)
    assert any(t.startswith("CardDoctor::fixed::apart") for t in col.get_note(d).tags)
    unlink_notes(col, [c])
    # D is now alone in its group, so it is taken out too.
    assert not any("apart::" in t for t in col.get_note(d).tags)
    assert measure_fixes(col) == []


def test_picking_overlapping_pairs_makes_one_group(col):
    for q in ("A", "B", "C"):
        add(col, "Basic", "Neuro", q, q)
    a, b, c = sorted(col.find_notes("deck:Neuro"))
    first = link_notes(col, [a, b])
    second = link_notes(col, [c, b])
    assert first == second
    assert len(col.find_notes(f'"tag:CardDoctor::apart::{first}"')) == 3


# Progress tracking ----------------------------------------------------------


from addon.progress_store import load_scans, mark_fixed_op, measure_fixes, save_scan  # noqa: E402


def add_review(col, cid, at_ms, ease, seconds):
    col.db.execute(
        "insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) "
        "values (?, ?, -1, ?, 1, 1, 2500, ?, 1)",
        int(at_ms), cid, ease, int(seconds * 1000),
    )


def test_rewrite_progress_before_and_after(col):
    add(col, "Basic", "Anatomy", "List the cranial nerves", "olfactory, optic, oculomotor")
    cid = first_card(col, "deck:Anatomy")
    snap = snapshot_note(col, cid)
    apply_suggestion(col, snap, Suggestion("rewrite", "", "", [{"Front": "CN I?", "Back": "Olfactory"}]))
    tag = next(t for t in col.get_note(snap.note_id).tags if t.startswith("CardDoctor::fixed::"))
    from addon.engine.progress import parse_fix_tag
    fixed_ms = parse_fix_tag(tag)[2] * 1000
    day = 86_400_000
    for i, ease in enumerate([1, 1, 1, 3]):
        add_review(col, cid, fixed_ms - (10 - i) * day, ease, 40)
    for i in range(4):
        add_review(col, cid, fixed_ms + (i + 1) * day, 3, 7)

    [result] = measure_fixes(col)
    assert result.event.action == "rewrite"
    assert (result.before.reviews, result.before.again) == (4, 3)
    assert (result.after.reviews, result.after.again) == (4, 0)
    assert result.verdict == "easier"


def test_split_progress_compares_original_with_new_notes(col):
    add(col, "Basic", "Anatomy", "List the cranial nerves", "olfactory, optic")
    cid = first_card(col, "deck:Anatomy")
    snap = snapshot_note(col, cid)
    apply_suggestion(col, snap, Suggestion("split", "", "", [
        {"Front": "CN I?", "Back": "Olfactory"}, {"Front": "CN II?", "Back": "Optic"}]))
    [result] = measure_fixes(col)
    assert result.event.action == "split"
    assert result.event.note_ids == [snap.note_id]
    assert len(result.event.new_note_ids) == 2
    assert result.verdict == "no history"
    new_tags = col.get_note(result.event.new_note_ids[0]).tags
    assert not any(t.startswith("CardDoctor::fixed::") for t in new_tags)


def test_mark_fixed_and_keep_apart_are_recorded_and_undoable(col):
    add(col, "Basic", "Neuro", "A", "1")
    add(col, "Basic", "Neuro", "B", "2")
    a, b = sorted(col.find_notes("deck:Neuro"))
    col.tags.bulk_add([a], "CardDoctor::fix")
    mark_fixed_op(col, [a])
    assert not col.get_note(a).has_tag("CardDoctor::fix")
    link_notes(col, [a, b])
    actions = sorted(r.event.action for r in measure_fixes(col))
    assert actions == ["apart", "manual"]
    col.undo()  # undo the link
    col.undo()  # undo mark as fixed
    assert measure_fixes(col) == []
    assert col.get_note(a).has_tag("CardDoctor::fix")


def test_scan_history_is_stored_in_the_collection(col):
    save_scan(col, {"t": "20261201-093000", "q": "deck:A", "n": 3, "p": 1, "s": 0})
    assert load_scans(col)[-1]["q"] == "deck:A"


# Reading card templates -----------------------------------------------------

from addon.engine.text import strip_html, words  # noqa: E402


def make_vocab_notetype(col):
    mm = col.models
    nt = mm.new("Japanese vocab")
    for name in ("Word", "Reading", "Meaning", "Example Sentence", "Notes"):
        mm.add_field(nt, mm.new_field(name))
    t = mm.new_template("Recognition")
    t["qfmt"] = "<div class=jp>{{Word}}</div>"
    t["afmt"] = "{{FrontSide}}<hr id=answer>{{Reading}}<br>{{Meaning}}<br><i>{{Example Sentence}}</i>{{#Notes}}<br>{{Notes}}{{/Notes}}"
    mm.add_template(nt, t)
    t2 = mm.new_template("Production")
    t2["qfmt"] = "{{Meaning}}"
    t2["afmt"] = "{{FrontSide}}<hr id=answer>{{Word}}<br>{{Reading}}"
    mm.add_template(nt, t2)
    mm.add(nt)
    return nt


def test_question_and_answer_follow_the_templates(col):
    make_vocab_notetype(col)
    add(col, "Japanese vocab", "JP", "食べる", "たべる", "to eat",
        "毎日りんごを食べる。 I eat an apple every day, usually in the morning before work.", "Ichidan verb")
    add(col, "Basic (type in the answer)", "Misc", "Capital of France?", "Paris")
    add(col, "Basic (and reversed card)", "Misc", "Capital of Peru?", "Lima")
    add(col, "Cloze", "Misc", "{{c1::Lima}} is the capital of {{c2::Peru}}", "Spanish: Ciudad de los Reyes")

    records = {(r.notetype, r.ord): r for r in collect_cards(col, "")}
    vocab, production = records[("Japanese vocab", 0)], records[("Japanese vocab", 1)]
    assert (vocab.question, vocab.answer) == ("食べる", "たべる\nto eat")
    assert (production.question, production.answer) == ("to eat", "食べる\nたべる")
    typed = records[("Basic (type in the answer)", 0)]
    assert (typed.question, typed.answer, typed.typed_answer) == ("Capital of France?", "Paris", True)
    assert records[("Basic (and reversed card)", 1)].question == "Lima"
    cloze = records[("Cloze", 1)]
    assert (cloze.question, cloze.answer) == ("Lima is the capital of [...]", "Peru")

    # Cross-check with Anki's own rendering: everything we call the question is
    # on the front, and every answer word appears only once the card is flipped.
    for (nt_name, ord_), r in records.items():
        card = col.get_card(r.card_id)
        front = strip_html(card.question())
        back = strip_html(card.answer())
        for w in words(r.question):
            assert w in front.lower(), (nt_name, ord_, w)
        if r.typed_answer:
            continue  # Anki leaves a [[type:...]] placeholder for the reviewer to fill
        for w in words(r.answer):
            assert w in back.lower(), (nt_name, ord_, w)
    # The long example sentence is background, so it doesn't make a long answer.
    from addon.engine import analyze
    report = analyze(list(records.values()))
    vocab_d = next(d for d in report.diagnoses if d.card.card_id == vocab.card_id)
    assert "long-answer" not in {f.code for f in vocab_d.findings}


def test_snapshot_knows_each_fields_role(col):
    make_vocab_notetype(col)
    add(col, "Japanese vocab", "JP", "食べる", "たべる", "to eat", "例文", "")
    production = col.find_cards('"note:Japanese vocab" card:2')[0]
    snap = snapshot_note(col, production)
    assert snap.question_fields == ["Meaning"]
    assert snap.answer_fields == ["Word", "Reading"]
    assert snap.main_field == "Meaning"


def test_fixed_cards_are_judged_on_reviews_since_the_fix(col):
    from addon.engine.progress import parse_fix_tag

    add(col, "Basic", "Anatomy", "List the cranial nerves", "olfactory, optic")
    cid = first_card(col, "deck:Anatomy")
    snap = snapshot_note(col, cid)
    apply_suggestion(col, snap, Suggestion("rewrite", "", "", [{"Front": "CN I?", "Back": "Olfactory"}]))
    tag = next(t for t in col.get_note(snap.note_id).tags if t.startswith("CardDoctor::fixed::"))
    fixed_ms = parse_fix_tag(tag)[2] * 1000
    for i in range(6):
        add_review(col, cid, fixed_ms - (20 - i) * 86_400_000, 1, 40)  # failed before the fix
    for i in range(4):
        add_review(col, cid, fixed_ms + (i + 1) * 86_400_000, 3, 6)  # fine since

    [record] = collect_cards(col, "deck:Anatomy")
    assert (record.review_count, record.again_count, record.lapses) == (4, 0, 0)
    assert record.fixed_on == parse_fix_tag(tag)[1]
    from addon.engine import analyze
    assert analyze([record]).diagnoses[0].findings == []
