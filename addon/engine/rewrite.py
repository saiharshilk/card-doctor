"""Ask an AI model how to fix one card, and check the answer before showing it.

This module builds the request and validates the reply. It does no network
I/O itself (see claude.py) and never touches the collection (see apply.py).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .models import Diagnosis
from .text import cloze_numbers

ACTIONS = ("keep", "rewrite", "split")

SYSTEM_PROMPT = """\
You help people improve their Anki flashcards. You get one note, the problems \
found with it, and the learner's review history. You suggest one fix.

Principles of a good card:
- Test one fact. The answer should be as short as possible.
- The question must point at exactly one answer, with just enough context.
- Lists and sets are hard to recall in one go. Split them, or turn them into \
separate cloze deletions (c1, c2, c3...) so each card hides one item.
- A cloze card should hide the key term, not a filler word, and should not \
hide several things under the same number unless they truly belong together.
- Look-alike prompts with different answers should make the difference \
obvious in the question itself.

Choose one action:
- "keep": the note is fine, or you can't improve it without knowing more. \
Return no notes.
- "rewrite": return exactly one note that replaces the original. Prefer this \
when the fact stays the same, because the card keeps its review history.
- "split": return two or more new notes that together cover what the original \
covered, each testing one thing. Use this only when one note truly holds \
several facts.

