"""Read cards out of an Anki collection into CardRecords.

Uses a few bulk SQL queries instead of loading card objects one at a time,
so a 50,000-card collection reads in seconds. It only needs these parts of
the collection object, which keeps it testable with a fake:

    col.find_cards(search) -> list of card ids
    col.db.all(sql) -> list of rows
    col.decks.name(deck_id) -> str
    col.models.get(notetype_id) -> dict with "name", "type", "flds"
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator

from .models import CardRecord
from .text import cloze_numbers, has_image, render_cloze, strip_html

CLOZE_TYPE = 1
FIELD_SEPARATOR = "\x1f"
CHUNK = 5000  # ids per SQL "in (...)" list

# Note types the text rules can't judge, such as image occlusion.
SKIPPED_NOTETYPE_WORDS = ("image occlusion",)


def _chunks(ids: list[int]) -> Iterator[list[int]]:
    for start in range(0, len(ids), CHUNK):
        yield ids[start : start + CHUNK]


def _id_list(ids: Iterable[int]) -> str:
    return "(" + ",".join(str(int(i)) for i in ids) + ")"


def _fsrs_state(data: str) -> tuple[float | None, float | None]:
    """FSRS keeps difficulty ("d") and stability ("s") in the card's data JSON."""
    if not data:
        return None, None
    try:
        parsed = json.loads(data)
    except ValueError:
        return None, None
    d, s = parsed.get("d"), parsed.get("s")
    return (float(d) if d is not None else None, float(s) if s is not None else None)


def collect_cards(col, search: str = "-is:suspended -is:new") -> list[CardRecord]:
    card_ids = list(col.find_cards(search))
    if not card_ids:
        return []

    cards: list[tuple] = []
    reviews: dict[int, tuple[int, int, int]] = {}
    for chunk in _chunks(card_ids):
        ids = _id_list(chunk)
        cards += col.db.all(f"select id, nid, did, ord, lapses, data from cards where id in {ids}")
        # Graded reviews only: ease 0 is a manual reschedule; types 0-3 are
        # learning, review, relearning and filtered-deck reviews.
        for cid, n, again, ms in col.db.all(
            "select cid, count(), sum(case when ease = 1 then 1 else 0 end), sum(time) "
            f"from revlog where ease > 0 and type in (0, 1, 2, 3) and cid in {ids} group by cid"
        ):
            reviews[cid] = (n, again or 0, ms or 0)

    note_ids = sorted({row[1] for row in cards})
    notes: dict[int, tuple[int, list[str], list[str]]] = {}
    for chunk in _chunks(note_ids):
        for nid, mid, flds, tags in col.db.all(
            f"select id, mid, flds, tags from notes where id in {_id_list(chunk)}"
        ):
            notes[nid] = (mid, flds.split(FIELD_SEPARATOR), tags.split())

    notetypes: dict[int, dict] = {}
    deck_names: dict[int, str] = {}
    records: list[CardRecord] = []
    for cid, nid, did, ord_, lapses, data in cards:
        if nid not in notes:
            continue
        mid, fields, tags = notes[nid]
        if mid not in notetypes:
            notetypes[mid] = col.models.get(mid) or {"name": "?", "type": 0}
        nt = notetypes[mid]
        name = nt.get("name", "?")
        if any(w in name.lower() for w in SKIPPED_NOTETYPE_WORDS):
            continue
        if did not in deck_names:
            deck_names[did] = col.decks.name(did)

        record = _build_record(cid, nid, deck_names[did], name, nt, ord_, fields, tags)
        record.lapses = lapses
        record.deck_id = did
        record.ord = ord_
        record.difficulty, record.stability = _fsrs_state(data)
        record.review_count, record.again_count, record.total_time_ms = reviews.get(cid, (0, 0, 0))
        records.append(record)
    return records


def _build_record(cid, nid, deck, name, nt, ord_, fields, tags) -> CardRecord:
    if nt.get("type") == CLOZE_TYPE:
        # The cloze text lives in the first field; later fields are extras.
        raw = fields[0] if fields else ""
        q_html, a_html, hidden = render_cloze(raw, ord_)
        return CardRecord(
            card_id=cid,
            note_id=nid,
            deck=deck,
            notetype=name,
            is_cloze=True,
            question=strip_html(q_html),
            answer=strip_html(a_html),
            tags=tags,
            cloze_count_in_card=len(hidden),
            cloze_numbers_in_note=len(cloze_numbers(raw)),
            cloze_texts=[strip_html(h) for h in hidden],
            has_image=has_image(raw),
        )

    # Standard note types: card 1 asks field 1 and answers with field 2; the
    # reverse card (ord 1) swaps them. Other layouts are a known limit (README).
    front = fields[0] if fields else ""
    back = fields[1] if len(fields) > 1 else ""
    if ord_ == 1:
        front, back = back, front
    return CardRecord(
        card_id=cid,
        note_id=nid,
        deck=deck,
        notetype=name,
        is_cloze=False,
        question=strip_html(front),
        answer=strip_html(back),
        tags=tags,
        has_image=has_image(front) or has_image(back),
    )
