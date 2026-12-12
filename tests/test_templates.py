from addon.engine.templates import card_layout, fallback_layout, layouts_for_notetype

FRONT = "{{FrontSide}}\n\n<hr id=answer>\n\n"


def test_basic_and_reversed():
    nt = {"type": 0, "flds": [{"name": "Front"}, {"name": "Back"}], "tmpls": [
        {"ord": 0, "qfmt": "{{Front}}", "afmt": FRONT + "{{Back}}"},
        {"ord": 1, "qfmt": "{{Back}}", "afmt": FRONT + "{{Front}}"},
    ]}
    layouts = layouts_for_notetype(nt)
    assert (layouts[0].question_fields, layouts[0].answer_fields) == (["Front"], ["Back"])
    assert (layouts[1].question_fields, layouts[1].answer_fields) == (["Back"], ["Front"])


def test_vocab_note_type_with_extras():
    names = ["Word", "Reading", "Meaning", "Example Sentence", "Audio", "Notes"]
    layout = card_layout(
        "<div class=big>{{Word}}</div>",
        FRONT + "{{furigana:Reading}}<br>{{Meaning}}<br>{{Example Sentence}}{{Audio}}<br>{{#Notes}}{{Notes}}{{/Notes}}",
        names,
    )
    assert layout.question_fields == ["Word"]
    assert layout.answer_fields == ["Reading", "Meaning", "Audio"]
    assert layout.extra_fields == ["Example Sentence", "Notes"]


def test_type_in_the_answer_counts_as_answer():
    layout = card_layout("{{Front}}\n\n{{type:Back}}", "{{Front}}<hr id=answer>{{type:Back}}", ["Front", "Back"])
    assert layout.question_fields == ["Front"]
    assert layout.answer_fields == ["Back"]
    assert layout.typed_answer


def test_conditional_sections_hint_and_tts():
    layout = card_layout(
        "{{#Add Reverse}}{{Back}}{{/Add Reverse}} {{hint:Clue}} {{tts en_US voices=Apple_Samantha:Back}}",
        FRONT + "{{Front}} {{Tags}} {{Deck}}",
        ["Front", "Back", "Add Reverse", "Clue"],
    )
    assert layout.question_fields == ["Back"]  # "Add Reverse" only decides whether it shows
    assert layout.extra_fields == ["Clue"]
    assert layout.answer_fields == ["Front"]  # Tags and Deck aren't fields


def test_cloze_field_does_not_have_to_be_first():
    layout = card_layout(
        "<b>{{Title}}</b><br>{{cloze:Passage}}",
        "{{cloze:Passage}}<br>{{Back Extra}}",
        ["Title", "Passage", "Back Extra"],
    )
    assert layout.cloze_field == "Passage"
    assert layout.question_fields == ["Title", "Passage"]
    assert layout.extra_fields == ["Back Extra"]


def test_field_names_are_matched_case_insensitively_and_unknown_ones_ignored():
    layout = card_layout("{{front}}", FRONT + "{{BACK}} {{Missing}}", ["Front", "Back"])
    assert (layout.question_fields, layout.answer_fields) == (["Front"], ["Back"])


def test_back_with_only_extra_named_fields_uses_the_first_as_answer():
    layout = card_layout("{{Question}}", FRONT + "{{Explanation}} {{Source}}", ["Question", "Explanation", "Source"])
    assert layout.answer_fields == ["Explanation"]
    assert layout.extra_fields == ["Source"]


def test_custom_extra_names():
    layout = card_layout("{{Q}}", FRONT + "{{A}} {{Why}}", ["Q", "A", "Why"], extra_names=["why"])
    assert layout.answer_fields == ["A"] and layout.extra_fields == ["Why"]


def test_fallback_without_templates():
    assert layouts_for_notetype({"type": 0, "flds": [{"name": "F"}, {"name": "B"}]}) == {}
    assert fallback_layout(["F", "B"], 1).question_fields == ["B"]
