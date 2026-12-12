**default_search**: which cards to check when the window opens. Any Anki browser search works, for example `deck:Biology -is:suspended`.

**show_top**: how many cards and look-alike pairs to list.

**keep_apart_enabled**: after you answer a card, move its keep-apart partners to another day. Default `true`. Turn off to pause this without removing any links.

**keep_apart_notify**: show a short message when a partner is moved. Default `true`.

**extra_field_names**: field names to treat as background rather than as the answer, on top of the built-in list (Extra, Back Extra, Notes, Source, Example, Explanation, Mnemonic and similar). Card Doctor reads each card's template to see which fields it shows on the front and back. Fields on the back that are only background (an example sentence, your notes) shouldn't count as part of the answer. Example: `["Why", "Etymology"]`.

**thresholds**: change when a rule fires. Leave it empty to use the defaults. Example:

```json
"thresholds": {
  "long_answer_words": 15,
  "slow_seconds": 20,
  "high_difficulty": 8
}
```

Available keys and defaults: `long_answer_words` 25, `long_question_words` 60, `list_items` 4, `min_cloze_context_words` 3, `max_blanks_per_card` 2, `max_clozes_per_note` 8, `min_reviews` 4, `high_again_rate` 0.3, `slow_seconds` 25, `high_difficulty` 8.5, `duplicate_threshold` 0.85 (answers), `duplicate_question_threshold` 0.7 (questions), `confusable_question_threshold` 0.6, `confusable_answer_max` 0.3, `max_group_size` 60.

**ai**: settings for "Suggest a fix (AI)". Easier to change from the **AI settings…** button in the Card Doctor window.
- `mode`: `chat` to copy and paste with claude.ai (no API key needed), or `api` to call the Anthropic API with a key. Defaults to `chat` unless a key is set.
- `api_key`: your Anthropic API key (console.anthropic.com). If empty, the `ANTHROPIC_API_KEY` environment variable is used. Stored only on this computer.
- `model`: the Claude model to use. Default `claude-opus-5-5`.
- `effort`: how hard the model thinks: `low`, `medium` (default), `high`, `xhigh` or `max`. Higher is slower and costs more.
