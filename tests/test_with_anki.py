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
