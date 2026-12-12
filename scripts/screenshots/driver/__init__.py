"""Screenshot driver: runs inside real Anki, via scripts/make_screenshots.py.

Builds the mock deck, opens each Card Doctor window, saves a screenshot of
it to SHOTS_DIR, and quits. Nothing here is part of the add-on.
"""

import json
import os
import traceback
from datetime import datetime, timedelta

from aqt import gui_hooks, mw
from aqt.qt import QTimer

OUT = os.environ["SHOTS_DIR"]
LOG = os.path.join(OUT, "log.json")
log: dict = {"saved": []}
keep: dict = {}  # windows kept alive between steps
ids: dict = {}

API_REPLY = {
    "diagnosis": "All three signs sit behind the same blank (c1), so you must recall the whole "
                 "triad at once, and one slip fails the card.",
    "action": "rewrite",
    "notes": [{"fields": [
        {"name": "Text", "value": "{{c1::Hypotension}}, {{c2::jugular venous distension}} and "
                                  "{{c3::muffled heart sounds}} make up Beck's triad"},
        {"name": "Back Extra", "value": "Cardiac tamponade"},
    ]}],
    "explanation": "Numbering each sign separately makes three cards, each testing one sign "
                   "with the other two as context.",
}

CHAT_REPLY = """This card asks for a five-item list in one go, which is why it keeps failing.

```json
{
  "diagnosis": "The answer is a five-item list, so you have to recall every branch at once and one slip fails the card.",
  "action": "rewrite",
  "notes": [
    {"fields": [
      {"name": "Front", "value": "Name the 5 branches of the facial nerve"},
      {"name": "Back", "value": "1. temporal<br>2. zygomatic<br>3. buccal<br>4. marginal mandibular<br>5. cervical"}
    ]}
  ],
  "explanation": "Saying how many branches to name and numbering them lets you check off each one, so a missed branch is easy to spot. Splitting into five cards is the next step if it keeps failing."
}
```

If it still keeps failing after this, a split into five cards would be the next step."""


def save(widget, name):
    path = os.path.join(OUT, name)
    widget.grab().save(path)
    log["saved"].append(name)
    write_log()


def write_log():
    with open(LOG, "w") as f:
        json.dump(log, f, indent=1)


def step(fn, delay=1500):
    def run():
        try:
            fn()
        except Exception:
            log["error"] = traceback.format_exc()
            write_log()
            mw.unloadProfileAndExit()

    QTimer.singleShot(delay, run)


def find_row(table, column, text):
    for row in range(table.rowCount()):
        item = table.item(row, column)
        if item and text in item.text():
            return row
    raise LookupError(f"No row with {text!r}")


def start():
    from card_doctor.engine import analyze, collect_cards
    from card_doctor.engine.progress import scan_entry

    from .mock_deck import build

    ids.update(build(mw.col))
    # Two earlier scans of the same cards, so the trend has a history.
    search = "-is:suspended -is:new"
    pains = [d.pain for d in analyze(collect_cards(mw.col, search)).diagnoses]
    now = datetime.now()
    earlier = []
    for days, extra in ((35, 9), (17, 4)):
        e = scan_entry(now - timedelta(days=days), search, pains)
        e["p"] += extra
        e["s"] += extra // 3
        earlier.append(e)
    mw.col.set_config("cardDoctorScans", earlier)
    mw.addonManager.writeConfig(
        "card_doctor",
        dict(mw.addonManager.getConfig("card_doctor"), ai={"mode": "chat", "setup_done": True}),
    )
    mw.moveToState("deckBrowser")
    step(open_card_doctor)


def open_card_doctor():
    from card_doctor.ui import CardDoctorDialog

    d = CardDoctorDialog()
    keep["dialog"] = d
    d.resize(1180, 720)
    d.show()
    d.scan()
    step(worst_cards, 5000)


def worst_cards():
    d = keep["dialog"]
    d.cards_table.selectRow(find_row(d.cards_table, 4, "Beck's triad"))
    if "reviews" not in d.details.toPlainText():
        raise AssertionError("The details panel is empty for the selected card")
    save(d, "worst-cards.png")
    step(look_alike)


def look_alike():
    d = keep["dialog"]
    d.tabs.setCurrentIndex(1)
    d.pairs_table.selectRow(find_row(d.pairs_table, 2, "absence seizures in children"))
    step(lambda: (save(d, "look-alike-cards.png"), step(progress)), 800)


def progress():
    d = keep["dialog"]
    d.tabs.setCurrentIndex(2)
    d.progress.table.resizeColumnsToContents()
    step(lambda: (save(d, "progress.png"), step(settings)), 800)


def settings():
    from card_doctor.rewrite_ui import AISettingsDialog

    s = AISettingsDialog(keep["dialog"])
    keep["settings"] = s
    s.show()
    step(lambda: (save(s, "ai-settings.png"), s.reject(), step(chat_mode)), 800)


def chat_mode():
    from card_doctor.rewrite_ui import RewriteDialog

    d = keep["dialog"]
    cid = mw.col.find_cards(f"nid:{ids['List the branches of the facial nerve']}")[0]
    r = RewriteDialog(d, cid, d.by_id.get(cid))
    keep["chat"] = r
    r.resize(860, 720)
    r.show()
    step(lambda: (save(r, "chat-mode.png"), step(chat_result)), 1000)



def chat_result():
    r = keep["chat"]
    r.reply_box.setPlainText(CHAT_REPLY)
    r._read_reply()
    r.resize(860, 400)
    step(lambda: (save(r, "chat-mode-result.png"), r.reject(), step(api_mode)), 1000)


def api_mode():
    import card_doctor.rewrite_ui as rui

    # A canned reply stands in for the API, so no key or network is needed.
    rui.ask = lambda **kwargs: API_REPLY
    mw.addonManager.writeConfig(
        "card_doctor",
        dict(mw.addonManager.getConfig("card_doctor"),
             ai={"mode": "api", "api_key": "sk-demo", "setup_done": True}),
    )
    d = keep["dialog"]
    cid = mw.col.find_cards(f"nid:{ids[next(k for k in ids if 'Beck' in k)]} card:1")[0]
    r = rui.RewriteDialog(d, cid, d.by_id.get(cid))
    keep["api"] = r
    r.resize(860, 400)
    r.show()
    step(lambda: (save(r, "suggest-fix.png"), r.reject(), step(finish)), 3000)


def finish():
    log["done"] = True
    write_log()
    mw.unloadProfileAndExit()


gui_hooks.profile_did_open.append(lambda: step(start, 2000))