Hard rules:
- Use only facts that are in the original note. Never add facts, numbers, \
examples or explanations of your own. If something seems wrong, say so in \
"explanation" instead of changing it.
- Keep the note's language.
- Field values are HTML. Keep existing formatting where it still applies, and \
copy every <img ...> tag and [sound:...] reference exactly as written into \
the note where it belongs.
- Use only the field names you were given, and give every field. Leave a field \
empty only if it was empty before.
- For a cloze note type, the cloze field named in the message must contain \
cloze deletions written as {{c1::text}} or {{c1::text::hint}}.
- The message says which fields the card shows on the front, which it asks \
for, and which are background. Keep each field in its role.
- "diagnosis" is one or two sentences on what makes this card hard. \
"explanation" is one or two sentences on what your fix changes and why. Write \
both plainly for the learner.
"""

SCHEMA: dict = {
    "type": "object",
    "properties": {
        "diagnosis": {"type": "string"},
        "action": {"type": "string", "enum": list(ACTIONS)},
        "notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "fields": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "value": {"type": "string"},
                            },
                            "required": ["name", "value"],
                            "additionalProperties": False,
                        },
                    }
                },
                "required": ["fields"],
                "additionalProperties": False,
            },
        },
        "explanation": {"type": "string"},
    },
    "required": ["diagnosis", "action", "notes", "explanation"],
    "additionalProperties": False,
}

_MEDIA = re.compile(r"<img\b[^>]*?src=[\"']?([^\"'\s>]+)|\[sound:([^\]]+)\]", re.IGNORECASE)


@dataclass
class NoteSnapshot:
    """The note as it is now, captured before asking for a fix."""

    note_id: int
    notetype: str
    is_cloze: bool
    field_names: list[str]
    fields: list[str]  # raw HTML, same order as field_names
    deck_id: int
    deck: str
    card_ord: int = 0
    tags: list[str] = field(default_factory=list)
    # From the card's template (see templates.py).
    question_fields: list[str] = field(default_factory=list)
    answer_fields: list[str] = field(default_factory=list)
    extra_fields: list[str] = field(default_factory=list)
    cloze_field: str | None = None

    @property
    def main_field(self) -> str:
        """The field that must never be empty: the cloze text or the prompt."""
        if self.is_cloze and self.cloze_field:
            return self.cloze_field
        if self.question_fields:
            return self.question_fields[0]
        return self.field_names[0]

    def as_dict(self) -> dict[str, str]:
        return dict(zip(self.field_names, self.fields))


@dataclass
class Suggestion:
    action: str
    diagnosis: str
    explanation: str
    notes: list[dict[str, str]]  # each: field name -> new HTML value
    warnings: list[str] = field(default_factory=list)


class SuggestionError(ValueError):
    """The model's answer can't be used safely."""


def build_user_message(snapshot: NoteSnapshot, diagnosis: Diagnosis | None) -> str:
    lines = [
        f"Note type: {snapshot.notetype} ({'cloze' if snapshot.is_cloze else 'standard'})",
        f"Deck: {snapshot.deck}",
        f"Field names, in order: {', '.join(snapshot.field_names)}",
    ]
    if snapshot.is_cloze and snapshot.cloze_field:
        lines.append(f"Cloze field: {snapshot.cloze_field}")
    if snapshot.question_fields:
        lines.append(f"Shown on the front of the card: {', '.join(snapshot.question_fields)}")
    if snapshot.answer_fields:
        lines.append(f"What the card asks for: {', '.join(snapshot.answer_fields)}")
    if snapshot.extra_fields:
        lines.append(f"Background shown on the back: {', '.join(snapshot.extra_fields)}")
    lines += [
        "",
        "Fields:",
    ]
    for name, value in zip(snapshot.field_names, snapshot.fields):
        lines.append(f"<field name={name!r}>\n{value}\n</field>")

    if diagnosis is not None:
        c = diagnosis.card
        which = f"cloze c{c.ord + 1}" if c.is_cloze else f"card {c.ord + 1} of the note"
        lines += [
            "",
            f"The card being diagnosed is {which}.",
            f"What the learner sees: {c.question}",
            f"Expected answer: {c.answer}",
            "",
            "Review history: "
            + (
                f"{c.review_count} reviews, Again on {c.again_rate:.0%}, {c.lapses} lapses, "
                f"{c.avg_seconds:.0f} seconds per review"
                + (f", FSRS difficulty {c.difficulty:.1f}/10" if c.difficulty is not None else "")
                if c.review_count
                else "not reviewed yet"
            ),
        ]
        if diagnosis.findings:
            lines.append("Problems found:")
            lines += [f"- {f.message} {f.advice}" for f in diagnosis.findings]
    lines += ["", "Suggest one fix for this note."]
    return "\n".join(lines)


CHAT_REPLY_FORMAT = """\
Reply with only a JSON object in a ```json code block, with no other text. \
Use exactly this shape:

```json
{{
  "diagnosis": "why this card is hard, in one or two sentences",
  "action": "keep, rewrite or split",
  "notes": [
    {{"fields": [{fields}]}}
  ],
  "explanation": "what your fix changes and why, in one or two sentences"
}}
```

For "keep", use an empty "notes" list. For "rewrite", give exactly one note. \
For "split", give two or more notes. Every note lists every field above."""


def build_chat_prompt(snapshot: NoteSnapshot, diagnosis: Diagnosis | None) -> str:
    """One message to paste into a chat app such as claude.ai, for people
    without an API key. Same rules and card details as the API request, plus
    the reply format spelled out, since a chat can't be held to a schema."""
    fields = ", ".join(
        json.dumps({"name": n, "value": "…"}, ensure_ascii=False) for n in snapshot.field_names
    )
    return "\n\n".join(
        [
            SYSTEM_PROMPT.strip(),
            "Here is the card.",
            build_user_message(snapshot, diagnosis),
            CHAT_REPLY_FORMAT.format(fields=fields),
        ]
    )


_FENCE = re.compile(r"```[a-zA-Z]*\s*(.*?)```", re.DOTALL)


def extract_json(reply: str) -> dict:
    """Find the suggestion in a pasted chat reply.

    Accepts a ```json block, bare JSON, or JSON with chatter around it.
    """
    decoder = json.JSONDecoder()
    texts = [m.group(1) for m in _FENCE.finditer(reply)] + [reply]
    for text in texts:
        for start, char in enumerate(text):
            if char != "{":
                continue
            try:
                obj, _ = decoder.raw_decode(text, start)
            except ValueError:
                continue
            if isinstance(obj, dict) and "action" in obj:
                return obj
    if not reply.strip():
        raise SuggestionError("Paste Claude's reply first.")
    raise SuggestionError(
        "Couldn't find the suggestion in that reply. Copy Claude's whole answer, "
        "including the part in the code block."
    )


def _media(html: str) -> set[str]:
    return {a or b for a, b in _MEDIA.findall(html)}


def parse_suggestion(data: dict, snapshot: NoteSnapshot) -> Suggestion:
    """Turn the model's JSON into a Suggestion, or raise SuggestionError."""
    action = data.get("action")
    if action not in ACTIONS:
        raise SuggestionError(f"Unknown action {action!r}.")
    raw_notes = data.get("notes") or []
    suggestion = Suggestion(
        action=action,
        diagnosis=str(data.get("diagnosis", "")).strip(),
        explanation=str(data.get("explanation", "")).strip(),
        notes=[],
    )
    if action == "keep":
        return suggestion
    if action == "rewrite" and len(raw_notes) != 1:
        raise SuggestionError(f"A rewrite needs exactly one note, got {len(raw_notes)}.")
    if action == "split" and len(raw_notes) < 2:
        raise SuggestionError("A split needs at least two notes.")

    original = snapshot.as_dict()
    known = set(snapshot.field_names)
    for i, raw in enumerate(raw_notes, 1):
        values: dict[str, str] = {}
        items = raw.get("fields", [])
        if isinstance(items, dict):  # chats sometimes write {"Front": "..."}
            items = [{"name": k, "value": v} for k, v in items.items()]
        for item in items:
            name, value = item.get("name"), item.get("value", "")
            if not isinstance(value, str):
                raise SuggestionError(f"Note {i} gives {name!r} a value that isn't text.")
            if name not in known:
                raise SuggestionError(f"Note {i} uses a field this note type doesn't have: {name!r}.")
            values[name] = value
        if action == "rewrite":
            # A field the model left out keeps its current value.
            values = {n: values.get(n, original[n]) for n in snapshot.field_names}
        else:
            values = {n: values.get(n, "") for n in snapshot.field_names}
        main = snapshot.main_field
        if not values[main].strip():
            raise SuggestionError(f"Note {i} has an empty {main!r} field.")
        if snapshot.is_cloze and not cloze_numbers(values[main]):
            raise SuggestionError(f"Note {i} has no cloze deletions in {main!r}.")
        suggestion.notes.append(values)

    lost = _media(" ".join(snapshot.fields)) - _media(
        " ".join(v for note in suggestion.notes for v in note.values())
    )
    if lost:
        suggestion.warnings.append(
            "The suggestion drops media from the original: " + ", ".join(sorted(lost))
        )
    if action == "rewrite" and suggestion.notes[0] == original:
        suggestion.action = "keep"
        suggestion.notes = []
    return suggestion
