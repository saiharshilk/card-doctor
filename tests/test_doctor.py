from addon.engine import CardRecord, analyze


def card(cid, question, answer, note=None, **kw):
    return CardRecord(
        card_id=cid,
        note_id=note if note is not None else cid,
        deck="Default",
        notetype="Basic",
        is_cloze=kw.pop("is_cloze", False),
        question=question,
        answer=answer,
        **kw,
    )


def codes(report, cid):
    d = next(d for d in report.diagnoses if d.card.card_id == cid)
    return {f.code for f in d.findings}


def test_good_card_has_no_findings_and_no_pain():
    good = card(1, "Capital of France?", "Paris", review_count=10, total_time_ms=50_000)
    report = analyze([good])
    assert codes(report, 1) == set()
    assert report.diagnoses[0].pain < 10


def test_wording_rules_fire():
    long = card(1, "Describe the Krebs cycle", " ".join(["word"] * 60))
    listy = card(2, "Name the cranial nerves", "olfactory, optic, oculomotor, trochlear, trigeminal")
    blanks = card(
        3, "[...] and [...] and [...] form the triad", "a / b / c", is_cloze=True,
        cloze_count_in_card=3, cloze_texts=["Hypotension", "JVD", "muffled sounds"],
    )
    filler = card(
        4, "Water boils at 100 degrees [...] sea level", "at", is_cloze=True,
        cloze_count_in_card=1, cloze_texts=["at"],
    )
    report = analyze([long, listy, blanks, filler])
    assert "long-answer" in codes(report, 1)
    assert "list-answer" in codes(report, 2)
    assert "many-blanks" in codes(report, 3)
    assert "filler-blank" in codes(report, 4)


def test_history_drives_the_ranking():
    easy = card(1, "Capital of France?", "Paris", review_count=10, again_count=0,
                total_time_ms=50_000, difficulty=2.0)
    hard = card(2, "Capital of Burkina Faso?", "Ouagadougou", review_count=10, again_count=6,
                lapses=6, total_time_ms=300_000, difficulty=9.5, tags=["leech"])
    report = analyze([easy, hard])
    assert report.diagnoses[0].card.card_id == 2
    assert {"leech", "high-again-rate", "high-difficulty", "slow"} <= codes(report, 2)
    assert report.diagnoses[0].pain > 50 > report.diagnoses[1].pain


def test_new_cards_are_judged_on_wording_only():
    fresh = card(1, "Capital of France?", "Paris", review_count=1, again_count=1)
    report = analyze([fresh])
    assert "high-again-rate" not in codes(report, 1)
    assert report.diagnoses[0].pain == 0


def test_duplicates_and_confusables_across_notes():
    cards = [
        card(1, "Which enzyme converts angiotensin I to angiotensin II?", "ACE"),
        card(2, "Which enzyme converts angiotensin I into angiotensin II", "ACE"),
        card(3, "Which enzyme converts pepsinogen to pepsin?", "HCl / pepsin itself"),
        card(4, "Drug of choice for absence seizures in children", "Ethosuximide"),
        card(5, "Drug of choice for absence seizures in adults", "Valproate"),
        # Siblings on one note are expected to look alike: not reported.
        card(6, "Drug of choice for absence seizures in children", "Ethosuximide", note=4),
    ]
    report = analyze(cards)
    kinds = {(p.card_id, p.other_id): p.kind for p in report.pairs}
    norm = {tuple(sorted(k)): v for k, v in kinds.items()}
    assert norm[(1, 2)] == "duplicate"
    assert norm[(4, 5)] == "confusable"
    assert (4, 6) not in norm
    assert (1, 3) not in norm


def test_thresholds_can_be_overridden():
    c = card(1, "Q?", " ".join(["word"] * 20))
    assert "long-answer" not in codes(analyze([c]), 1)
    assert "long-answer" in codes(analyze([c], {"long_answer_words": 10}), 1)


def test_same_answer_to_a_reworded_question_is_a_duplicate():
    cards = [
        card(1, "Antidote for acetaminophen overdose?", "N-acetylcysteine"),
        card(2, "Antidote for paracetamol (acetaminophen) overdose?", "N-acetylcysteine"),
        # Same answer, but a different question: not a duplicate.
        card(3, "Antidote for paracetamol poisoning in children?", "N-acetylcysteine"),
    ]
    pairs = {tuple(sorted((p.card_id, p.other_id))): p.kind for p in analyze(cards).pairs}
    assert pairs.get((1, 2)) == "duplicate"
    assert (1, 3) not in pairs


def test_notes_from_one_split_are_not_look_alikes():
    tag = "CardDoctor::from-split::20261118-100000"
    cards = [
        card(1, "Cytochrome P450 inhibitor: macrolide?", "Clarithromycin", tags=[tag]),
        card(2, "Cytochrome P450 inhibitor: antifungal?", "Ketoconazole", tags=[tag]),
        card(3, "Cytochrome P450 inhibitor: fruit?", "Grapefruit juice"),
    ]
    pairs = {tuple(sorted((p.card_id, p.other_id))) for p in analyze(cards).pairs}
    assert (1, 2) not in pairs
    assert (1, 3) in pairs  # card 3 isn't from that split
