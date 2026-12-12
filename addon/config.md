**default_search**: which cards to check when the window opens. Any Anki browser search works, for example `deck:Biology -is:suspended`.

**show_top**: how many cards and look-alike pairs to list.

**thresholds**: change when a rule fires. Leave it empty to use the defaults. Example:

```json
"thresholds": {
  "long_answer_words": 15,
  "slow_seconds": 20,
  "high_difficulty": 8
}
```

Available keys and defaults: `long_answer_words` 25, `long_question_words` 60, `list_items` 4, `min_cloze_context_words` 3, `max_blanks_per_card` 2, `max_clozes_per_note` 8, `min_reviews` 4, `high_again_rate` 0.3, `slow_seconds` 25, `high_difficulty` 8.5, `duplicate_threshold` 0.85, `confusable_question_threshold` 0.6, `confusable_answer_max` 0.3, `max_group_size` 60.
