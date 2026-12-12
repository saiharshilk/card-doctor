"""A realistic mock collection for screenshots: good cards, bad cards,
look-alikes, about 90 days of review history, and a few past fixes."""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta

DAY_MS = 86_400_000

# (front, back, kind). kind sets the review history: good cards are easy,
# bad ones are failed often and slow.
PHARM_BASIC = [
    ("Mechanism of action of metformin?", "Decreases hepatic gluconeogenesis", "good"),
    ("Antidote for heparin?", "Protamine sulfate", "good"),
    ("Antidote for warfarin?", "Vitamin K", "good"),
    ("Antidote for benzodiazepine overdose?", "Flumazenil", "good"),
    ("Antidote for opioid overdose?", "Naloxone", "good"),
    ("Drug class of atorvastatin?", "HMG-CoA reductase inhibitor (statin)", "good"),
    ("Classic side effect of statins?", "Myopathy", "good"),
    ("Mechanism of action of omeprazole?", "Irreversible proton pump (H+/K+ ATPase) inhibitor", "good"),
    ("First-line drug for anaphylaxis?", "Intramuscular epinephrine", "good"),
    ("Mechanism of action of furosemide?", "Inhibits the Na-K-2Cl cotransporter in the thick ascending limb", "good"),
    ("Electrolyte disturbance caused by loop diuretics?", "Hypokalemia", "good"),
    ("Mechanism of action of lisinopril?", "ACE inhibitor", "good"),
    ("Drug of choice for absence seizures in children?", "Ethosuximide", "hard"),
    ("Drug of choice for absence seizures in adults?", "Valproate", "hard"),
    ("Most common side effect of ACE inhibitors?", "Dry cough", "fixed"),
    ("Most serious side effect of ACE inhibitors?", "Angioedema", "fixed"),
    ("Antidote for acetaminophen overdose?", "N-acetylcysteine", "good"),
    ("Antidote for paracetamol (acetaminophen) overdose?", "N-acetylcysteine", "good"),
    ("Half-life of digoxin?", "36-48 hours", "leech"),
    ("List the branches of the facial nerve",
     "temporal, zygomatic, buccal, marginal mandibular, cervical", "bad"),
    ("Name the cytochrome P450 inducers",
     "carbamazepine, rifampin, phenytoin, St John's wort, chronic alcohol, griseofulvin, barbiturates", "bad"),
    ("Describe the mechanism of action of aspirin",
     "Aspirin irreversibly acetylates a serine residue in cyclooxygenase (COX-1 and COX-2), "
     "which blocks the conversion of arachidonic acid to prostaglandins and thromboxane A2. "
     "Because platelets have no nucleus they cannot make new enzyme, so the antiplatelet effect "
     "lasts for the life of the platelet, about 7 to 10 days.", "bad"),
    ("Mechanism of action of clopidogrel?", "Irreversibly blocks the P2Y12 ADP receptor on platelets", "fixed"),
    ("Mechanism of action of tamoxifen?", "Selective estrogen receptor modulator (SERM)", "fixed"),
    ("Reversal agent for dabigatran?", "Idarucizumab", "fixed"),
]

PHARM_CLOZE = [
    ("{{c1::Hypotension}}, {{c1::jugular venous distension}} and {{c1::muffled heart sounds}} "
     "make up Beck's triad", "Cardiac tamponade", "bad"),
    ("ACE inhibitors are contraindicated {{c1::in}} pregnancy", "", "bad"),
    ("{{c1::Ethambutol}} can cause optic neuritis", "", "good"),
    ("Isoniazid is given with {{c1::pyridoxine (vitamin B6)}} to prevent peripheral neuropathy", "", "good"),
    ("Lithium has a {{c1::narrow}} therapeutic index", "", "good"),
]

VOCAB = [
    ("食べる", "たべる", "to eat",
     "毎日朝ごはんを食べる。 I eat breakfast every morning before I leave for work.", "good"),
    ("飲む", "のむ", "to drink", "水をたくさん飲む。 I drink a lot of water.", "good"),
    ("勉強する", "べんきょうする", "to study",
     "図書館で日本語を勉強する。 I study Japanese at the library.", "good"),
    ("難しい", "むずかしい", "difficult", "この問題は難しい。 This problem is difficult.", "hard"),
]

