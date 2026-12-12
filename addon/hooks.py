"""Everything Card Doctor attaches to Anki: menu item, reviewer, browser."""

from __future__ import annotations

import traceback

from aqt import gui_hooks, mw
from aqt.operations import CollectionOp
from aqt.qt import QAction, QMenu
from aqt.utils import tooltip

from .keep_apart import bury_partners, link_op, unlink_notes

ADDON = __name__.split(".")[0]


def _config() -> dict:
    return mw.addonManager.getConfig(ADDON) or {}


def open_card_doctor() -> None:
    from .ui import open_dialog

    open_dialog()


def after_answer(reviewer, card, ease) -> None:
    """Bury look-alike partners of the card just answered."""
    if not _config().get("keep_apart_enabled", True):
        return
    try:
        buried = bury_partners(mw.col, card)
    except Exception:  # never let this add-on interrupt a review session
        traceback.print_exc()
        return
    if buried and _config().get("keep_apart_notify", True):
        n = len(buried)
        tooltip(f"Card Doctor: moved {n} look-alike card{'s' if n > 1 else ''} to another day.")


def browser_menu(browser, menu: QMenu) -> None:
    note_ids = list(browser.selected_notes())
    sub = menu.addMenu("Card Doctor")
    keep = sub.addAction("Keep selected notes apart")
    keep.setEnabled(len(note_ids) >= 2)
    keep.triggered.connect(
        lambda: CollectionOp(browser, lambda col: link_op(col, note_ids))
        .success(lambda _: tooltip(f"Keeping {len(note_ids)} notes apart.", parent=browser))
        .run_in_background()
    )
    stop = sub.addAction("Stop keeping apart")
    stop.setEnabled(bool(note_ids))

    def run_stop() -> None:
        def op(col):
            changes = unlink_notes(col, note_ids)
            if changes is None:
                raise ValueError("None of the selected notes are being kept apart.")
            return changes

        CollectionOp(browser, op).failure(
            lambda err: tooltip(str(err), parent=browser)
        ).run_in_background()

    stop.triggered.connect(run_stop)


def register() -> None:
    action = QAction("Card Doctor…", mw)
    action.triggered.connect(open_card_doctor)
    mw.form.menuTools.addAction(action)
    gui_hooks.reviewer_did_answer_card.append(after_answer)
    gui_hooks.browser_will_show_context_menu.append(browser_menu)
