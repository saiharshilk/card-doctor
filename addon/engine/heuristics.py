"""Rules that look at how a card is written.

Each rule takes a card and the settings, and returns a Finding or None.
The rules are based on well-known card-writing advice (keep answers
minimal, one fact per card, give enough context, avoid lists).
"""

from __future__ import annotations

import re
from collections.abc import Callable

from .models import CardRecord, Finding
from .text import STOPWORDS, words

Rule = Callable[[CardRecord, dict], "Finding | None"]

_LIST_SPLIT = re.compile(r"\n|;|,|•|•|(?:^|\s)-\s|\d+[.)]\s")


def long_answer(card: CardRecord, cfg: dict) -> Finding | None:
    n = len(words(card.answer))
    limit = cfg["long_answer_words"]
    if n <= limit:
        return None
    severity = 3 if n > limit * 2 else 2
    return Finding(
        "long-answer",
        severity,
        f"The answer is {n} words long.",
        "Cut the answer down to the single fact you want to recall. "
        "Move background detail to an Extra field.",
    )


def list_answer(card: CardRecord, cfg: dict) -> Finding | None:
    parts = [p.strip() for p in _LIST_SPLIT.split(card.answer) if p and p.strip()]
    short_parts = [p for p in parts if len(words(p)) <= 6]
    if len(parts) < cfg["list_items"] or len(short_parts) < cfg["list_items"]:
        return None
    return Finding(
        "list-answer",
        2,
        f"The answer is a list of {len(parts)} items.",
        "Lists are hard to recall in one go. Split them into one card per item, "
        "or use overlapping clozes so each card hides one item.",
    )


def long_question(card: CardRecord, cfg: dict) -> Finding | None:
    n = len(words(card.question))
    if n <= cfg["long_question_words"]:
        return None
    return Finding(
        "long-question",
        1,
        f"The question is {n} words long.",
        "Long prompts slow every review. Keep only the context needed to "
        "point at one answer.",
    )


def too_little_context(card: CardRecord, cfg: dict) -> Finding | None:
    if card.has_image:
        return None
    visible = [w for w in words(card.question) if w not in STOPWORDS]
    if card.is_cloze:
        # The words left around the [...] are the only context.
        if len(visible) >= cfg["min_cloze_context_words"]:
            return None
        return Finding(
            "little-context",
            2,
            f"Only {len(visible)} meaningful words surround the blank.",
            "Add enough context that only one answer fits the blank.",
        )
    if len(visible) >= 1:
        return None
    return Finding(
        "little-context",
        2,
        "The question has no meaningful words.",
        "Write a prompt that points at exactly one answer.",
    )


def many_blanks_at_once(card: CardRecord, cfg: dict) -> Finding | None:
    n = card.cloze_count_in_card
    if not card.is_cloze or n < cfg["max_blanks_per_card"] + 1:
        return None
    return Finding(
        "many-blanks",
        3 if n >= cfg["max_blanks_per_card"] * 2 else 2,
        f"This card hides {n} things at once.",
        "Give each blank its own number (c1, c2, c3...) so each card tests one thing.",
    )


def crowded_cloze_note(card: CardRecord, cfg: dict) -> Finding | None:
    n = card.cloze_numbers_in_note
    if not card.is_cloze or n <= cfg["max_clozes_per_note"]:
        return None
    return Finding(
        "crowded-note",
        1,
        f"Its note makes {n} cloze cards from one passage.",
        "Siblings from a big passage remind each other of their answers. "
        "Split the passage into smaller notes.",
    )


def filler_blank(card: CardRecord, cfg: dict) -> Finding | None:
    if not card.is_cloze:
        return None
    for hidden in card.cloze_texts:
        hidden_words = words(hidden)
        if hidden_words and all(w in STOPWORDS for w in hidden_words):
            return Finding(
                "filler-blank",
                2,
                f'A blank hides only a filler word ("{hidden.strip()}").',
                "Hide the key term instead of a small word.",
            )
    return None


def empty_answer(card: CardRecord, cfg: dict) -> Finding | None:
    if card.answer.strip() or card.has_image:
        return None
    return Finding(
        "empty-answer",
        3,
        "The answer side is empty.",
        "Fill in the answer field, or check the note type's field order.",
    )


# Rules based on your review history rather than the card's wording.


def leech(card: CardRecord, cfg: dict) -> Finding | None:
    if not card.is_leech:
        return None
    return Finding(
        "leech",
        3,
        f"Tagged as a leech after {card.lapses} lapses.",
        "Rewrite it rather than keep drilling. Ask why you keep forgetting it.",
    )


def high_again_rate(card: CardRecord, cfg: dict) -> Finding | None:
    if card.review_count < cfg["min_reviews"]:
        return None
    if card.again_rate < cfg["high_again_rate"]:
        return None
    return Finding(
        "high-again-rate",
        2 if card.again_rate < 0.5 else 3,
        f"You pressed Again on {card.again_rate:.0%} of {card.review_count} reviews.",
        "A card you fail this often is usually unclear or tests too much at once.",
    )


def slow_card(card: CardRecord, cfg: dict) -> Finding | None:
    if card.review_count < cfg["min_reviews"]:
        return None
    if card.avg_seconds < cfg["slow_seconds"]:
        return None
    return Finding(
        "slow",
        1,
        f"Each review takes {card.avg_seconds:.0f} seconds on average.",
        "Slow cards often ask you to reconstruct too much. Make the answer smaller.",
    )


def high_difficulty(card: CardRecord, cfg: dict) -> Finding | None:
    if card.difficulty is None or card.difficulty < cfg["high_difficulty"]:
        return None
    return Finding(
        "high-difficulty",
        2,
        f"FSRS rates its difficulty {card.difficulty:.1f} out of 10.",
        "FSRS learned from your history that this card is hard for you.",
    )


CONTENT_RULES: list[Rule] = [
    long_answer,
    list_answer,
    long_question,
    too_little_context,
    many_blanks_at_once,
    crowded_cloze_note,
    filler_blank,
    empty_answer,
]

BEHAVIOR_RULES: list[Rule] = [leech, high_again_rate, slow_card, high_difficulty]


def run_rules(card: CardRecord, cfg: dict, rules: list[Rule]) -> list[Finding]:
    found = (rule(card, cfg) for rule in rules)
    return [f for f in found if f is not None]
