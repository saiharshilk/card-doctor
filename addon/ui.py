"""The Card Doctor window inside Anki."""

from __future__ import annotations

import html
from datetime import datetime

import aqt
from aqt import mw
from aqt.operations import CollectionOp, QueryOp
from aqt.operations.tag import add_tags_to_notes
from aqt.qt import (
    QAbstractItemView,
    QColor,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    Qt,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import tooltip

from .engine import Diagnosis, Report, analyze, collect_cards
from .engine.apart import kept_apart
from .keep_apart import link_op, unlink_notes
from .engine.progress import scan_entry, scans_for
from .engine.templates import DEFAULT_EXTRA_NAMES
from .engine.text import strip_html, without_cloze_markup
from .progress_store import load_scans, mark_fixed_op, measure_fixes, save_scan
from .progress_ui import ProgressPanel
from .rewrite_ui import AISettingsDialog, suggest_fix

FIX_TAG = "CardDoctor::fix"
ADDON = __name__.split(".")[0]


def _config() -> dict:
    return mw.addonManager.getConfig(ADDON) or {}


def _fixed_date(stamp: str) -> str:
    return f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"


def _preview(text: str, limit: int = 90) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= limit else one_line[: limit - 1] + "…"


class NumberItem(QTableWidgetItem):
    """A table cell that sorts by number instead of by text."""

    def __init__(self, value: float, shown: str) -> None:
        super().__init__(shown)
        self.value = value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, NumberItem):
            return self.value < other.value
        return super().__lt__(other)


