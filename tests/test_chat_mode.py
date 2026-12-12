import pytest

from addon.engine.rewrite import (
    NoteSnapshot,
    SuggestionError,
    build_chat_prompt,
    extract_json,
    parse_suggestion,
)

SNAP = NoteSnapshot(1, "Basic", False, ["Front", "Back"], ["List the cranial nerves", "olfactory, optic"],
                    1, "Anatomy", question_fields=["Front"], answer_fields=["Back"])

REPLY = '{"diagnosis": "A list.", "action": "split", "notes": [' \
        '{"fields": [{"name": "Front", "value": "CN I?"}, {"name": "Back", "value": "Olfactory"}]},' \
        '{"fields": [{"name": "Front", "value": "CN II?"}, {"name": "Back", "value": "Optic"}]}],' \
        '"explanation": "One nerve per card."}'


def test_prompt_has_rules_card_and_reply_format():
    prompt = build_chat_prompt(SNAP, None)
    assert prompt.startswith("You help people improve their Anki flashcards.")
    assert "<field name='Back'>\nolfactory, optic\n</field>" in prompt
    assert '{"name": "Front", "value": "…"}, {"name": "Back", "value": "…"}' in prompt
    assert "```json" in prompt


@pytest.mark.parametrize(
    "reply",
    [
        REPLY,
        f"```json\n{REPLY}\n```",
        f"Here's my suggestion:\n\n```json\n{REPLY}\n```\n\nLet me know if you'd like changes!",
        f"Sure! {REPLY} Hope that helps.",
        f"```\n{REPLY}\n```",
    ],
)
def test_reply_is_found_wherever_it_is(reply):
    data = extract_json(reply)
    s = parse_suggestion(data, SNAP)
    assert s.action == "split" and len(s.notes) == 2


def test_braces_inside_values_and_other_json_before_it():
    reply = 'Example: {"a": 1}\n' + REPLY.replace("CN I?", "Which {nerve} is CN I?")
    assert extract_json(reply)["notes"][0]["fields"][0]["value"] == "Which {nerve} is CN I?"


def test_fields_written_as_a_mapping_are_accepted():
    data = {"action": "rewrite", "diagnosis": "", "explanation": "",
            "notes": [{"fields": {"Front": "Cranial nerve I?", "Back": "Olfactory"}}]}
    assert parse_suggestion(data, SNAP).notes[0] == {"Front": "Cranial nerve I?", "Back": "Olfactory"}


@pytest.mark.parametrize(
    "reply, message",
    [
        ("", "Paste"),
        ("I think this card is fine as it is.", "Couldn't find"),
        ('```json\n{"action": "rewrite", "notes": [\n```', "Couldn't find"),  # cut off
    ],
)
def test_unusable_replies_explain_what_to_do(reply, message):
    with pytest.raises(SuggestionError, match=message):
        extract_json(reply)


def test_non_text_values_are_rejected():
    data = {"action": "rewrite", "notes": [{"fields": [{"name": "Front", "value": 5}]}]}
    with pytest.raises(SuggestionError, match="isn't text"):
        parse_suggestion(data, SNAP)
