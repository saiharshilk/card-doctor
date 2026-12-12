"""Card Doctor: find the flashcards that cost you the most, and see why.

Anki loads this file when it starts. The analysis code in engine/ never
imports Anki, so tests can import it without Anki installed.
"""

try:
    from aqt import mw
except ImportError:  # running outside Anki, e.g. under pytest
    mw = None

if mw is not None:
    from . import hooks

    hooks.register()
