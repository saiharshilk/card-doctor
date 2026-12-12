"""Work out what a card asks and what it expects, from its note type's templates.

A card's front template ({{Front}}, {{Word}} {{Reading}}, ...) says which
fields you see before answering. Its back template says which fields are
revealed. Reading the templates instead of assuming "field 1 is the
question, field 2 is the answer" makes vocab note types, type-in-the-answer
cards, reversed cards and custom layouts come out right.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_TAG = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)

# Names Anki fills in itself; they aren't note fields.
SPECIAL = {"frontside", "tags", "type", "deck", "subdeck", "card", "cardflag"}

# Fields with these names are background shown on the back, not the answer
# being tested. Compared case-insensitively. Extendable in settings.
DEFAULT_EXTRA_NAMES = (
    "extra", "back extra", "notes", "note", "personal notes", "lecture notes",
    "source", "sources", "reference", "references", "hint", "hints",
    "mnemonic", "mnemonics", "explanation", "explanations", "comment",
    "comments", "example", "examples", "example sentence", "sentence",
    "context", "additional resources", "more info", "info", "remarks",
    "missed questions", "pathoma", "boards and beyond", "first aid",
    "sketchy", "sketchy 2", "pixorize", "physeo", "bootcamp", "ome",
)


@dataclass
class CardLayout:
    """Which fields one card template shows, and in what role."""

    question_fields: list[str] = field(default_factory=list)
    answer_fields: list[str] = field(default_factory=list)  # what you must recall
    extra_fields: list[str] = field(default_factory=list)  # background on the back
    cloze_field: str | None = None
    typed_answer: bool = False  # the card asks you to type the answer


def _references(template: str) -> list[tuple[str, list[str]]]:
    """(field name, filters) for every field the template displays, in order.

    Skips section tags ({{#Field}}, {{^Field}}, {{/Field}}): they only decide
    whether something shows. Their content is still scanned.
    """
    out = []
    for raw in _TAG.findall(template):
        tag = raw.strip()
        if not tag or tag[0] in "#^/!":
            continue
        parts = tag.split(":")
        name = parts[-1].strip()
        filters = [p.strip().split(" ")[0].lower() for p in parts[:-1]]
        out.append((name, filters))
    return out


def card_layout(
    qfmt: str,
    afmt: str,
    field_names: list[str],
    extra_names: tuple[str, ...] | list[str] = DEFAULT_EXTRA_NAMES,
) -> CardLayout:
    known = {n.lower(): n for n in field_names}
    extras_lower = {e.lower() for e in extra_names}
    layout = CardLayout()

    def add(target: list[str], name: str) -> None:
        if name not in target:
            target.append(name)

    for name, filters in _references(qfmt):
        real = known.get(name.lower())
        if real is None or name.lower() in SPECIAL:
            continue
        if "cloze" in filters:
            layout.cloze_field = real
            add(layout.question_fields, real)
        elif "type" in filters:
            layout.typed_answer = True
            add(layout.answer_fields, real)
        elif "hint" in filters:
            add(layout.extra_fields, real)  # hidden behind a click
        else:
            add(layout.question_fields, real)

    for name, filters in _references(afmt):
        real = known.get(name.lower())
        if real is None or name.lower() in SPECIAL:
            continue
        if real in layout.question_fields or real in layout.answer_fields:
            continue
        if real in layout.extra_fields:
            continue
        if "cloze" in filters:
            layout.cloze_field = layout.cloze_field or real
            continue
        if real.lower() in extras_lower or "hint" in filters:
            add(layout.extra_fields, real)
        else:
            add(layout.answer_fields, real)

    # If the back only shows "extra"-named fields, the first one is the answer.
    if not layout.answer_fields and not layout.cloze_field and layout.extra_fields:
        layout.answer_fields.append(layout.extra_fields.pop(0))
    return layout


def fallback_layout(field_names: list[str], ord_: int) -> CardLayout:
    """The old guess, for note types whose templates can't be read."""
    front = field_names[0] if field_names else ""
    back = field_names[1] if len(field_names) > 1 else ""
    if ord_ == 1:
        front, back = back, front
    return CardLayout(
        question_fields=[front] if front else [],
        answer_fields=[back] if back else [],
    )


def layouts_for_notetype(notetype: dict, extra_names=DEFAULT_EXTRA_NAMES) -> dict[int, CardLayout]:
    """Card number -> layout, for every template of a note type."""
    names = [f["name"] for f in notetype.get("flds", [])]
    templates = notetype.get("tmpls") or []
    if not templates:
        return {}
    if notetype.get("type") == 1:  # cloze: one template serves every card
        t = templates[0]
        return {0: card_layout(t.get("qfmt", ""), t.get("afmt", ""), names, extra_names)}
    return {
        t.get("ord", i): card_layout(t.get("qfmt", ""), t.get("afmt", ""), names, extra_names)
        for i, t in enumerate(templates)
    }
