"""Plain data types shared by every part of the engine.

Nothing here imports Anki, so the engine can be tested on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CardRecord:
    """One card, flattened into what Card Doctor needs to judge it."""

    card_id: int
    note_id: int
    deck: str
    notetype: str
    is_cloze: bool
    question: str  # plain text the learner sees before flipping
    answer: str  # plain text of the part being tested
    lapses: int = 0
    review_count: int = 0  # graded reviews in the review log
    again_count: int = 0  # how many of those were "Again"
    total_time_ms: int = 0  # time spent on all graded reviews
    difficulty: float | None = None  # FSRS difficulty, 1 (easy) to 10 (hard)
    stability: float | None = None  # FSRS stability, in days
    tags: list[str] = field(default_factory=list)
    deck_id: int = 0
    ord: int = 0  # which card of its note this is (0 = first)
    # Cloze-only details, filled by the collector.
    cloze_count_in_card: int = 0  # deletions hidden at once on this card
    cloze_numbers_in_note: int = 0  # distinct c1, c2, ... on the note
    cloze_texts: list[str] = field(default_factory=list)
    has_image: bool = False
    # From the card's template: which fields it shows as question and answer.
    question_fields: list[str] = field(default_factory=list)
    answer_fields: list[str] = field(default_factory=list)
    typed_answer: bool = False
    fixed_on: str | None = None  # stamp of the latest fix; history counts from then

    @property
    def again_rate(self) -> float:
        return self.again_count / self.review_count if self.review_count else 0.0

    @property
    def avg_seconds(self) -> float:
        if not self.review_count:
            return 0.0
        return self.total_time_ms / self.review_count / 1000

    @property
    def total_minutes(self) -> float:
        return self.total_time_ms / 60000

    @property
    def is_leech(self) -> bool:
        return any(t.lower() == "leech" for t in self.tags)


@dataclass
class Finding:
    """One specific problem with a card, with a fix the learner can act on."""

    code: str
    severity: int  # 1 = minor, 2 = worth fixing, 3 = likely hurting you
    message: str
    advice: str


@dataclass
class SimilarPair:
    """Two cards from different notes that look alike."""

    card_id: int
    other_id: int
    kind: str  # "duplicate" or "confusable"
    question_similarity: float
    answer_similarity: float


@dataclass
class Diagnosis:
    card: CardRecord
    pain: float  # 0 to 100; higher means this card costs you more
    behavior_score: float  # 0 to 1, from your review history
    content_score: float  # 0 to 1, from how the card is written
    findings: list[Finding] = field(default_factory=list)
    similar: list[SimilarPair] = field(default_factory=list)


@dataclass
class Report:
    diagnoses: list[Diagnosis]  # sorted, most painful first
    pairs: list[SimilarPair]
    cards_scanned: int

    def top(self, n: int) -> list[Diagnosis]:
        return self.diagnoses[:n]
