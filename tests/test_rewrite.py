import pytest

from addon.engine import CardRecord, Diagnosis, Finding
from addon.engine.diff import word_diff
from addon.engine.rewrite import (
    SCHEMA,
    NoteSnapshot,
    SuggestionError,
    build_user_message,
    parse_suggestion,
)

BASIC = NoteSnapshot(
    note_id=1,
    notetype="Basic",
    is_cloze=False,
    field_names=["Front", "Back"],
    fields=["List the cranial nerves", "olfactory, optic, oculomotor <img src='nerves.png'>"],
    deck_id=1,
    deck="Anatomy",
)
CLOZE = NoteSnapshot(
    note_id=2,
    notetype="Cloze",
    is_cloze=True,
    field_names=["Text", "Back Extra"],
    fields=["{{c1::A}}, {{c1::B}} and {{c1::C}} form the triad", ""],
    deck_id=1,
    deck="Cardio",
)


def note(**fields):
    return {"fields": [{"name": k, "value": v} for k, v in fields.items()]}


def test_prompt_includes_fields_history_and_problems():
    card = CardRecord(5, 1, "Anatomy", "Basic", False, "List the cranial nerves",
                      "olfactory, optic", review_count=10, again_count=6, lapses=4,
                      total_time_ms=300_000, difficulty=9.1)
    diagnosis = Diagnosis(card, 80, 0.9, 0.3, [Finding("list-answer", 2, "The answer is a list.", "Split it.")])
    text = build_user_message(BASIC, diagnosis)
    assert "<field name='Back'>\nolfactory, optic, oculomotor <img src='nerves.png'>\n</field>" in text
    assert "10 reviews, Again on 60%, 4 lapses, 30 seconds per review, FSRS difficulty 9.1/10" in text
    assert "- The answer is a list. Split it." in text


def test_schema_is_strict_everywhere():
    def check(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for child in node["properties"].values():
                check(child)
        if node.get("type") == "array":
            check(node["items"])

    check(SCHEMA)


def test_rewrite_keeps_fields_the_model_left_out():
    s = parse_suggestion(
        {"action": "rewrite", "diagnosis": "d", "explanation": "e",
         "notes": [note(Front="Which nerve is CN I?")]},
        BASIC,
    )
    assert s.notes == [{"Front": "Which nerve is CN I?", "Back": BASIC.fields[1]}]
    assert s.warnings == []


def test_split_warns_when_media_is_dropped():
    s = parse_suggestion(
        {"action": "split", "diagnosis": "d", "explanation": "e",
         "notes": [note(Front="CN I?", Back="olfactory"), note(Front="CN II?", Back="optic")]},
        BASIC,
    )
    assert len(s.notes) == 2
    assert "nerves.png" in s.warnings[0]


@pytest.mark.parametrize(
    "data, snapshot, message",
    [
        ({"action": "rewrite", "notes": [note(Fronte="x")]}, BASIC, "doesn't have"),
        ({"action": "rewrite", "notes": [note(Front="")]}, BASIC, "empty 'Front'"),
        ({"action": "rewrite", "notes": []}, BASIC, "exactly one note"),
        ({"action": "split", "notes": [note(Front="x")]}, BASIC, "at least two"),
        ({"action": "rewrite", "notes": [note(Text="no blanks here")]}, CLOZE, "no cloze"),
        ({"action": "delete", "notes": []}, BASIC, "Unknown action"),
    ],
)
def test_unsafe_suggestions_are_rejected(data, snapshot, message):
    with pytest.raises(SuggestionError, match=message):
        parse_suggestion(data, snapshot)


def test_cloze_renumbering_is_a_valid_rewrite():
    s = parse_suggestion(
        {"action": "rewrite", "diagnosis": "", "explanation": "",
         "notes": [note(Text="{{c1::A}}, {{c2::B}} and {{c3::C}} form the triad")]},
        CLOZE,
    )
    assert s.action == "rewrite"


def test_unchanged_rewrite_becomes_keep():
    s = parse_suggestion(
        {"action": "rewrite", "diagnosis": "", "explanation": "", "notes": [note(Front=BASIC.fields[0])]},
        BASIC,
    )
    assert s.action == "keep" and s.notes == []


def test_word_diff_marks_removed_and_added_words():
    out = word_diff("The <b>big</b> red dog", "The small red dog")
    assert "line-through'>big</span>" in out
    assert ">small</span>" in out
    assert out.startswith("The ")


TITLED_CLOZE = NoteSnapshot(
    note_id=3,
    notetype="Titled cloze",
    is_cloze=True,
    field_names=["Title", "Passage", "Back Extra"],
    fields=["Cardiology", "{{c1::A}} and {{c1::B}}", ""],
    deck_id=1,
    deck="Cardio",
    question_fields=["Title", "Passage"],
    extra_fields=["Back Extra"],
    cloze_field="Passage",
)


def test_prompt_names_each_fields_role():
    text = build_user_message(TITLED_CLOZE, None)
    assert "Cloze field: Passage" in text
    assert "Shown on the front of the card: Title, Passage" in text
    assert "Background shown on the back: Back Extra" in text


def test_checks_use_the_real_cloze_field():
    ok = parse_suggestion(
        {"action": "rewrite", "diagnosis": "", "explanation": "",
         "notes": [note(Title="Cardiology", Passage="{{c1::A}} and {{c2::B}}")]},
        TITLED_CLOZE,
    )
    assert ok.action == "rewrite"
    with pytest.raises(SuggestionError, match="no cloze deletions in 'Passage'"):
        parse_suggestion(
            {"action": "rewrite", "notes": [note(Title="{{c1::Cardio}}", Passage="A and B")]},
            TITLED_CLOZE,
        )


def test_word_diff_keeps_punctuation_separate():
    out = word_diff("facial nerve", "facial nerve, top")
    assert out.startswith("facial nerve<span")
    assert ">, top</span>" in out
