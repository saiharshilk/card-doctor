# Card Doctor

An Anki add-on that finds the flashcards costing you the most review time, explains what's wrong with each one, and points out look-alike cards you keep mixing up.

Most of the time lost in a big collection goes to a small number of bad cards: answers that are too long, lists, cloze cards that hide three things at once, near-duplicates, and pairs of cards that look almost the same but have different answers. Card Doctor ranks your cards by how much they cost you and tells you how to fix each one.

**Status: early draft (v0.1).** It finds and explains problems. It does not edit cards yet. Suggested rewrites come in a later version (see the roadmap below).

![Worst cards tab](docs/worst-cards.png)

## How to use it

1. Open **Tools → Card Doctor…**
2. Enter which cards to check. Any browser search works. The default is `-is:suspended -is:new`, meaning every card you are currently studying.
3. Press **Scan**. Nothing in your collection changes.
4. **Worst cards** tab: your cards ranked by pain score. Click a card to see why it scored high and how to fix it.
5. **Look-alike cards** tab: duplicates, and confusable pairs (same question, different answer).
6. **Open in Browser** opens the selected cards so you can edit them. **Tag for fixing** adds `CardDoctor::fix` to their notes so you can work through them later, including on your phone.

![Look-alike cards tab](docs/look-alike-cards.png)

## How it works

```
your collection ──► collect ──► rules + scoring ──► look-alike search ──► ranked report ──► window
                  (bulk SQL)    (engine/heuristics,   (engine/similarity)
                                 engine/scoring)
```

### 1. Collect (`addon/engine/collect.py`)
Reads cards, notes and the review log with a few bulk SQL queries, so a 50,000-card collection loads in seconds. For each card it records:
- the question and answer as plain text. For cloze cards it rebuilds what you actually see: `[...] is the capital of Burkina Faso` → `Ouagadougou`.
- review history: number of graded reviews, how many were **Again**, total time spent, lapses, and the leech tag.
- FSRS difficulty and stability, if you use FSRS (read from the card's stored memory state).

Image occlusion cards are skipped, since there's no text to judge.

### 2. Check the wording (`addon/engine/heuristics.py`)
Each rule looks for one well-known card-writing problem and gives a concrete fix:

| Rule | Fires when |
|---|---|
| `long-answer` | answer longer than 25 words |
| `list-answer` | answer is a list of 4+ short items |
| `long-question` | question longer than 60 words |
| `little-context` | a cloze blank has fewer than 3 meaningful words around it |
| `many-blanks` | one cloze card hides 3+ things at once (e.g. `{{c1::A}}, {{c1::B}}, {{c1::C}}`) |
| `crowded-note` | one note makes more than 8 cloze cards |
| `filler-blank` | a blank hides only a small word like "the" or "at" |
| `empty-answer` | answer side is empty |

### 3. Check your history (same file)
| Rule | Fires when |
|---|---|
| `leech` | the card is tagged leech |
| `high-again-rate` | you pressed Again on 30%+ of at least 4 reviews |
| `slow` | 25+ seconds per review on average |
| `high-difficulty` | FSRS difficulty 8.5 or more out of 10 |

### 4. Score (`addon/engine/scoring.py`)
Each card gets a **pain score from 0 to 100**:
- **75% history**: Again rate, lapses, how much slower it is than your typical card, and FSRS difficulty. A leech always scores at least 80% here.
- **25% wording**: the wording problems found, weighted by severity.

Cards with fewer than 4 reviews are scored on wording only, so new cards aren't punished for having no history.

### 5. Find look-alike cards (`addon/engine/similarity.py`)
Compares cards from different notes (siblings are expected to look alike):
- **duplicate**: question and answer both 85%+ the same. You're reviewing one fact twice.
- **confusable**: questions 60%+ the same but answers mostly different, e.g. "drug of choice for absence seizures in *children*" vs "in *adults*". These interfere with each other in memory.

Comparing every card with every other card would be too slow, so cards are first grouped by the less common words they share, and only cards within a group are compared. 50,000 cards take about 5 seconds.

### 6. Show (`addon/ui.py`)
A Qt window inside Anki. Scanning runs in the background so Anki stays responsive.

## Settings
**Tools → Add-ons → Card Doctor → Config.** Every threshold above can be changed; see [`addon/config.md`](addon/config.md).

## Known limits in v0.1
- For standard note types, it assumes field 1 is the front and field 2 is the back (and swaps them for reverse cards). Note types with unusual templates may be read wrongly.
- Look-alike detection compares words, not meaning, so "heart attack" and "myocardial infarction" are not matched yet.
- It suggests fixes but does not write them.

## Roadmap
Each step is meant to be one round of work:
1. **Rewrite suggestions**: send a bad card to an AI model (your own API key, or a local model) and get a proposed rewrite or split, shown as a before/after you accept or reject.
2. **Meaning-based matching**: local embeddings to catch duplicates and confusables that use different words.
3. **Keep confusable pairs apart**: an option to stop confusable cards from showing on the same day.
4. **Read the real card templates** instead of assuming field order.
5. **Progress tracking**: rescan later and show whether fixed cards actually got easier.

## Development

```bash
pip install pytest anki   # anki is optional; without it the real-collection test is skipped
pytest -q
python scripts/build.py   # writes dist/card_doctor.ankiaddon
```

Install the built file in Anki with **Tools → Add-ons → Install from file…**. Or, while developing, symlink the `addon/` folder into Anki's `addons21` folder.

Layout:
- `addon/engine/`: the analysis. Plain Python, no Anki imports, fully tested.
- `addon/ui.py`, `addon/__init__.py`: the Anki window and menu item.
- `tests/`: unit tests, plus one end-to-end test against a real Anki collection.

Requires Anki 23.10 or newer.