PROFILES = {  # reviews, chance of Again, seconds per review, FSRS difficulty
    "good": ((6, 10), 0.05, (4, 9), (2.0, 4.5)),
    "hard": ((10, 16), 0.35, (8, 14), (6.5, 8.0)),
    "bad": ((12, 22), 0.5, (25, 50), (8.0, 9.6)),
    "leech": ((18, 24), 0.55, (12, 18), (9.6, 9.9)),
}


def make_vocab_notetype(col) -> dict:
    mm = col.models
    nt = mm.new("Japanese vocab")
    for name in ("Word", "Reading", "Meaning", "Example Sentence", "Notes"):
        mm.add_field(nt, mm.new_field(name))
    t = mm.new_template("Recognition")
    t["qfmt"] = "<div style='font-size:40px'>{{Word}}</div>"
    t["afmt"] = ("{{FrontSide}}<hr id=answer>{{Reading}}<br>{{Meaning}}"
                 "<br><i>{{Example Sentence}}</i>{{#Notes}}<br>{{Notes}}{{/Notes}}")
    mm.add_template(nt, t)
    mm.add(nt)
    return mm.by_name("Japanese vocab")


class Builder:
    def __init__(self, col, now: datetime):
        self.col = col
        self.now = now
        self.now_ms = int(now.timestamp() * 1000)
        self.rng = random.Random(7)
        self.used_ids: set[int] = set()
        self.today = col.sched.today

    def note(self, notetype: str, deck: str, fields: list[str], tags=()) -> int:
        n = self.col.new_note(self.col.models.by_name(notetype))
        for i, v in enumerate(fields):
            n.fields[i] = v
        n.tags = list(tags)
        self.col.add_note(n, self.col.decks.id(deck))
        return n.id

    def _review(self, cid: int, at_ms: int, ease: int, seconds: float) -> None:
        rid = at_ms
        while rid in self.used_ids:
            rid += 1
        self.used_ids.add(rid)
        self.col.db.execute(
            "insert into revlog (id, cid, usn, ease, ivl, lastIvl, factor, time, type) "
            "values (?, ?, -1, ?, 1, 1, 2500, ?, 1)",
            rid, cid, ease, int(seconds * 1000),
        )

    def history(self, nid: int, kind: str, start_days: float = 90, end_days: float = 1,
                again: float | None = None, seconds: tuple | None = None, count: int | None = None) -> None:
        """Spread reviews of every card of a note between start_days and end_days ago."""
        reviews, p_again, secs, diff = PROFILES[kind]
        p_again = p_again if again is None else again
        secs = secs if seconds is None else seconds
        n = count or self.rng.randint(*reviews)
        for cid in self.col.find_cards(f"nid:{nid}"):
            lapses = 0
            for i in range(n):
                frac = i / max(n - 1, 1)
                days = start_days - (start_days - end_days) * frac
                at = self.now_ms - int(days * DAY_MS) - self.rng.randint(0, 3_600_000)
                ease = 1 if self.rng.random() < p_again else self.rng.choice([3, 3, 3, 4])
                lapses += ease == 1 and i > 0
                self._review(cid, at, ease, self.rng.uniform(*secs))
            d = self.rng.uniform(*diff)
            self.col.db.execute(
                "update cards set type = 2, queue = 2, ivl = ?, due = ?, reps = ?, lapses = ?, "
                "data = ? where id = ?",
                self.rng.randint(3, 40), self.today + self.rng.randint(0, 20), n, lapses,
                json.dumps({"s": round(self.rng.uniform(2, 60), 2), "d": round(d, 2)}), cid,
            )

    def before_after(self, nid: int, fixed: datetime, before: tuple, after: tuple, *, cids=None) -> None:
        """Reviews before a fix (again rate, seconds, count) and after it."""
        fixed_ms = int(fixed.timestamp() * 1000)
        days_since = (self.now_ms - fixed_ms) / DAY_MS
        targets = cids or self.col.find_cards(f"nid:{nid}")
        for cid in targets:
            for (p, secs, n), (lo, hi) in ((before, (days_since + 40, days_since + 0.5)),
                                           (after, (days_since - 0.5, 0.5))):
                # Exactly round(p * n) Agains, so the before/after numbers are as written.
                agains = set(self.rng.sample(range(n), round(p * n))) if n else set()
                for i in range(n):
                    days = lo - (lo - hi) * (i / max(n - 1, 1))
                    ease = 1 if i in agains else 3
                    self._review(cid, self.now_ms - int(days * DAY_MS), ease, self.rng.gauss(secs, 2))
            self.col.db.execute(
                "update cards set type = 2, queue = 2, ivl = 12, due = ?, data = ? where id = ?",
                self.today + 5, json.dumps({"s": 15.0, "d": 4.2}), cid,
            )


