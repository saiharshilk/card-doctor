"""The Progress tab: did the cards you fixed get easier?"""

from __future__ import annotations

from datetime import datetime

import aqt
from aqt import mw
from aqt.qt import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QSplitter,
    Qt,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .engine.progress import STAMP, FixResult, summarize

VERDICT_COLORS = {"easier": "#1a7f37", "harder": "#b00", "about the same": "#555"}


def _date(stamp: str) -> str:
    try:
        return datetime.strptime(stamp, STAMP).strftime("%Y-%m-%d")
    except ValueError:
        return stamp


def _arrow(before: str, after: str, has_after: bool) -> str:
    return f"{before} → {after}" if has_after else f"{before} → …"


class ProgressPanel(QWidget):
    COLUMNS = ["Fixed on", "What", "Note", "Again", "Seconds per review", "Reviews since", "Result"]

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        self.summary = QLabel("Press Scan to see how the cards you fixed are doing.")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.doubleClicked.connect(self.open_in_browser)

        self.scans = QLabel()
        self.scans.setWordWrap(True)
        self.scans.setAlignment(Qt.AlignmentFlag.AlignTop)

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.scans)
        split.setSizes([380, 90])
        layout.addWidget(split, 1)

    def set_data(
        self,
        results: list[FixResult],
        previews: dict[int, str],
        earlier_scans: list[dict],
        this_scan: dict,
    ) -> None:
        self._fill_table(results, previews)
        self._fill_summary(results)
        self._fill_scans(earlier_scans, this_scan)

    def _fill_summary(self, results: list[FixResult]) -> None:
        if not results:
            self.summary.setText(
                "No fixes recorded yet. Applying an AI suggestion, keeping cards apart, "
                "or pressing <b>Mark as fixed</b> after editing a card yourself records "
                "a fix, and this tab then compares its reviews before and after."
            )
            return
        s = summarize(results)
        parts = [f"<b>{s.fixes} fix{'es' if s.fixes != 1 else ''} recorded.</b>"]
        if s.measured:
            parts.append(
                f"Of the {s.measured} with enough reviews to judge: "
                f"<span style='color:{VERDICT_COLORS['easier']}'>{s.easier} got easier</span>, "
                f"{s.same} about the same, "
                + (
                    f"<span style='color:{VERDICT_COLORS['harder']}'>{s.harder} got harder</span>."
                    if s.harder
                    else "none got harder."
                )
            )
        if s.waiting:
            parts.append(
                f"{s.waiting} need{'s' if s.waiting == 1 else ''} a few more reviews "
                "before they can be judged."
            )
        if s.minutes_saved >= 0.5:
            parts.append(
                f"Fixed cards have taken about <b>{s.minutes_saved:.0f} minutes</b> less review "
                "time so far than they would have at their old pace."
            )
        parts.append(
            "<span style='color:#777'>This is a rough guide: cards also get easier with time, "
            "so compare with what you expected.</span>"
        )
        self.summary.setText(" ".join(parts))

    def _fill_table(self, results: list[FixResult], previews: dict[int, str]) -> None:
        t = self.table
        t.setSortingEnabled(False)
        t.setRowCount(len(results))
        for row, r in enumerate(results):
            ev, b, a = r.event, r.before, r.after
            has_after = a.reviews > 0
            note = previews.get(ev.note_ids[0], "(deleted note)") if ev.note_ids else ""
            if len(ev.note_ids) > 1:
                note += f"  (+{len(ev.note_ids) - 1} more)"
            if ev.new_note_ids:
                note += f"  → {len(ev.new_note_ids)} new notes"
            cells = [
                _date(ev.stamp),
                ev.label,
                note,
                _arrow(f"{b.again_rate:.0%}" if b.reviews else "–",
                       f"{a.again_rate:.0%}", has_after),
                _arrow(f"{b.avg_seconds:.0f}s" if b.reviews else "–",
                       f"{a.avg_seconds:.0f}s", has_after),
                str(a.reviews),
                {"too early": "too early to tell", "no history": "no earlier reviews"}.get(
                    r.verdict, r.verdict
                ),
            ]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 6 and r.verdict in VERDICT_COLORS:
                    item.setForeground(aqt.qt.QColor(VERDICT_COLORS[r.verdict]))
                t.setItem(row, col, item)
            t.item(row, 0).setData(Qt.ItemDataRole.UserRole, ev.note_ids + ev.new_note_ids)
        t.setSortingEnabled(True)
        t.resizeColumnsToContents()

    def _fill_scans(self, earlier: list[dict], now: dict) -> None:
        if not earlier:
            self.scans.setText(
                f"<b>This scan:</b> {now['p']} problem cards (pain 30+), {now['s']} severe "
                "(60+). Scan the same cards again later to see the trend."
            )
            return
        first = earlier[0]
        rows = "".join(
            f"<tr><td>{_date(h['t'])}</td><td align='right'>{h['p']}</td>"
            f"<td align='right'>{h['s']}</td><td align='right'>{h['n']}</td></tr>"
            for h in (earlier + [now])[-8:]
        )
        change = now["p"] - first["p"]
        trend = (
            f"{-change} fewer problem cards" if change < 0
            else f"{change} more problem cards" if change > 0
            else "the same number of problem cards"
        )
        self.scans.setText(
            f"<b>Same search over time:</b> {trend} than on {_date(first['t'])}."
            "<table cellpadding='3'><tr><th>Scan</th><th>Problem cards</th><th>Severe</th>"
            f"<th>Cards checked</th></tr>{rows}</table>"
        )

    def open_in_browser(self, *_args) -> None:
        rows = {i.row() for i in self.table.selectedIndexes()}
        nids = [n for r in rows for n in (self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) or [])]
        if nids:
            search = "nid:" + ",".join(str(n) for n in nids)
            aqt.dialogs.open("Browser", mw, search=(search,))
