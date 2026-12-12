"""Combine everything into one "pain" score from 0 to 100.

Pain means how much a card costs you. It mixes two parts:

* behavior (75%): what your review history says. How often you fail it,
  how many lapses it has, how slow it is compared with your typical card,
  and its FSRS difficulty.
* content (25%): how many writing problems the rules found, weighted by
  severity.

Cards with too few reviews are judged on content alone, so brand-new cards
are not punished for having no history.
"""

from __future__ import annotations

import math
from statistics import median

from .models import CardRecord, Finding

BEHAVIOR_WEIGHTS = {"again_rate": 0.35, "lapses": 0.25, "slowness": 0.2, "difficulty": 0.2}
BEHAVIOR_SHARE = 0.75


def typical_seconds(cards: list[CardRecord]) -> float:
    """Median seconds per review across every card you have reviewed."""
    times = [c.avg_seconds for c in cards if c.review_count]
    return median(times) if times else 8.0


def behavior_score(card: CardRecord, typical: float, cfg: dict) -> float | None:
    if card.review_count < cfg["min_reviews"]:
        return None
    parts = {
        # 60% Again or worse counts as the worst case.
        "again_rate": min(1.0, card.again_rate / 0.6),
        # 8 lapses or more counts as the worst case; log keeps early lapses meaningful.
        "lapses": min(1.0, math.log1p(card.lapses) / math.log1p(8)),
        # Three times slower than your typical card counts as the worst case.
        "slowness": min(1.0, max(0.0, card.avg_seconds / max(typical, 1.0) - 1) / 2),
    }
    weights = dict(BEHAVIOR_WEIGHTS)
    if card.difficulty is not None:
        parts["difficulty"] = min(1.0, max(0.0, (card.difficulty - 1) / 9))
    else:
        del weights["difficulty"]  # SM-2 users: spread its weight over the rest
    total = sum(weights.values())
    score = sum(parts[k] * w for k, w in weights.items()) / total
    if card.is_leech:
        score = max(score, 0.8)
    return score


def content_score(findings: list[Finding]) -> float:
    # Two severe problems (or three medium ones) count as the worst case.
    return min(1.0, sum(f.severity for f in findings) / 6)


def pain(behavior: float | None, content: float) -> float:
    if behavior is None:
        return round(100 * content * (1 - BEHAVIOR_SHARE), 1)
    return round(100 * (BEHAVIOR_SHARE * behavior + (1 - BEHAVIOR_SHARE) * content), 1)