def build(col, now: datetime | None = None) -> dict:
    """Fill an empty collection. Returns note ids the screenshots need."""
    from card_doctor.engine.progress import fix_tag, from_split_tag

    now = now or datetime.now().replace(microsecond=0)
    b = Builder(col, now)
    make_vocab_notetype(col)
    ids: dict[str, int] = {}
    ago = lambda days: now - timedelta(days=days)  # noqa: E731

    fixed_at = {
        "Mechanism of action of clopidogrel?": ("rewrite", 32),
        "Mechanism of action of tamoxifen?": ("manual", 11),
        "Reversal agent for dabigatran?": ("rewrite", 2),
    }
    for front, back, kind in PHARM_BASIC:
        tags = ["leech"] if kind == "leech" else []
        if front in fixed_at:
            action, days = fixed_at[front]
            tags.append(fix_tag(action, ago(days)))
        nid = b.note("Basic", "Pharmacology", [front, back], tags)
        ids[front] = nid
        if kind in PROFILES:
            b.history(nid, kind)

    # Past fixes with before/after history (shown on the Progress tab).
    b.before_after(ids["Mechanism of action of clopidogrel?"], ago(32), (0.55, 34, 9), (0.1, 9, 7))
    b.before_after(ids["Mechanism of action of tamoxifen?"], ago(11), (0.25, 14, 8), (0.25, 13, 4))
    b.before_after(ids["Reversal agent for dabigatran?"], ago(2), (0.6, 28, 7), (0.0, 7, 1))

    # The two ACE inhibitor cards were kept apart 18 days ago.
    pair = [ids["Most common side effect of ACE inhibitors?"], ids["Most serious side effect of ACE inhibitors?"]]
    col.tags.bulk_add(pair, f"CardDoctor::apart::{min(pair)} {fix_tag('apart', ago(18))}")
    for nid in pair:
        b.before_after(nid, ago(18), (0.45, 11, 8), (0.12, 7, 6))

    # A list card split into three, 24 days ago. The original is suspended.
    original = b.note("Basic", "Pharmacology",
                      ["List the cytochrome P450 inhibitors", "ketoconazole, clarithromycin, grapefruit juice"],
                      [fix_tag("split", ago(24))])
    b.before_after(original, ago(24), (0.6, 42, 10), (0, 0, 0))
    col.sched.suspend_cards(col.find_cards(f"nid:{original}"))
    for front, back in [("Cytochrome P450 inhibitor: antifungal?", "Ketoconazole"),
                        ("Cytochrome P450 inhibitor: macrolide?", "Clarithromycin"),
                        ("Cytochrome P450 inhibitor: fruit?", "Grapefruit juice")]:
        nid = b.note("Basic", "Pharmacology", [front, back], [from_split_tag(ago(24))])
        b.before_after(nid, ago(24), (0, 0, 0), (0.08, 6, 5))

    for text, extra, kind in PHARM_CLOZE:
        nid = b.note("Cloze", "Pharmacology", [text, extra])
        ids[text] = nid
        b.history(nid, kind)

    for word, reading, meaning, example, kind in VOCAB:
        nid = b.note("Japanese vocab", "Japanese", [word, reading, meaning, example, ""])
        ids[word] = nid
        b.history(nid, kind)

    return ids
