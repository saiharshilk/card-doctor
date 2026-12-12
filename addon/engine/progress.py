"""Did the cards you fixed get easier? Before/after numbers for each fix.

Every fix leaves a dated tag on the notes it touched, for example
CardDoctor::fixed::rewrite::20261212-153000. The tags sync like any other,
so progress can be measured on any computer. This module parses those tags
and compares reviews before and after the fix. It doesn't read the
collection itself; progress_store.py does that.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

FIXED_PREFIX = "CardDoctor::fixed::"
FROM_SPLIT_PREFIX = "CardDoctor::from-split::"
ACTIONS = {
    "rewrite": "Rewritten",
    "split": "Split",
    "apart": "Kept apart",
    "manual": "Fixed by hand",
}
STAMP = "%Y%m%d-%H%M%S"
MIN_REVIEWS = 3  # reviews needed on each side before judging


def stamp(when: datetime) -> str:
    return when.strftime(STAMP)


def fix_tag(action: str, when: datetime) -> str:
    if action not in ACTIONS:
        raise ValueError(f"Unknown fix action {action!r}")
    return f"{FIXED_PREFIX}{action}::{stamp(when)}"


def from_split_tag(when: datetime) -> str:
    return f"{FROM_SPLIT_PREFIX}{stamp(when)}"


def _parse_stamp(text: str) -> float | None:
    try:
        return datetime.strptime(text, STAMP).timestamp()
    except ValueError:
        return None


def parse_fix_tag(tag: str) -> tuple[str, str, float] | None:
    """(action, stamp, epoch seconds) for a fix tag, else None."""
    if not tag.lower().startswith(FIXED_PREFIX.lower()):
        return None
    parts = tag[len(FIXED_PREFIX):].split("::")
    if len(parts) != 2 or parts[0].lower() not in ACTIONS:
        return None
    when = _parse_stamp(parts[1])
    return (parts[0].lower(), parts[1], when) if when is not None else None


def parse_from_split_tag(tag: str) -> str | None:
    if not tag.lower().startswith(FROM_SPLIT_PREFIX.lower()):
        return None
    rest = tag[len(FROM_SPLIT_PREFIX):]
    return rest if _parse_stamp(rest) is not None else None


@dataclass
class FixEvent:
    action: str
    stamp: str
    when: float  # epoch seconds
    note_ids: list[int]  # notes the fix was applied to
    new_note_ids: list[int] = field(default_factory=list)  # splits only

    @property
    def label(self) -> str:
        return ACTIONS[self.action]


def events_from_tags(tags_by_note: dict[int, list[str]]) -> list[FixEvent]:
    """Rebuild the fix history from note tags, newest first.

    Notes fixed in the same action share one stamp (a keep-apart link
    touches several notes at once), so they become one event.
    """
    events: dict[tuple[str, str], FixEvent] = {}
    split_children: dict[str, list[int]] = {}
    for nid, tags in tags_by_note.items():
        for tag in tags:
            parsed = parse_fix_tag(tag)
            if parsed:
                action, st, when = parsed
                ev = events.setdefault((action, st), FixEvent(action, st, when, []))
                ev.note_ids.append(nid)
            child = parse_from_split_tag(tag)
            if child:
                split_children.setdefault(child, []).append(nid)
    for (action, st), ev in events.items():
        ev.note_ids.sort()
        if action == "split":
            ev.new_note_ids = sorted(split_children.get(st, []))
    return sorted(events.values(), key=lambda e: -e.when)


@dataclass
class ReviewStats:
    reviews: int = 0
    again: int = 0
    total_ms: int = 0

    def add(self, ease: int, time_ms: int) -> None:
        self.reviews += 1
        self.again += ease == 1
        self.total_ms += time_ms

    @property
    def again_rate(self) -> float:
        return self.again / self.reviews if self.reviews else 0.0

    @property
    def avg_seconds(self) -> float:
        return self.total_ms / self.reviews / 1000 if self.reviews else 0.0


@dataclass
class FixResult:
    event: FixEvent
    before: ReviewStats
    after: ReviewStats
    verdict: str  # "easier", "harder", "about the same", "too early", "no history"

    @property
    def seconds_saved(self) -> float:
        """Time saved on the reviews done since the fix, at the old pace."""
        if self.verdict in ("too early", "no history"):
            return 0.0
        return (self.before.avg_seconds - self.after.avg_seconds) * self.after.reviews


def judge(before: ReviewStats, after: ReviewStats, min_reviews: int = MIN_REVIEWS) -> str:
    if before.reviews < min_reviews:
        return "no history"
    if after.reviews < min_reviews:
        return "too early"
    again_change = after.again_rate - before.again_rate
    faster = after.avg_seconds <= before.avg_seconds * 0.8
    if again_change <= -0.1 or (faster and again_change <= 0.05):
        return "easier"
    if again_change >= 0.1:
        return "harder"
    return "about the same"


def measure(
    event: FixEvent,
    before_cards: Iterable[int],
    after_cards: Iterable[int],
    reviews: Iterable[tuple[int, int, int, int]],
    min_reviews: int = MIN_REVIEWS,
) -> FixResult:
    """Compare reviews before and after a fix.

    reviews: (card id, review time in ms since epoch, ease, time taken in ms),
    graded reviews only. Before the fix counts reviews of before_cards; after
    counts reviews of after_cards. For a rewrite those are the same cards; for
    a split, the original's cards vs the new notes' cards.
    """
    before_set, after_set = set(before_cards), set(after_cards)
    cutoff_ms = event.when * 1000
    before, after = ReviewStats(), ReviewStats()
    for cid, at_ms, ease, time_ms in reviews:
        if at_ms < cutoff_ms and cid in before_set:
            before.add(ease, time_ms)
        elif at_ms >= cutoff_ms and cid in after_set:
            after.add(ease, time_ms)
    return FixResult(event, before, after, judge(before, after, min_reviews))


@dataclass
class Summary:
    fixes: int
    measured: int
    easier: int
    harder: int
    same: int
    waiting: int  # too early to tell
    minutes_saved: float


def summarize(results: list[FixResult]) -> Summary:
    count = lambda v: sum(r.verdict == v for r in results)  # noqa: E731
    return Summary(
        fixes=len(results),
        measured=sum(r.verdict in ("easier", "harder", "about the same") for r in results),
        easier=count("easier"),
        harder=count("harder"),
        same=count("about the same"),
        waiting=count("too early"),
        minutes_saved=sum(r.seconds_saved for r in results) / 60,
    )


# Scan history ---------------------------------------------------------------

PROBLEM_PAIN = 30  # a card at or above this pain counts as a problem card
SEVERE_PAIN = 60
MAX_SCANS = 30


def scan_entry(when: datetime, search: str, pains: Iterable[float]) -> dict:
    pains = list(pains)
    return {
        "t": stamp(when),
        "q": search,
        "n": len(pains),
        "p": sum(p >= PROBLEM_PAIN for p in pains),
        "s": sum(p >= SEVERE_PAIN for p in pains),
    }


def add_scan(history: list[dict], entry: dict) -> list[dict]:
    return (list(history) + [entry])[-MAX_SCANS:]


def scans_for(history: list[dict], search: str) -> list[dict]:
    """Earlier scans of the same cards, oldest first."""
    return [h for h in history if h.get("q") == search]
