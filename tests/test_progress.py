from datetime import datetime

from addon.engine.progress import (
    MAX_SCANS,
    ReviewStats,
    add_scan,
    events_from_tags,
    fix_tag,
    from_split_tag,
    judge,
    measure,
    parse_fix_tag,
    scan_entry,
    scans_for,
    summarize,
)

WHEN = datetime(2026, 12, 1, 9, 30, 0)
T = WHEN.timestamp() * 1000
DAY = 86_400_000


def stats(reviews, again, seconds):
    return ReviewStats(reviews, again, int(reviews * seconds * 1000))


def test_fix_tags_round_trip():
    tag = fix_tag("rewrite", WHEN)
    assert tag == "CardDoctor::fixed::rewrite::20261201-093000"
    action, stamp, when = parse_fix_tag(tag)
    assert (action, stamp, when) == ("rewrite", "20261201-093000", WHEN.timestamp())
    assert parse_fix_tag("CardDoctor::fixed::rewrite::garbage") is None
    assert parse_fix_tag("CardDoctor::fix") is None


def test_events_group_notes_by_stamp_and_find_split_children():
    tags = {
        1: [fix_tag("apart", WHEN)],
        2: [fix_tag("apart", WHEN), "leech"],
        3: [fix_tag("split", WHEN)],
        4: [from_split_tag(WHEN)],
        5: [from_split_tag(WHEN)],
        6: [fix_tag("rewrite", datetime(2026, 12, 5))],
    }
    events = events_from_tags(tags)
    assert [e.action for e in events] == ["rewrite", "apart", "split"] or \
           [e.action for e in events] == ["rewrite", "split", "apart"]
    by_action = {e.action: e for e in events}
    assert by_action["apart"].note_ids == [1, 2]
    assert by_action["split"].note_ids == [3] and by_action["split"].new_note_ids == [4, 5]


def test_judging():
    assert judge(stats(10, 6, 20), stats(5, 0, 8)) == "easier"
    assert judge(stats(10, 1, 20), stats(10, 1, 10)) == "easier"  # much faster, not worse
    assert judge(stats(10, 0, 8), stats(5, 3, 8)) == "harder"
    assert judge(stats(10, 2, 8), stats(5, 1, 8)) == "about the same"
    assert judge(stats(10, 6, 20), stats(2, 0, 8)) == "too early"
    assert judge(stats(1, 1, 20), stats(9, 0, 8)) == "no history"


def test_measure_splits_reviews_at_the_fix_time():
    event = events_from_tags({1: [fix_tag("rewrite", WHEN)]})[0]
    reviews = [
        (100, T - 3 * DAY, 1, 30_000),
        (100, T - 2 * DAY, 1, 30_000),
        (100, T - 1 * DAY, 3, 30_000),
        (100, T + 1 * DAY, 3, 6_000),
        (100, T + 2 * DAY, 3, 6_000),
        (100, T + 3 * DAY, 3, 6_000),
        (999, T + 3 * DAY, 1, 6_000),  # some other card: ignored
    ]
    result = measure(event, [100], [100], reviews)
    assert (result.before.reviews, result.before.again) == (3, 2)
    assert (result.after.reviews, result.after.again) == (3, 0)
    assert result.verdict == "easier"
    assert result.seconds_saved == (30 - 6) * 3
    summary = summarize([result])
    assert (summary.fixes, summary.measured, summary.easier) == (1, 1, 1)
    assert summary.minutes_saved == 1.2


def test_scan_history_is_capped_and_filtered_by_search():
    history = []
    for i in range(MAX_SCANS + 5):
        history = add_scan(history, scan_entry(WHEN, "deck:A" if i % 2 else "deck:B", [10, 45, 70]))
    assert len(history) == MAX_SCANS
    assert history[-1] == {"t": "20261201-093000", "q": "deck:B", "n": 3, "p": 2, "s": 1}
    assert all(h["q"] == "deck:A" for h in scans_for(history, "deck:A"))
