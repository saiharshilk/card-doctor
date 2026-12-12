"""Read cards out of an Anki collection into CardRecords.

Uses a few bulk SQL queries instead of loading card objects one at a time,
so a 50,000-card collection reads in seconds. It only needs these parts of
the collection object, which keeps it testable with a fake:

    col.find_cards(search) -> list of card ids
    col.db.all(sql) -> list of rows
    col.decks.name(deck_id) -> str
    col.models.get(notetype_id) -> dict with "name", "type", "flds", "tmpls"

Which fields are the question and which the answer comes from each card's
templates (see templates.py), not from field order.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator

from .models import CardRecord
from .templates import DEFAULT_EXTRA_NAMES, CardLayout, fallback_layout, layouts_for_notetype
from .progress import parse_fix_tag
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


def collect_cards(
    col,
    search: str = "-is:suspended -is:new",
    extra_field_names: tuple[str, ...] | list[str] = DEFAULT_EXTRA_NAMES,
) -> list[CardRecord]:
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
    layouts: dict[int, dict[int, CardLayout]] = {}
    deck_names: dict[int, str] = {}
    records: list[CardRecord] = []
    for cid, nid, did, ord_, lapses, data in cards:
        if nid not in notes:
            continue
        mid, fields, tags = notes[nid]
        if mid not in notetypes:
            notetypes[mid] = col.models.get(mid) or {"name": "?", "type": 0}
            layouts[mid] = layouts_for_notetype(notetypes[mid], extra_field_names)
        nt = notetypes[mid]
        name = nt.get("name", "?")
        if any(w in name.lower() for w in SKIPPED_NOTETYPE_WORDS):
            continue
        if did not in deck_names:
            deck_names[did] = col.decks.name(did)

        names = [f["name"] for f in nt.get("flds", [])] or [f"Field {i + 1}" for i in range(len(fields))]
        is_cloze = nt.get("type") == CLOZE_TYPE
        layout = layouts[mid].get(0 if is_cloze else ord_)
        if layout is None:
            layout = fallback_layout(names, ord_)
            if is_cloze:
                layout.cloze_field = names[0] if names else None
                layout.question_fields = [layout.cloze_field] if layout.cloze_field else []
                layout.answer_fields = []
        values = dict(zip(names, fields))
        record = _build_record(cid, nid, deck_names[did], name, is_cloze, layout, ord_, values, tags)
        record.lapses = lapses
        fixed = _last_fix(tags)
        if fixed:
            # Judge a fixed card only on reviews since the fix, so old
            # failures from before it don't keep it on the list.
            record.fixed_on, since_ms = fixed
            n, again, ms = col.db.first(
                "select count(), sum(case when ease = 1 then 1 else 0 end), sum(time) "
                "from revlog where ease > 0 and type in (0, 1, 2, 3) and cid = ? and id >= ?",
                cid, since_ms,
            ) or (0, 0, 0)
            reviews[cid] = (n or 0, again or 0, ms or 0)
            record.lapses = again or 0
        record.deck_id = did
        record.ord = ord_
        record.difficulty, record.stability = _fsrs_state(data)
        record.review_count, record.again_count, record.total_time_ms = reviews.get(cid, (0, 0, 0))
        records.append(record)
    return records


def _last_fix(tags: list[str]) -> tuple[str, int] | None:
    """(stamp, epoch ms) of the most recent Card Doctor fix on a note."""
    fixes = [f for f in map(parse_fix_tag, tags) if f]
    if not fixes:
        return None
    _action, stamp, when = max(fixes, key=lambda f: f[2])
    return stamp, int(when * 1000)


def _build_record(cid, nid, deck, name, is_cloze, layout, ord_, values, tags) -> CardRecord:
    """Plain question and answer text for one card, following its template."""
    question_parts: list[str] = []
    answer_parts: list[str] = []
    hidden: list[str] = []
    cloze_raw = values.get(layout.cloze_field or "", "") if is_cloze else ""

    for fname in layout.question_fields:
        raw = values.get(fname, "")
        if is_cloze and fname == layout.cloze_field:
            raw, answer, hidden = render_cloze(raw, ord_)
            answer_parts.append(answer)
        question_parts.append(raw)
    if not is_cloze:
        # For cloze cards the hidden text is the answer; anything else on the
        # back is background, so it isn't judged as part of the answer.
        answer_parts += [values.get(f, "") for f in layout.answer_fields]

    shown = question_parts + answer_parts
    return CardRecord(
        card_id=cid,
        note_id=nid,
        deck=deck,
        notetype=name,
        is_cloze=is_cloze,
        question=strip_html("\n".join(p for p in question_parts if p.strip())),
        answer=strip_html("\n".join(p for p in answer_parts if p.strip())),
        tags=tags,
        cloze_count_in_card=len(hidden),
        cloze_numbers_in_note=len(cloze_numbers(cloze_raw)) if is_cloze else 0,
        cloze_texts=[strip_html(h) for h in hidden],
        has_image=any(has_image(v) for v in shown) or (is_cloze and has_image(cloze_raw)),
        question_fields=list(layout.question_fields),
        answer_fields=list(layout.answer_fields),
        typed_answer=layout.typed_answer,
    )
