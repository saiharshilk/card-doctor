# Card Doctor

An Anki add-on that finds the flashcards costing you the most review time, explains what's wrong with each one, and points out look-alike cards you keep mixing up.

Most of the time lost in a big collection goes to a small number of bad cards: answers that are too long, lists, cloze cards that hide three things at once, near-duplicates, and pairs of cards that look almost the same but have different answers. Card Doctor ranks your cards by how much they cost you and tells you how to fix each one.

**Status: early draft (v0.7).** It finds and explains problems, and can ask Claude (Anthropic's AI model) to suggest a fix that you review, edit and apply yourself. Your notes only change when you press Apply, Keep apart, Tag for fixing or Mark as fixed, and every change can be undone.

![Worst cards tab](docs/worst-cards.png)

## Install

1. Open the [latest release](https://github.com/saiharshilk/card-doctor/releases/latest) and download **card_doctor.ankiaddon**.
2. In Anki: **Tools → Add-ons → Install from file…**, choose that file, then restart Anki.

Requires Anki 23.10 or newer. Don't use the files on the Actions tab: GitHub zips them, and Anki shows "Invalid add-on manifest" for a zip. If you already have one, unzip it first and install the `card_doctor.ankiaddon` inside.

## How to use it

1. Open **Tools → Card Doctor…**
2. Enter which cards to check. Any browser search works. The default is `-is:suspended -is:new`, meaning every card you are currently studying.
3. Press **Scan**. Your cards aren't changed; only a short summary of the scan is saved, for the Progress tab.
4. **Worst cards** tab: your cards ranked by pain score. Click a card to see why it scored high and how to fix it.
5. **Look-alike cards** tab: duplicates, and confusable pairs (same question, different answer). Select pairs and press **Keep apart** so they're never reviewed on the same day (see below).
6. **Suggest a fix (AI)…** asks Claude how to fix the selected card's note, then shows the change (see below).
7. **Open in Browser** opens the selected cards so you can edit them. **Tag for fixing** adds `CardDoctor::fix` to their notes so you can work through them later, including on your phone. When you've edited one yourself, select it and press **Mark as fixed** so its progress is tracked.
8. **Progress** tab: whether the cards you fixed actually got easier (see below).

![Look-alike cards tab](docs/look-alike-cards.png)

### Keep confusable cards apart

Cards that look alike but have different answers (drug of choice in *children* vs in *adults*) interfere with each other. If you see one, then the other a minute later, you start answering from the wrong one. Once you link them, answering one moves the others to another day, like Anki already does for siblings.

- **Link them:** select pairs on the **Look-alike cards** tab and press **Keep apart**. Or, in the Browser, select any notes, right-click and choose **Card Doctor → Keep selected notes apart**. This also works for confusable cards that Card Doctor didn't detect.
- **What happens:** after you answer a card, any linked card that is still due today (new or review) is buried until tomorrow. Cards in the middle of their learning steps are left alone. A short message tells you when this happens.
- **Undo:** the bury is part of the same undo step as your answer, so one Undo brings back both.
- **Where it's stored:** links are tags (`CardDoctor::apart::<id>`), so they sync and show in the Browser. Picking A+B and then B+C puts all three in one group.
- **On phones:** AnkiMobile and AnkiDroid can't run add-ons, so the burying only happens when you review on your computer. The links are kept and work again next time you review there.
- **Undo a link:** **Stop keeping apart** on the Look-alike tab, or the same item in the Browser's right-click menu. The link is also dropped from the Progress tab. If that leaves one note alone in a group, it's taken out too.
- **Pause it:** set `keep_apart_enabled` to `false` in the add-on's config.

### Progress: did the fixes work?

![Progress tab](docs/progress.png)

Every fix is recorded with its date: an applied AI suggestion, a keep-apart link, or **Mark as fixed** after you edit a card yourself. Each scan then compares each fixed card's reviews **before** the fix with its reviews **since**:

- **Again**: the share of reviews where you pressed Again.
- **Seconds per review**: how long each review took.
- **Result**: *easier* if the Again rate fell by 10 points or more, or reviews got at least 20% faster without more Agains. *Harder* if the Again rate rose by 10 points or more. Otherwise *about the same*. It waits for 3 reviews on each side before judging.

For a split, the original note's reviews are compared with all the new notes' reviews together. The summary also estimates the review time saved so far: for each judged fix, (old seconds per review − new seconds per review) × reviews since.

At the bottom, each scan of the same search is listed with its count of problem cards (pain 30+) and severe ones (60+), so you can see the trend.

This is a rough guide, not a controlled experiment. Cards also get easier as you learn them, so some improvement would have happened anyway.

**Where it's stored:** each fix is a dated tag on the notes it touched, such as `CardDoctor::fixed::rewrite::20261212-153000` (splits also put `CardDoctor::from-split::<date>` on the new notes). Tags sync, so progress works on any computer, and undoing a fix removes its tag. Scan summaries (the last 30) are kept in the collection's settings, a few kilobytes at most.

### Suggest a fix (AI)

![Suggest a fix window](docs/suggest-fix.png)

Select a card and press **Suggest a fix (AI)…**. The first time, Card Doctor asks how to reach Claude:

![AI settings](docs/ai-settings.png)

- **Copy and paste with Claude.ai** (the default; free account, no API key). Card Doctor shows a prompt. Press **Copy prompt**, paste it into a new chat at [claude.ai](https://claude.ai), copy Claude's whole reply, paste it back, and press **Read reply**. The reply can contain extra text around the code block; Card Doctor finds the part it needs. If the reply is cut off or unusable, it tells you what to do.
- **Anthropic API key** (one click, billed per use, from [console.anthropic.com](https://console.anthropic.com/settings/keys)). Card Doctor asks Claude directly.

![Copy and paste mode](docs/chat-mode.png)

Either way, Claude reads the note, its problems and your review history, and suggests one of three things:

- **Keep**: the card is fine, or it can't be improved without more information.
- **Rewrite**: the note is edited in place, so its cards keep their review history. It's tagged `CardDoctor::fixed::rewrite::<date>`. For cloze notes this is often renumbering the blanks (`c1, c1, c1` → `c1, c2, c3`), which adds new cards that start as new.
- **Split**: the note becomes two or more new notes in the same deck. The original is suspended and tagged `CardDoctor::fixed::split::<date>`, not deleted.

You see a before/after view (removed words in red, added in green), can change anything in **Edit before applying**, and then press **Apply**, **Try again** (**Paste another reply** in copy-and-paste mode) or **Cancel**. Claude is told to use only facts already on the card. Card Doctor can't check that automatically, so look over the green parts for anything new before applying.

![A suggestion, ready to apply](docs/chat-mode-result.png)

**Apply** is one step in Anki's undo history (Edit → Undo). For a leech you can also give the card a fresh start: remove the leech tag and unsuspend it.

**What is shared, and what it costs:** only the note you ask about (its fields, note type name, deck name, review statistics and the problems found), and only when you ask. In copy-and-paste mode you share it yourself by pasting the prompt into claude.ai, and it's covered by your Claude.ai plan, including the free one. In API mode it's sent to Anthropic's API and billed to your Anthropic account; one suggestion typically costs a few cents with the default model (Claude Opus 5.5 at medium effort). The key is saved in the add-on's settings on your computer and is not synced to AnkiWeb.

## How it works

```
your collection ──► collect ──► rules + scoring ──► look-alike search ──► ranked report ──► window
                  (bulk SQL)    (engine/heuristics,   (engine/similarity)
                                 engine/scoring)
```

### 1. Collect (`addon/engine/collect.py`)
Reads cards, notes and the review log with a few bulk SQL queries, so a 50,000-card collection loads in seconds. For each card it records:
- the question and answer as plain text, read from the card's own template (see below). For cloze cards it rebuilds what you actually see: `[...] is the capital of Burkina Faso` → `Ouagadougou`.
- review history: number of graded reviews, how many were **Again**, total time spent, lapses, and the leech tag.
- FSRS difficulty and stability, if you use FSRS (read from the card's stored memory state).

Image occlusion cards are skipped, since there's no text to judge.

**Reading templates** (`addon/engine/templates.py`): each card type has a front and a back template, such as `{{Word}}` on the front and `{{FrontSide}}<hr id=answer>{{Reading}}<br>{{Meaning}}<br>{{Example Sentence}}` on the back. Card Doctor reads them to work out:
- **Question**: the fields on the front.
- **Answer**: fields that first appear on the back, plus `{{type:Field}}` fields (the answer you type, even though the box is on the front).
- **Background**: back fields whose names mean background rather than answer (Extra, Back Extra, Notes, Source, Example, Explanation, Mnemonic and similar; add your own with `extra_field_names`). They don't count toward a "long answer".
- **Cloze field**: whichever field the template wraps in `{{cloze:...}}`, even if it isn't the first.

Conditional sections (`{{#Field}}…{{/Field}}`), filters (`text:`, `furigana:`, `tts …:`) and `{{hint:Field}}` are understood. Built-in names like `{{Tags}}` and `{{Deck}}` are ignored. Each card's details show what was read, for example "front shows Word; it asks for Reading, Meaning". This is checked in the tests against Anki's own rendering of each card.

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

Cards with fewer than 4 reviews are scored on wording only, so new cards aren't punished for having no history. After you fix a card, only reviews since the fix count, so its old failures don't keep it on the list.

The **Worst cards** tab lists only cards where at least one problem was found.

### 5. Find look-alike cards (`addon/engine/similarity.py`)
Compares cards from different notes. Siblings, and notes made by splitting one note, are expected to look alike and are skipped.
- **duplicate**: answers 85%+ the same and questions 70%+ the same, such as "Antidote for acetaminophen overdose?" and "Antidote for paracetamol (acetaminophen) overdose?". You're reviewing one fact twice.
- **confusable**: questions 60%+ the same but answers mostly different, e.g. "drug of choice for absence seizures in *children*" vs "in *adults*". These interfere with each other in memory.

Comparing every card with every other card would be too slow, so cards are first grouped by the less common words they share, and only cards within a group are compared. 50,000 cards take about 5 seconds.

### 6. Show (`addon/ui.py`)
A Qt window inside Anki. Scanning runs in the background so Anki stays responsive.

### 7. Suggest a fix (`addon/engine/rewrite.py`, `addon/engine/claude.py`, `addon/apply.py`)
1. **Snapshot** the note's fields exactly as they are now.
2. **Ask Claude** (through the API, or through a prompt you paste into claude.ai) with a fixed set of card-writing rules (one fact per card, minimal answers, and no new facts: it may only rework what is already on the card) and a strict JSON format, so the answer always has the same shape: a diagnosis, an action (keep, rewrite or split), the new notes, and an explanation. A chat can't be held to a format, so in copy-and-paste mode the prompt spells it out, and `extract_json` finds the JSON in whatever comes back (code block, bare, or with text around it). If a safety check declines the request, the API retries it on a fallback model automatically.
3. **Check the answer** before showing it. It must use only real field names, can't leave the card's front (or cloze) field empty, must keep cloze deletions in the cloze field, and gets a warning if it drops an image or sound. Claude is also told which fields the card shows on the front, which it asks for, and which are background.
4. **Show** a word-level before/after view and an editable copy. Your edits are checked again before applying.
5. **Apply** as one undoable step. If the note was edited meanwhile, it refuses rather than overwrite your edit. Fixes leave dated `CardDoctor::fixed::` tags so the Progress tab can measure them.

### 8. Keep apart (`addon/engine/apart.py`, `addon/keep_apart.py`, `addon/hooks.py`)
After Anki saves an answer, `hooks.py` gets the card, and `keep_apart.py` searches for cards on other notes that share one of its `CardDoctor::apart::` tags and are new or due for review today. It buries them as scheduler-buried (the same kind as sibling burying, cleared automatically the next day), then merges that bury into the answer's undo step.

### 9. Progress (`addon/engine/progress.py`, `addon/progress_store.py`, `addon/progress_ui.py`)
On each scan, `progress_store.py` finds notes with `CardDoctor::fixed::` or `CardDoctor::from-split::` tags. Notes fixed in the same action share a timestamp, so they're grouped into one fix. It then reads their graded reviews from the review log, and `progress.py` splits them at the fix time and judges each fix. The scan's summary is appended to the scan history in the collection settings.

The add-on calls the HTTP API with Python's standard library rather than Anthropic's SDK, because Anki add-ons ship as a plain zip without an installer and the SDK needs compiled packages that differ per operating system.

## Settings
**Tools → Add-ons → Card Doctor → Config.** Every threshold above can be changed; see [`addon/config.md`](addon/config.md).

## Known limits in v0.7
- Templates that build the question with JavaScript, or hide fields with CSS, may be read wrongly, since Card Doctor reads which fields a template uses rather than running it.
- Look-alike detection compares words, not meaning, so "heart attack" and "myocardial infarction" are not matched yet.
- AI suggestions work one card at a time. There's no batch mode yet.
- Keeping cards apart only takes effect when you review in Anki on a computer (see above).

## Roadmap
Each step is meant to be one round of work:
1. ~~**Rewrite suggestions**~~ (done in v0.2).
2. **Meaning-based matching** (on hold): catch duplicates and confusables that use different words. Options considered: Claude judging shortlisted pairs (costs per scan, can miss pairs that share no words), or a local model (free per scan, but a large download Anki can't install for you).
3. ~~**Keep confusable pairs apart**~~ (done in v0.3).
4. ~~**Read the real card templates**~~ (done in v0.5).
5. ~~**Progress tracking**~~ (done in v0.4).

## Development

```bash
pip install pytest anki   # anki is optional; without it the real-collection test is skipped
pytest -q
python scripts/build.py   # writes dist/card_doctor.ankiaddon
```

To test inside the real Anki app (offscreen, no display needed), install `pip install "aqt[qt6]"` plus Qt's system libraries (see `.github/workflows/tests.yml`), then:

```bash
python scripts/run_e2e.py
```

It starts Anki with Card Doctor installed, reviews linked cards through Anki's own reviewer, undoes, opens the Card Doctor window, runs a scan, checks the Progress tab, and prints PASS or FAIL for each check.

The screenshots in this README are taken the same way, inside real Anki with a mock deck (pharmacology cards plus a Japanese vocab note type, with about 90 days of made-up review history and a few past fixes). To remake them after changing the window:

```bash
python scripts/make_screenshots.py
```

The mock deck is in `scripts/screenshots/driver/mock_deck.py`. The two AI suggestions shown are canned replies, so no API key is needed. The screenshots are taken at 2× by default; `--scale 1` gives smaller files.

To try the add-on by hand with the same cards, write the mock deck to a file and import it into a **new, throwaway profile** (File → Switch Profile → Add), not your own:

```bash
python scripts/make_mock_apkg.py   # writes dist/card_doctor_mock.apkg
```

It includes the review history, so the cards appear under the default search.

Install the built file in Anki with **Tools → Add-ons → Install from file…**. Or, while developing, symlink the `addon/` folder into Anki's `addons21` folder.

Layout:
- `addon/engine/`: the analysis. Plain Python, no Anki imports, fully tested.
- `addon/ui.py`, `addon/__init__.py`: the Anki window and menu item.
- `addon/rewrite_ui.py`: the Suggest a fix window and AI settings.
- `addon/apply.py`: writes an accepted fix into the collection, as one undoable step.
- `addon/keep_apart.py`, `addon/hooks.py`: links look-alike notes and buries them after a review; menu, reviewer and Browser hooks.
- `addon/progress_store.py`, `addon/progress_ui.py`: fix history, before/after measurement and the Progress tab.
- `tests/`: unit tests, tests against a real Anki collection, and `tests/e2e/`, an add-on that drives a real Anki window.

Requires Anki 23.10 or newer.
