"""Test-only add-on that drives a real Anki window. Run via scripts/run_e2e.py.

It creates cards, links two of them, reviews one through Anki's real
reviewer, undoes, opens Card Doctor, writes what happened to DRIVER_OUT
as JSON, and quits.
"""

import json
import os
import traceback

from aqt import gui_hooks, mw
from aqt.qt import QTimer

dialog = None

OUT = os.environ["DRIVER_OUT"]
log: dict = {"steps": {}}


def record(name, **data):
    log["steps"][name] = data
    with open(OUT, "w") as f:
        json.dump(log, f, indent=1)


def guarded(fn):
    def run():
        try:
            fn()
        except Exception:
            record("error", traceback=traceback.format_exc())
            mw.unloadProfileAndExit()

    return run


def queues():
    col = mw.col
    return {str(col.get_card(c).nid): col.get_card(c).queue for c in col.find_cards("deck:Neuro")}


@guarded
def start():
    from card_doctor.keep_apart import link_notes

    col = mw.col
    deck = col.decks.id("Neuro")
    for front, back in [
        ("Absence seizures in children: drug of choice?", "Ethosuximide"),
        ("Absence seizures in adults: drug of choice?", "Valproate"),
        ("Unrelated card", "x"),
        ("Describe the mechanism of action of aspirin",
         "Aspirin irreversibly acetylates cyclooxygenase (COX-1 and COX-2), which blocks the "
         "conversion of arachidonic acid to prostaglandins and thromboxane A2, so the "
         "antiplatelet effect lasts for the life of the platelet, about 7 to 10 days."),
    ]:
        note = col.new_note(col.models.by_name("Basic"))
        note["Front"], note["Back"] = front, back
        col.add_note(note, deck)
    kids, adults, other, _long = sorted(col.find_notes("deck:Neuro"))
    link_notes(col, [kids, adults])
    log["notes"] = {"kids": str(kids), "adults": str(adults), "other": str(other)}
    record("menu", items=[a.text() for a in mw.form.menuTools.actions()])
    col.decks.select(deck)
    mw.moveToState("review")
    QTimer.singleShot(3000, show_answer)


@guarded
def show_answer():
    record("first_card", note=str(mw.reviewer.card.nid))
    mw.reviewer._showAnswer()
    QTimer.singleShot(2000, answer)


@guarded
def answer():
    mw.reviewer._answerCard(3)
    QTimer.singleShot(3000, after_answer)


@guarded
def after_answer():
    card = mw.reviewer.card
    record(
        "after_answer",
        queues=queues(),
        next_card=str(card.nid) if card else None,
        undo_label=mw.col.undo_status().undo,
    )
    mw.undo()
    QTimer.singleShot(3000, after_undo)


@guarded
def after_undo():
    record("after_undo", queues=queues())
    from card_doctor.ui import CardDoctorDialog

    global dialog
    dialog = CardDoctorDialog()
    dialog.show()
    dialog.search.setText("deck:Neuro")
    dialog.scan()
    record("card_doctor_window", opened=True)
    QTimer.singleShot(4000, after_scan)


@guarded
def after_scan():
    panel = dialog.progress
    rows = [
        [panel.table.item(r, c).text() for c in range(panel.table.columnCount())]
        for r in range(panel.table.rowCount())
    ]
    dialog.tabs.setCurrentIndex(0)
    details = ""
    if dialog.cards_table.rowCount():
        dialog.cards_table.selectRow(0)
        details = dialog.details.toPlainText()
    record(
        "after_scan",
        details=details,
        listed=dialog.cards_table.rowCount(),
        status=dialog.status.text(),
        progress_rows=rows,
        progress_tab=dialog.tabs.tabText(2),
        saved_scans=mw.col.get_config("cardDoctorScans", []),
    )
    shots = os.environ.get("DRIVER_SHOTS")
    if shots:
        dialog.tabs.setCurrentIndex(2)
        dialog.grab().save(os.path.join(shots, "e2e-progress.png"))
    dialog.close()
    mw.unloadProfileAndExit()


gui_hooks.profile_did_open.append(lambda: QTimer.singleShot(2000, start))
