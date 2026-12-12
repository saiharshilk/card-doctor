"""Find look-alike cards on different notes.

Two kinds of pair matter:

* duplicate: the same answer to a very similar question. You review the
  fact twice.
* confusable: nearly the same question but a different answer. These
  interfere with each other, so you keep mixing them up.

Comparing every card with every other is too slow for big collections, so
cards are first grouped by the rarer words they share, and only cards in
the same group are compared.
"""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations

from .models import CardRecord, SimilarPair
from .progress import parse_from_split_tag
from .text import content_tokens, jaccard, normalize


def find_similar(cards: list[CardRecord], cfg: dict) -> list[SimilarPair]:
    q_tokens = [content_tokens(c.question) for c in cards]
    # Notes made by splitting one note are parallel on purpose, like siblings.
    split_from = [
        {s for s in map(parse_from_split_tag, c.tags) if s} for c in cards
    ]
    a_tokens = [content_tokens(c.answer) for c in cards]

    candidates: set[tuple[int, int]] = set()

    # 1. Cards whose questions are identical once punctuation and case go.
    by_text: dict[str, list[int]] = defaultdict(list)
    for i, c in enumerate(cards):
        key = normalize(c.question)
        if key:
            by_text[key].append(i)
    for group in by_text.values():
        if len(group) <= cfg["max_group_size"]:
            candidates.update(combinations(group, 2))

    # 2. Cards sharing at least two uncommon words.
    index: dict[str, list[int]] = defaultdict(list)
    for i, toks in enumerate(q_tokens):
        for t in toks:
            index[t].append(i)
    shared: dict[tuple[int, int], int] = defaultdict(int)
    for posting in index.values():
        if len(posting) < 2 or len(posting) > cfg["max_group_size"]:
            continue  # too common to tell cards apart
        for pair in combinations(posting, 2):
            shared[pair] += 1
    candidates.update(p for p, n in shared.items() if n >= 2)

    pairs: list[SimilarPair] = []
    for i, j in candidates:
        a, b = cards[i], cards[j]
        if a.note_id == b.note_id or split_from[i] & split_from[j]:
            continue  # siblings are expected to look alike
        q_sim = jaccard(q_tokens[i], q_tokens[j])
        if normalize(a.question) == normalize(b.question):
            q_sim = 1.0
        a_sim = jaccard(a_tokens[i], a_tokens[j])
        if normalize(a.answer) == normalize(b.answer):
            a_sim = 1.0
        kind = _classify(q_sim, a_sim, cfg)
        if kind:
            pairs.append(SimilarPair(a.card_id, b.card_id, kind, q_sim, a_sim))

    pairs.sort(key=lambda p: (p.kind != "duplicate", -p.question_similarity))
    return pairs


def _classify(q_sim: float, a_sim: float, cfg: dict) -> str | None:
    if q_sim >= cfg["duplicate_question_threshold"] and a_sim >= cfg["duplicate_threshold"]:
        return "duplicate"
    if q_sim >= cfg["confusable_question_threshold"] and a_sim <= cfg["confusable_answer_max"]:
        return "confusable"
    return None
