"""Turn Anki field HTML into plain text, and pull apart cloze deletions."""

from __future__ import annotations

import html
import re

_CLOZE = re.compile(r"\{\{c(\d+)::(.*?)(?:::(.*?))?\}\}", re.DOTALL)
_SOUND = re.compile(r"\[sound:[^\]]*\]")
_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_BLOCK = re.compile(r"<\s*/?\s*(br|div|p|li|ul|ol|tr|h\d)\b[^>]*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)

STOPWORDS = frozenset(
    """a an the and or of to in on at for by with from as is are was were be been
    into onto it its this that these those which who whom what when where why how not no
    do does did has have had will would can could should may might must than then
    there their they them he she his her we our you your i me my""".split()
)


def has_image(field_html: str) -> bool:
    return bool(_IMG.search(field_html))


def strip_html(field_html: str) -> str:
    """Plain text with line breaks kept where the HTML had blocks or <br>."""
    text = _SOUND.sub(" ", field_html)
    text = _IMG.sub(" [image] ", text)
    text = _BLOCK.sub("\n", text)
    text = _TAG.sub("", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def content_tokens(text: str) -> set[str]:
    """Words that carry meaning: no stopwords, no single letters."""
    return {w for w in words(text) if len(w) > 1 and w not in STOPWORDS}


def cloze_numbers(text: str) -> set[int]:
    return {int(m.group(1)) for m in _CLOZE.finditer(text)}


def render_cloze(text: str, ord_: int) -> tuple[str, str, list[str]]:
    """Return (question, answer, hidden_texts) for cloze card number ord_+1.

    The question shows the active deletions as [...] (or [hint]) and every
    other deletion as its plain text, the way Anki shows it.
    """
    target = ord_ + 1
    hidden: list[str] = []

    def repl(m: re.Match[str]) -> str:
        num, body, hint = int(m.group(1)), m.group(2), m.group(3)
        if num == target:
            hidden.append(body)
            return f"[{hint}]" if hint else "[...]"
        return body

    question = _CLOZE.sub(repl, text)
    return question, " / ".join(hidden), hidden


def without_cloze_markup(text: str) -> str:
    """'{{c1::Paris::city}} is…' -> 'Paris is…', for previews."""
    return _CLOZE.sub(lambda m: m.group(2), text)


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def normalize(text: str) -> str:
    """Lower-case words only, for exact-match comparisons."""
    return " ".join(words(text))
