# Card Doctor

An Anki add-on that finds the flashcards costing you the most review time, explains what's wrong with each one, and points out look-alike cards you keep mixing up.

Most of the time lost in a big collection goes to a small number of bad cards: answers that are too long, lists, cloze cards that hide three things at once, near-duplicates, and pairs of cards that look almost the same but have different answers. Card Doctor ranks your cards by how much they cost you and tells you how to fix each one.

**Status: early draft (v0.2).** It finds and explains problems, and can ask Claude (Anthropic's AI model) to suggest a fix that you review, edit and apply yourself. Nothing changes in your collection unless you press Apply, and every change can be undone.

![Worst cards tab](docs/worst-cards.png)

## How to use it

1. Open **Tools → Card Doctor…**
2. Enter which cards to check. Any browser search works. The default is `-is:suspended -is:new`, meaning every card you are currently studying.
3. Press **Scan**. Nothing in your collection changes.
4. **Worst cards** tab: your cards ranked by pain score. Click a card to see why it scored high and how to fix it.
5. **Look-alike cards** tab: duplicates, and confusable pairs (same question, different answer).
6. **Suggest a fix (AI)…** asks Claude how to fix the selected card's note, then shows the change (see below).
7. **Open in Browser** opens the selected cards so you can edit them. **Tag for fixing** adds `CardDoctor::fix` to their notes so you can work through them later, including on your phone.

![Look-alike cards tab](docs/look-alike-cards.png)

### Suggest a fix (AI)

![Suggest a fix window](docs/suggest-fix.png)

Select a card and press **Suggest a fix (AI)…**. The first time, Card Doctor asks for your Anthropic API key (from [console.anthropic.com](https://console.anthropic.com/settings/keys)). Claude reads the note, its problems and your review history, and suggests one of three things:

- **Keep**: the card is fine, or it can't be improved without more information.
- **Rewrite**: the note is edited in place, so its cards keep their review history. For cloze notes this is often renumbering the blanks (`c1, c1, c1` → `c1, c2, c3`), which adds new cards that start as new.
- **Split**: the note becomes two or more new notes in the same deck. The original is suspended and tagged `CardDoctor::split-original`, not deleted.

You see a before/after view (removed words in red, added in green), can change anything in **Edit before applying**, and then press **Apply**, **Try again** or **Cancel**. **Apply** is one step in Anki's undo history (Edit → Undo). For a leech you can also give the card a fresh start: remove the leech tag and unsuspend it.

**What is sent, and what it costs:** only the note you ask about (its fields, note type name, deck name, review statistics and the problems found) is sent to Anthropic's API, and only when you press the button. Usage is billed to your own Anthropic account. One suggestion typically costs a few cents with the default model (Claude Opus 5.5 at medium effort). The key is saved in the add-on's settings on your computer and is not synced to AnkiWeb.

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

### 7. Suggest a fix (`addon/engine/rewrite.py`, `addon/engine/claude.py`, `addon/apply.py`)
1. **Snapshot** the note's fields exactly as they are now.
2. **Ask Claude** with a fixed set of card-writing rules (one fact per card, minimal answers, and no new facts: it may only rework what is already on the card) and a strict JSON format, so the answer always has the same shape: a diagnosis, an action (keep, rewrite or split), the new notes, and an explanation. If a safety check declines the request, the API retries it on a fallback model automatically.
3. **Check the answer** before showing it. It must use only real field names, can't leave the first field empty, must keep cloze deletions on cloze notes, and gets a warning if it drops an image or sound.
4. **Show** a word-level before/after view and an editable copy. Your edits are checked again before applying.
5. **Apply** as one undoable step. If the note was edited meanwhile, it refuses rather than overwrite your edit. Rewritten notes are tagged `CardDoctor::rewritten`, split ones `CardDoctor::from-split`.

The add-on calls the HTTP API with Python's standard library rather than Anthropic's SDK, because Anki add-ons ship as a plain zip without an installer and the SDK needs compiled packages that differ per operating system.

## Settings
**Tools → Add-ons → Card Doctor → Config.** Every threshold above can be changed; see [`addon/config.md`](addon/config.md).

## Known limits in v0.2
- For standard note types, it assumes field 1 is the front and field 2 is the back (and swaps them for reverse cards). Note types with unusual templates may be read wrongly.
- Look-alike detection compares words, not meaning, so "heart attack" and "myocardial infarction" are not matched yet.
- AI suggestions work one card at a time. There's no batch mode yet.

## Roadmap
Each step is meant to be one round of work:
1. ~~**Rewrite suggestions**~~ (done in v0.2).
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
- `addon/rewrite_ui.py`: the Suggest a fix window and AI settings.
- `addon/apply.py`: writes an accepted fix into the collection, as one undoable step.
- `tests/`: unit tests, plus one end-to-end test against a real Anki collection.

Requires Anki 23.10 or newer.
