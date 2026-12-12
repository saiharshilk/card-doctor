"""Entry point of the engine: cards in, ranked report out."""

from __future__ import annotations

from collections import defaultdict

from .heuristics import BEHAVIOR_RULES, CONTENT_RULES, run_rules
from .models import CardRecord, Diagnosis, Report
from .scoring import behavior_score, content_score, pain, typical_seconds
from .similarity import find_similar

DEFAULTS: dict = {
    # Writing rules
    "long_answer_words": 25,
    "long_question_words": 60,
    "list_items": 4,
    "min_cloze_context_words": 3,
    "max_blanks_per_card": 2,
    "max_clozes_per_note": 8,
    # History rules
    "min_reviews": 4,
    "high_again_rate": 0.3,
    "slow_seconds": 25,
    "high_difficulty": 8.5,
    # Look-alike cards
    "duplicate_threshold": 0.85,  # how alike the answers must be
    "duplicate_question_threshold": 0.7,  # how alike the questions must be
    "confusable_question_threshold": 0.6,
    "confusable_answer_max": 0.3,
    "max_group_size": 60,
}


def settings(overrides: dict | None = None) -> dict:
    cfg = dict(DEFAULTS)
    if overrides:
        cfg.update({k: v for k, v in overrides.items() if k in DEFAULTS})
    return cfg


def analyze(cards: list[CardRecord], overrides: dict | None = None) -> Report:
    cfg = settings(overrides)
    typical = typical_seconds(cards)

    pairs = find_similar(cards, cfg)
    pairs_by_card = defaultdict(list)
    for p in pairs:
        pairs_by_card[p.card_id].append(p)
        pairs_by_card[p.other_id].append(p)

    diagnoses = []
    for card in cards:
        content = run_rules(card, cfg, CONTENT_RULES)
        behavior = run_rules(card, cfg, BEHAVIOR_RULES)
        b = behavior_score(card, typical, cfg)
        c = content_score(content)
        diagnoses.append(
            Diagnosis(
                card=card,
                pain=pain(b, c),
                behavior_score=b or 0.0,
                content_score=c,
                findings=sorted(behavior + content, key=lambda f: -f.severity),
                similar=pairs_by_card.get(card.card_id, []),
            )
        )

    diagnoses.sort(key=lambda d: (-d.pain, -d.card.total_time_ms))
    return Report(diagnoses=diagnoses, pairs=pairs, cards_scanned=len(cards))