class CardDoctorDialog(QDialog):
    CARD_COLUMNS = ["Pain", "Minutes spent", "Again %", "Deck", "Question", "Problems"]
    PAIR_COLUMNS = ["Kind", "Kept apart", "Question A", "Question B", "Answer A", "Answer B"]

    def __init__(self) -> None:
        super().__init__(mw)
        self.setWindowTitle("Card Doctor")
        self.resize(1100, 700)
        self.report: Report | None = None
        self.shown: list[Diagnosis] = []
        self.by_id: dict[int, Diagnosis] = {}
        self._build()

    # Layout

    def _build(self) -> None:
        cfg = _config()
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Cards to check:"))
        self.search = QLineEdit(cfg.get("default_search", "-is:suspended -is:new"))
        self.search.setToolTip("Any Anki browser search, for example deck:Biology")
        self.search.returnPressed.connect(self.scan)
        top.addWidget(self.search, 1)
        self.scan_button = QPushButton("Scan")
        self.scan_button.clicked.connect(self.scan)
        top.addWidget(self.scan_button)
        layout.addLayout(top)

        self.status = QLabel("Press Scan to check your cards. Nothing is changed until you choose to.")
        layout.addWidget(self.status)

        self.tabs = QTabWidget()
        self.cards_table = self._table(self.CARD_COLUMNS)
        self.cards_table.itemSelectionChanged.connect(self._show_details)
        self.cards_table.doubleClicked.connect(self.open_in_browser)
        self.pairs_table = self._table(self.PAIR_COLUMNS)
        self.pairs_table.itemSelectionChanged.connect(self._show_details)
        self.pairs_table.doubleClicked.connect(self.open_in_browser)
        self.tabs.addTab(self.cards_table, "Worst cards")
        pairs_page = QWidget()
        pairs_layout = QVBoxLayout(pairs_page)
        pairs_layout.setContentsMargins(0, 4, 0, 0)
        pairs_bar = QHBoxLayout()
        apart_help = QLabel(
            "Confusable cards interfere with each other. Keep them apart and, after you "
            "answer one, the other waits until another day."
        )
        apart_help.setWordWrap(True)
        pairs_bar.addWidget(apart_help, 1)
        keep_apart_button = QPushButton("Keep apart")
        keep_apart_button.clicked.connect(self.keep_apart)
        stop_apart_button = QPushButton("Stop keeping apart")
        stop_apart_button.clicked.connect(self.stop_keeping_apart)
        pairs_bar.addWidget(keep_apart_button)
        pairs_bar.addWidget(stop_apart_button)
        pairs_layout.addLayout(pairs_bar)
        pairs_layout.addWidget(self.pairs_table)
        self.pairs_page = pairs_page
        self.tabs.addTab(pairs_page, "Look-alike cards")
        self.progress = ProgressPanel()
        self.tabs.addTab(self.progress, "Progress")
        self.tabs.currentChanged.connect(self._show_details)

        self.details = QTextBrowser()
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.tabs)
        splitter.addWidget(self.details)
        splitter.setSizes([480, 200])
        layout.addWidget(splitter, 1)

        buttons = QHBoxLayout()
        open_button = QPushButton("Open in Browser")
        open_button.clicked.connect(self.open_in_browser)
        tag_button = QPushButton(f"Tag for fixing ({FIX_TAG})")
        tag_button.clicked.connect(self.tag_selected)
        fix_button = QPushButton("Suggest a fix (AI)…")
        fix_button.setToolTip("Ask Claude to rewrite or split the selected card's note")
        fix_button.clicked.connect(self.suggest_fix)
        settings_button = QPushButton("AI settings…")
        settings_button.clicked.connect(lambda: AISettingsDialog(self).exec())
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.close)
        buttons.addWidget(fix_button)
        buttons.addWidget(open_button)
        buttons.addWidget(tag_button)
        fixed_button = QPushButton("Mark as fixed")
        fixed_button.setToolTip(
            "Record that you fixed the selected cards yourself, so the Progress tab tracks them"
        )
        fixed_button.clicked.connect(self.mark_fixed)
        buttons.addWidget(fixed_button)
        buttons.addStretch(1)
        buttons.addWidget(settings_button)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    def _table(self, columns: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        return table

    # Scanning

    def scan(self) -> None:
        search = self.search.text().strip()
        cfg = _config()
        self.scan_button.setEnabled(False)
        self.status.setText("Scanning…")

        def work(col):
            extra_names = list(DEFAULT_EXTRA_NAMES) + list(cfg.get("extra_field_names") or [])
            report = analyze(collect_cards(col, search, extra_names), cfg.get("thresholds"))
            results = measure_fixes(col)
            nids = {n for r in results for n in r.event.note_ids}
            previews = {}
            if nids:
                id_list = ",".join(map(str, nids))
                for nid, flds in col.db.all(f"select id, flds from notes where id in ({id_list})"):
                    previews[nid] = _preview(
                        strip_html(without_cloze_markup(flds.split("\x1f")[0])), 70
                    )
            return report, results, previews

        def done(out) -> None:
            report, results, previews = out
            self.scan_button.setEnabled(True)
            self._fill(report)
            entry = scan_entry(datetime.now(), search, (d.pain for d in report.diagnoses))
            earlier = scans_for(load_scans(mw.col), search)
            save_scan(mw.col, entry)
            self.progress.set_data(results, previews, earlier, entry)
            self.tabs.setTabText(2, f"Progress ({len(results)})" if results else "Progress")

        def failed(err: Exception) -> None:
            self.scan_button.setEnabled(True)
            self.status.setText(f"Scan failed: {err}")

        QueryOp(parent=self, op=work, success=done).failure(failed).with_progress(
            "Card Doctor is checking your cards…"
        ).run_in_background()

    def _fill(self, report: Report) -> None:
        self.report = report
        limit = int(_config().get("show_top", 200))
        # Only cards with at least one problem found; the rest are fine.
        self.shown = [d for d in report.diagnoses if d.findings][:limit]
        self.by_id = {d.card.card_id: d for d in report.diagnoses}

        table = self.cards_table
        table.setSortingEnabled(False)
        table.setRowCount(len(self.shown))
        for row, d in enumerate(self.shown):
            c = d.card
            cells = [
                NumberItem(d.pain, f"{d.pain:.0f}"),
                NumberItem(c.total_minutes, f"{c.total_minutes:.1f}"),
                NumberItem(c.again_rate, f"{c.again_rate:.0%}" if c.review_count else "–"),
                QTableWidgetItem(c.deck),
                QTableWidgetItem(_preview(c.question)),
                QTableWidgetItem(", ".join(f.code for f in d.findings)),
            ]
            cells[0].setData(Qt.ItemDataRole.UserRole, c.card_id)
            for col, item in enumerate(cells):
                table.setItem(row, col, item)
        table.setSortingEnabled(True)
        table.resizeColumnsToContents()

        pairs = report.pairs[:limit]
        ptable = self.pairs_table
        ptable.setSortingEnabled(False)
        ptable.setRowCount(len(pairs))
        for row, p in enumerate(pairs):
            a, b = self.by_id.get(p.card_id), self.by_id.get(p.other_id)
            if not a or not b:
                continue
            kind = QTableWidgetItem(p.kind)
            kind.setData(Qt.ItemDataRole.UserRole, (p.card_id, p.other_id))
            for col, item in enumerate(
                [
                    kind,
                    QTableWidgetItem("✓" if kept_apart(a.card.tags, b.card.tags) else ""),
                    QTableWidgetItem(_preview(a.card.question, 60)),
                    QTableWidgetItem(_preview(b.card.question, 60)),
                    QTableWidgetItem(_preview(a.card.answer, 40)),
                    QTableWidgetItem(_preview(b.card.answer, 40)),
                ]
            ):
                ptable.setItem(row, col, item)
        ptable.setSortingEnabled(True)
        ptable.resizeColumnsToContents()

        dupes = sum(p.kind == "duplicate" for p in report.pairs)
        confusable = len(report.pairs) - dupes
        self.status.setText(
            f"Checked {report.cards_scanned} cards. Showing the {len(self.shown)} with problems, "
            f"worst first. Found {dupes} duplicate and {confusable} confusable pairs."
        )
        self.tabs.setTabText(1, f"Look-alike cards ({len(report.pairs)})")
        if self.shown:
            table.selectRow(0)

    # Selection and actions

    def _selected_card_ids(self) -> list[int]:
        if self.tabs.currentWidget() is self.pairs_page:
            ids: list[int] = []
            for row in {i.row() for i in self.pairs_table.selectedIndexes()}:
                item = self.pairs_table.item(row, 0)
                if item:
                    ids.extend(item.data(Qt.ItemDataRole.UserRole))
            return ids
        rows = {i.row() for i in self.cards_table.selectedIndexes()}
        ids = []
        for row in sorted(rows):
            item = self.cards_table.item(row, 0)
            if item:
                ids.append(int(item.data(Qt.ItemDataRole.UserRole)))
        return ids

    def _show_details(self, *_args) -> None:
        # The Progress tab has no per-card details; give it the space.
        self.details.setVisible(self.tabs.currentWidget() is not self.progress)
        ids = self._selected_card_ids()
        if not ids or ids[0] not in self.by_id:
            self.details.clear()
            return
        if self.tabs.currentWidget() is self.pairs_page and len(ids) >= 2:
            self.details.setHtml(self._pair_html(ids[0], ids[1]))
            return
        d = self.by_id[ids[0]]
        c = d.card
        esc = html.escape
        parts = [
            f"<b>Pain {d.pain:.0f}</b> (history {d.behavior_score:.0%}, wording {d.content_score:.0%}) · "
            + (f"since you fixed it on {_fixed_date(c.fixed_on)}: " if c.fixed_on else "")
            + f"{c.review_count} reviews, {c.lapses} lapses, {c.avg_seconds:.0f}s per review"
            + (f", FSRS difficulty {c.difficulty:.1f}" if c.difficulty is not None else ""),
            f"<p><b>Question:</b> {esc(c.question)}<br><b>Answer:</b> {esc(c.answer)}"
            + (
                f"<br><span style='color:#777'>Read from the card's template: front shows "
                f"{esc(', '.join(c.question_fields) or 'nothing')}; it asks for "
                f"{esc(', '.join(c.answer_fields) or ('the cloze' if c.is_cloze else 'nothing'))}"
                f"{' (typed)' if c.typed_answer else ''}.</span>"
                if c.question_fields or c.answer_fields
                else ""
            )
            + "</p>",
        ]
        if d.findings:
            items = "".join(
                f"<li><b>{esc(f.message)}</b> {esc(f.advice)}</li>" for f in d.findings
            )
            parts.append(f"<ul>{items}</ul>")
        for p in d.similar:
            other_id = p.other_id if p.card_id == c.card_id else p.card_id
            other = self.by_id.get(other_id)
            if other:
                parts.append(
                    f"<p>Looks like another card ({p.kind}): {esc(_preview(other.card.question))} "
                    f"→ {esc(_preview(other.card.answer, 50))}</p>"
                )
        self.details.setHtml("".join(parts))

    # Keeping look-alike cards apart

    def _selected_pair_rows(self) -> list[tuple[int, int, int]]:
        """(row, note id A, note id B) for each selected look-alike pair."""
        out = []
        for row in sorted({i.row() for i in self.pairs_table.selectedIndexes()}):
            item = self.pairs_table.item(row, 0)
            if not item:
                continue
            a_id, b_id = item.data(Qt.ItemDataRole.UserRole)
            if a_id in self.by_id and b_id in self.by_id:
                out.append((row, self.by_id[a_id].card.note_id, self.by_id[b_id].card.note_id))
        return out

    def _refresh_apart_column(self) -> None:
        """Re-read tags for the listed pairs after linking or unlinking."""
        col = mw.col
        for row in range(self.pairs_table.rowCount()):
            item = self.pairs_table.item(row, 0)
            if not item:
                continue
            ids = item.data(Qt.ItemDataRole.UserRole)
            notes = [self.by_id[i].card for i in ids if i in self.by_id]
            if len(notes) != 2:
                continue
            for card in notes:
                card.tags = col.get_note(card.note_id).tags
            self.pairs_table.item(row, 1).setText(
                "✓" if kept_apart(notes[0].tags, notes[1].tags) else ""
            )
        self._show_details()

    def keep_apart(self) -> None:
        pairs = self._selected_pair_rows()
        if not pairs:
            tooltip("Select one or more look-alike pairs first.", parent=self)
            return

        def op(col):
            changes = None
            for _row, a, b in pairs:
                changes = link_op(col, [a, b])
            return changes

        CollectionOp(self, op).success(
            lambda _: (self._refresh_apart_column(),
                       tooltip(f"Keeping {len(pairs)} pair(s) apart.", parent=self))
        ).run_in_background()

    def stop_keeping_apart(self) -> None:
        note_ids = sorted({n for _row, a, b in self._selected_pair_rows() for n in (a, b)})
        if not note_ids:
            tooltip("Select one or more look-alike pairs first.", parent=self)
            return
        if not any(
            kept_apart(self.by_id[i].card.tags, self.by_id[j].card.tags)
            for i, j in (self.pairs_table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                         for r, _a, _b in self._selected_pair_rows())
        ):
            tooltip("Those pairs aren't being kept apart.", parent=self)
            return
        CollectionOp(self, lambda col: unlink_notes(col, note_ids)).success(
            lambda _: self._refresh_apart_column()
        ).run_in_background()

    def _pair_html(self, a_id: int, b_id: int) -> str:
        esc = html.escape
        a, b = self.by_id.get(a_id), self.by_id.get(b_id)
        if not a or not b:
            return ""
        pair = next((p for p in a.similar if b_id in (p.card_id, p.other_id)), None)
        if kept_apart(a.card.tags, b.card.tags):
            advice = (
                "These cards are being kept apart: after you answer one, the other "
                "waits until another day. "
            )
        else:
            advice = ""
        if pair and pair.kind == "duplicate":
            advice += (
                "These two cards test the same fact. Keep the better one and suspend "
                "or delete the other, so you stop reviewing it twice."
            )
        else:
            advice += (
                "These prompts are almost the same but the answers differ, so you will "
                "mix them up. Make the difference stand out in each question (bold the "
                "word that differs), or merge them into one card that contrasts both."
            )
        rows = "".join(
            f"<tr><td><b>{label}</b></td><td>{esc(d.card.question)}</td>"
            f"<td>→ {esc(d.card.answer)}</td><td>{esc(d.card.deck)}</td></tr>"
            for label, d in (("A", a), ("B", b))
        )
        return f"<p>{advice}</p><table cellpadding='4'>{rows}</table>"

    def open_in_browser(self, *_args) -> None:
        ids = self._selected_card_ids()
        if not ids:
            tooltip("Select one or more cards first.", parent=self)
            return
        search = "cid:" + ",".join(str(i) for i in ids)
        aqt.dialogs.open("Browser", mw, search=(search,))

    def suggest_fix(self) -> None:
        ids = self._selected_card_ids()
        if not ids:
            tooltip("Select a card first.", parent=self)
            return
        card_id = ids[0]
        suggest_fix(self, card_id, self.by_id.get(card_id), lambda: self._mark_fixed(card_id))

    def _mark_fixed(self, card_id: int) -> None:
        """Grey out a fixed card's row until the next scan."""
        table = self.cards_table
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == card_id:
                for col in range(table.columnCount()):
                    cell = table.item(row, col)
                    if cell:
                        cell.setForeground(QColor("#888"))
                table.item(row, 5).setText("✓ fixed (scan again to re-check)")
                break

    def mark_fixed(self) -> None:
        ids = self._selected_card_ids()
        note_ids = sorted({self.by_id[i].card.note_id for i in ids if i in self.by_id})
        if not note_ids:
            tooltip("Select the cards you fixed first.", parent=self)
            return

        def done(_changes) -> None:
            for cid in ids:
                self._mark_fixed(cid)
            tooltip(
                f"Recorded {len(note_ids)} fix{'es' if len(note_ids) > 1 else ''}. "
                "Scan again later to see the effect.",
                parent=self,
            )

        CollectionOp(self, lambda col: mark_fixed_op(col, note_ids)).success(done).run_in_background()

    def tag_selected(self) -> None:
        ids = self._selected_card_ids()
        note_ids = sorted({self.by_id[i].card.note_id for i in ids if i in self.by_id})
        if not note_ids:
            tooltip("Select one or more cards first.", parent=self)
            return
        add_tags_to_notes(
            parent=self, note_ids=note_ids, space_separated_tags=FIX_TAG
        ).run_in_background()


def open_dialog() -> None:
    dialog = CardDoctorDialog()
    dialog.show()
