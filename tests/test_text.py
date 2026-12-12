from addon.engine.text import (
    cloze_numbers,
    content_tokens,
    render_cloze,
    strip_html,
    without_cloze_markup,
)


def test_strip_html_keeps_line_breaks_and_drops_media():
    raw = "Krebs<br>cycle&nbsp;steps<div>one</div>[sound:a.mp3]<img src='x.png'>"
    assert strip_html(raw) == "Krebs\ncycle steps\none\n[image]"


def test_render_cloze_hides_only_the_active_number():
    q, a, hidden = render_cloze("{{c1::Paris}} is the capital of {{c2::France::country}}", 0)
    assert q == "[...] is the capital of France"
    assert a == "Paris"
    assert hidden == ["Paris"]

    q, a, _ = render_cloze("{{c1::Paris}} is the capital of {{c2::France::country}}", 1)
    assert q == "Paris is the capital of [country]"
    assert a == "France"


def test_cloze_numbers_and_tokens():
    assert cloze_numbers("{{c1::a}} {{c3::b}} {{c1::c}}") == {1, 3}
    assert content_tokens("The mitochondria is the powerhouse") == {"mitochondria", "powerhouse"}


def test_without_cloze_markup():
    assert without_cloze_markup("{{c1::Paris::city}} is in {{c2::France}}") == "Paris is in France"
