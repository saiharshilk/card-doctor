"""Run the collector against SQLite tables shaped like Anki's."""

import json
import sqlite3

from addon.engine import analyze, collect_cards

BASIC, CLOZE = 100, 200


class FakeCollection:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(
            """
            create table cards (id integer primary key, nid int, did int, ord int,
                                lapses int, data text, queue int, type int);
            create table notes (id integer primary key, mid int, flds text, tags text);
            create table revlog (id integer primary key, cid int, ease int, time int, type int);
            """
        )
        self.db = self
        self.decks = self
        self.models = self

    # col.db.all
    def all(self, sql):
        return self.conn.execute(sql).fetchall()

    # col.decks.name
    def name(self, did):
        return {1: "Medicine"}[did]

    # col.models.get
    def get(self, mid):
        return {
            BASIC: {"name": "Basic (and reversed card)", "type": 0},
            CLOZE: {"name": "Cloze", "type": 1},
        }[mid]

    # col.find_cards: this fake ignores the search and returns every card
    def find_cards(self, search):
        return [r[0] for r in self.conn.execute("select id from cards")]


def build():
    col = FakeCollection()
    c = col.conn
    c.execute("insert into notes values (10, ?, ?, '')", (BASIC, "Capital of <b>France</b>?\x1fParis"))
    c.execute(
        "insert into notes values (20, ?, ?, 'leech')",
        (CLOZE, "{{c1::Ouagadougou}} is the capital of {{c2::Burkina Faso}}\x1fextra"),
    )
    c.execute("insert into cards values (1, 10, 1, 0, 0, '', 2, 2)")
    c.execute("insert into cards values (2, 10, 1, 1, 0, '', 2, 2)")
    c.execute("insert into cards values (3, 20, 1, 0, 5, ?, 2, 2)", (json.dumps({"s": 1.2, "d": 9.4}),))
    # card 3: 8 graded reviews, 5 of them Again, 40s each; plus one manual reschedule
    for i in range(8):
        c.execute("insert into revlog values (?, 3, ?, 40000, 1)", (1000 + i, 1 if i < 5 else 3))
    c.execute("insert into revlog values (2000, 3, 0, 0, 4)")
    for i in range(6):
        c.execute("insert into revlog values (?, 1, 3, 5000, 1)", (3000 + i,))
    return col


def test_collects_basic_reverse_and_cloze_cards():
    records = {r.card_id: r for r in collect_cards(build())}
    assert records[1].question == "Capital of France?" and records[1].answer == "Paris"
    assert records[2].question == "Paris" and records[2].answer == "Capital of France?"
    cloze = records[3]
    assert cloze.is_cloze
    assert cloze.question == "[...] is the capital of Burkina Faso"
    assert cloze.answer == "Ouagadougou"
    assert (cloze.review_count, cloze.again_count, cloze.total_time_ms) == (8, 5, 320000)
    assert cloze.difficulty == 9.4 and cloze.stability == 1.2
    assert cloze.is_leech and cloze.deck == "Medicine"


def test_end_to_end_ranks_the_leech_first():
    report = analyze(collect_cards(build()))
    assert report.cards_scanned == 3
    assert report.diagnoses[0].card.card_id == 3
