"""The "Suggest a fix" window: ask Claude, show the change, apply on request."""

from __future__ import annotations

import html
import os
from collections.abc import Callable

from aqt import mw
from aqt.operations import CollectionOp, QueryOp
from aqt.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import showWarning, tooltip

from .apply import NoteChangedError, apply_suggestion, snapshot_note
from .engine import Diagnosis
from .engine.claude import DEFAULT_EFFORT, DEFAULT_MODEL, ClaudeError, ask_json
from .engine.diff import word_diff
from .engine.text import cloze_numbers, strip_html
from .engine.rewrite import (
    SCHEMA,
    SYSTEM_PROMPT,
    NoteSnapshot,
    Suggestion,
    SuggestionError,
    build_user_message,
    parse_suggestion,
)

ADDON = __name__.split(".")[0]
EFFORTS = ["low", "medium", "high", "xhigh", "max"]

# Tests replace this to avoid real network calls.
ask = ask_json


def _config() -> dict:
    return mw.addonManager.getConfig(ADDON) or {}


def _ai_config() -> dict:
    ai = dict(_config().get("ai") or {})
    ai.setdefault("model", DEFAULT_MODEL)
    ai.setdefault("effort", DEFAULT_EFFORT)
    ai["api_key"] = ai.get("api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
    return ai


def _save_ai_config(ai: dict) -> None:
    cfg = _config()
    cfg["ai"] = ai
    mw.addonManager.writeConfig(ADDON, cfg)


class AISettingsDialog(QDialog):
    """API key, model and effort. Shown on first use and from the main window."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Card Doctor: AI settings")
        ai = dict(_config().get("ai") or {})
        layout = QVBoxLayout(self)

        intro = QLabel(
            "Card Doctor sends one note at a time to Claude, Anthropic's AI model, "
            "to suggest a fix. You need your own API key from "
            "<a href='https://console.anthropic.com/settings/keys'>console.anthropic.com</a>. "
            "Usage is billed to your Anthropic account; one suggestion typically costs "
            "a few cents.<br><br>"
            "Only the note you ask about is sent: its fields, note type, deck name, "
            "and review statistics. Nothing is sent until you press <b>Suggest a fix</b>."
        )
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.key = QLineEdit(ai.get("api_key", ""))
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText(
            "Uses the ANTHROPIC_API_KEY environment variable if left empty"
        )
        form.addRow("API key:", self.key)
        self.model = QLineEdit(ai.get("model", DEFAULT_MODEL))
        form.addRow("Model:", self.model)
        self.effort = QComboBox()
        self.effort.addItems(EFFORTS)
        self.effort.setCurrentText(ai.get("effort", DEFAULT_EFFORT))
        self.effort.setToolTip("Higher effort thinks longer: better on hard cards, slower and costlier.")
        form.addRow("Effort:", self.effort)
        layout.addLayout(form)

        note = QLabel(
            "The key is stored in this add-on's settings on this computer only. "
            "It is not synced to AnkiWeb."
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        ai = dict(_config().get("ai") or {})
        ai.update(
            api_key=self.key.text().strip(),
            model=self.model.text().strip() or DEFAULT_MODEL,
            effort=self.effort.currentText(),
            setup_done=True,
        )
        _save_ai_config(ai)
        self.accept()


def ensure_ai_ready(parent: QWidget) -> bool:
    """Show the settings dialog on first use, or when no key is available."""
    ai = _ai_config()
    if ai.get("setup_done") and ai["api_key"]:
        return True
    if AISettingsDialog(parent).exec() != QDialog.DialogCode.Accepted:
        return False
    return bool(_ai_config()["api_key"])


class NoteEditor(QWidget):
    """One proposed note: a before/after view plus editable fields."""

    def __init__(self, snapshot: NoteSnapshot, values: dict[str, str], is_rewrite: bool) -> None:
        super().__init__()
        self.snapshot = snapshot
        self.is_rewrite = is_rewrite
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.changes = QTextBrowser()
        edit_page = QWidget()
        form = QFormLayout(edit_page)
        self.edits: dict[str, QPlainTextEdit] = {}
        for name in snapshot.field_names:
            box = QPlainTextEdit(values.get(name, ""))
            box.setMinimumHeight(60)
            self.edits[name] = box
            form.addRow(f"{name}:", box)
        self.tabs.addTab(self.changes, "Changes")
        self.tabs.addTab(edit_page, "Edit before applying")
        self.tabs.currentChanged.connect(self.refresh)
        layout.addWidget(self.tabs)
        self.refresh()

    def values(self) -> dict[str, str]:
        return {name: box.toPlainText() for name, box in self.edits.items()}

    def refresh(self, *_args) -> None:
        original = self.snapshot.as_dict()
        rows = []
        for name, value in self.values().items():
            old = original.get(name, "") if self.is_rewrite else ""
            if self.is_rewrite and old == value:
                body = f"<span style='color:#777'>{html.escape(_plain(value)) or '(empty)'} · unchanged</span>"
            else:
                body = word_diff(old, value) or "<span style='color:#777'>(empty)</span>"
            rows.append(f"<tr><td valign='top'><b>{html.escape(name)}</b></td><td>{body}</td></tr>")
        self.changes.setHtml(f"<table cellpadding='5'>{''.join(rows)}</table>")


def _plain(value: str) -> str:
    return strip_html(value)


class RewriteDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        card_id: int,
        diagnosis: Diagnosis | None,
        on_applied: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Card Doctor: suggest a fix")
        self.resize(820, 640)
        self.card_id = card_id
        self.diagnosis = diagnosis
        self.on_applied = on_applied
        self.snapshot = snapshot_note(mw.col, card_id)
        self.suggestion: Suggestion | None = None
        self.editors: list[NoteEditor] = []
        self._build()
        self.request()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.warnings = QLabel()
        self.warnings.setWordWrap(True)
        self.warnings.setStyleSheet("color:#b00")
        self.warnings.hide()
        layout.addWidget(self.warnings)
        self.notes = QTabWidget()
        layout.addWidget(self.notes, 1)

        self.fresh_start = QCheckBox(
            "Give it a fresh start: remove the leech tag and unsuspend its cards"
        )
        self.fresh_start.setChecked(True)
        self.fresh_start.setVisible(
            any(t.lower() == "leech" for t in self.snapshot.tags)
        )
        layout.addWidget(self.fresh_start)

        buttons = QHBoxLayout()
        self.settings_button = QPushButton("AI settings…")
        self.settings_button.clicked.connect(lambda: AISettingsDialog(self).exec())
        self.retry_button = QPushButton("Try again")
        self.retry_button.clicked.connect(self.request)
        self.apply_button = QPushButton("Apply")
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self.apply)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.settings_button)
        buttons.addStretch(1)
        buttons.addWidget(self.retry_button)
        buttons.addWidget(cancel)
        buttons.addWidget(self.apply_button)
        layout.addLayout(buttons)

    # Asking Claude

    def _busy(self, busy: bool) -> None:
        self.retry_button.setEnabled(not busy)
        self.apply_button.setEnabled(not busy and bool(self.editors))

    def request(self) -> None:
        ai = _ai_config()
        self.status.setText(f"Asking Claude ({ai['model']}) how to fix this note…")
        self.warnings.hide()
        self._clear()
        self._busy(True)
        user = build_user_message(self.snapshot, self.diagnosis)

        def work() -> dict:
            return ask(
                api_key=ai["api_key"],
                system=SYSTEM_PROMPT,
                user=user,
                schema=SCHEMA,
                model=ai["model"],
                effort=ai["effort"],
            )

        QueryOp(parent=self, op=lambda _col: work(), success=self._show).failure(
            self._failed
        ).without_collection().run_in_background()

    def _failed(self, err: Exception) -> None:
        self._busy(False)
        message = str(err) if isinstance(err, (ClaudeError, SuggestionError)) else repr(err)
        self.status.setText(f"<b>Couldn't get a suggestion.</b> {html.escape(message)}")

    def _show(self, data: dict) -> None:
        try:
            suggestion = parse_suggestion(data, self.snapshot)
        except SuggestionError as err:
            self._failed(SuggestionError(f"Claude's suggestion didn't pass checks: {err} Try again."))
            return
        self.suggestion = suggestion
        what = {
            "keep": "Claude suggests keeping this note as it is.",
            "rewrite": "Claude suggests rewriting this note. Its cards keep their review history.",
            "split": (
                f"Claude suggests splitting this note into {len(suggestion.notes)} notes. "
                "The original is suspended and tagged, not deleted."
            ),
        }[suggestion.action]
        if suggestion.action == "rewrite" and self.snapshot.is_cloze:
            first = self.snapshot.field_names[0]
            added = cloze_numbers(suggestion.notes[0][first]) - cloze_numbers(self.snapshot.fields[0])
            if added:
                what += f" It adds {len(added)} new cloze card{'s' if len(added) > 1 else ''}, which start as new."
        self.status.setText(
            f"<b>Why it's hard:</b> {html.escape(suggestion.diagnosis)}<br>"
            f"<b>Suggestion:</b> {what} {html.escape(suggestion.explanation)}"
        )
        if suggestion.warnings:
            self.warnings.setText("⚠ " + " ".join(suggestion.warnings))
            self.warnings.show()
        self._clear()
        for i, values in enumerate(suggestion.notes, 1):
            editor = NoteEditor(self.snapshot, values, suggestion.action == "rewrite")
            self.editors.append(editor)
            label = "Rewritten note" if suggestion.action == "rewrite" else f"New note {i}"
            self.notes.addTab(editor, label)
        self.fresh_start.setEnabled(suggestion.action == "rewrite")
        self._busy(False)

    def _clear(self) -> None:
        self.editors = []
        while self.notes.count():
            self.notes.removeTab(0)

    # Applying

    def apply(self) -> None:
        if not self.suggestion or not self.editors:
            return
        data = {
            "action": self.suggestion.action,
            "diagnosis": self.suggestion.diagnosis,
            "explanation": self.suggestion.explanation,
            "notes": [
                {"fields": [{"name": n, "value": v} for n, v in e.values().items()]}
                for e in self.editors
            ],
        }
        try:
            final = parse_suggestion(data, self.snapshot)  # re-check after hand edits
        except SuggestionError as err:
            showWarning(f"Can't apply this yet: {err}", parent=self)
            return
        if final.action == "keep":
            tooltip("Nothing changed.", parent=self)
            return
        fresh = self.fresh_start.isVisible() and self.fresh_start.isChecked()

        def done(_changes) -> None:
            tooltip(
                "Note rewritten." if final.action == "rewrite"
                else f"Split into {len(final.notes)} notes.",
                parent=mw,
            )
            if self.on_applied:
                self.on_applied()
            self.accept()

        def failed(err: Exception) -> None:
            if isinstance(err, NoteChangedError):
                showWarning(str(err), parent=self)
            else:
                raise err

        CollectionOp(
            self, lambda col: apply_suggestion(col, self.snapshot, final, fresh_start=fresh)
        ).success(done).failure(failed).run_in_background()


def suggest_fix(
    parent: QWidget,
    card_id: int,
    diagnosis: Diagnosis | None,
    on_applied: Callable[[], None] | None = None,
) -> None:
    if not ensure_ai_ready(parent):
        return
    RewriteDialog(parent, card_id, diagnosis, on_applied).show()
