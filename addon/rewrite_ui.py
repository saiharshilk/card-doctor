"""The "Suggest a fix" window: ask Claude, show the change, apply on request."""

from __future__ import annotations

import html
import os
from collections.abc import Callable

from aqt import mw
from aqt.operations import CollectionOp, QueryOp
from aqt.qt import (
    QApplication,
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
    QRadioButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import openLink, showWarning, tooltip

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
    build_chat_prompt,
    build_user_message,
    extract_json,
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
    # "chat": copy and paste with claude.ai. "api": call the API with a key.
    ai.setdefault("mode", "api" if ai["api_key"] else "chat")
    return ai


def _save_ai_config(ai: dict) -> None:
    cfg = _config()
    cfg["ai"] = ai
    mw.addonManager.writeConfig(ADDON, cfg)


class AISettingsDialog(QDialog):
    """How to reach Claude. Shown on first use and from the main window."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Card Doctor: AI settings")
        ai = _ai_config()
        layout = QVBoxLayout(self)

        intro = QLabel(
            "Card Doctor can ask Claude, Anthropic's AI model, how to fix one note at a "
            "time. Only the note you ask about is shared: its fields, note type, deck "
            "name and review statistics, and only when you press <b>Suggest a fix</b>."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.chat_mode = QRadioButton("Copy and paste with Claude.ai (free account, no API key)")
        chat_help = QLabel(
            "Card Doctor gives you a prompt to paste into a chat at "
            "<a href='https://claude.ai'>claude.ai</a>, and you paste Claude's reply back."
        )
        self.api_mode = QRadioButton("Anthropic API key (one click, billed per use)")
        api_help = QLabel(
            "Get a key at <a href='https://console.anthropic.com/settings/keys'>"
            "console.anthropic.com</a>. One suggestion typically costs a few cents. The "
            "key is stored in this add-on's settings on this computer only, not synced."
        )
        for label in (chat_help, api_help):
            label.setWordWrap(True)
            label.setOpenExternalLinks(True)
            label.setContentsMargins(24, 0, 0, 6)
        layout.addWidget(self.chat_mode)
        layout.addWidget(chat_help)
        layout.addWidget(self.api_mode)
        layout.addWidget(api_help)

        self.api_box = QWidget()
        form = QFormLayout(self.api_box)
        form.setContentsMargins(24, 0, 0, 0)
        self.key = QLineEdit(dict(_config().get("ai") or {}).get("api_key", ""))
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
        layout.addWidget(self.api_box)

        (self.api_mode if ai["mode"] == "api" else self.chat_mode).setChecked(True)
        self.api_mode.toggled.connect(self.api_box.setEnabled)
        self.api_box.setEnabled(ai["mode"] == "api")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        ai = dict(_config().get("ai") or {})
        ai.update(
            mode="api" if self.api_mode.isChecked() else "chat",
            api_key=self.key.text().strip(),
            model=self.model.text().strip() or DEFAULT_MODEL,
            effort=self.effort.currentText(),
            setup_done=True,
        )
        if ai["mode"] == "api" and not (ai["api_key"] or os.environ.get("ANTHROPIC_API_KEY")):
            showWarning("Enter an API key, or choose copy and paste with Claude.ai.", parent=self)
            return
        _save_ai_config(ai)
        self.accept()


def _ready(ai: dict) -> bool:
    return ai.get("setup_done") and (ai["mode"] == "chat" or bool(ai["api_key"]))


def ensure_ai_ready(parent: QWidget) -> bool:
    """Show the settings dialog on first use, or when the API mode has no key."""
    if _ready(_ai_config()):
        return True
    if AISettingsDialog(parent).exec() != QDialog.DialogCode.Accepted:
        return False
    return bool(_ready(_ai_config()))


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
        self.chat_panel = self._build_chat_panel()
        layout.addWidget(self.chat_panel, 1)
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
        self.settings_button.clicked.connect(self._open_settings)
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

    def _build_chat_panel(self) -> QWidget:
        """Copy the prompt to claude.ai, paste the reply back."""
        panel = QWidget()
        box = QVBoxLayout(panel)
        box.setContentsMargins(0, 0, 0, 0)
        step1 = QLabel(
            "<b>1.</b> Copy this prompt and paste it into a new chat at claude.ai."
        )
        box.addWidget(step1)
        self.prompt_box = QPlainTextEdit()
        self.prompt_box.setReadOnly(True)
        box.addWidget(self.prompt_box, 2)
        row = QHBoxLayout()
        copy_button = QPushButton("Copy prompt")
        copy_button.clicked.connect(self._copy_prompt)
        open_button = QPushButton("Open claude.ai")
        open_button.clicked.connect(lambda: openLink("https://claude.ai/new"))
        row.addWidget(copy_button)
        row.addWidget(open_button)
        row.addStretch(1)
        box.addLayout(row)
        box.addWidget(QLabel("<b>2.</b> Copy Claude's whole reply and paste it here."))
        self.reply_box = QPlainTextEdit()
        self.reply_box.setPlaceholderText("Paste Claude's reply here…")
        box.addWidget(self.reply_box, 1)
        read_row = QHBoxLayout()
        read_button = QPushButton("Read reply")
        read_button.clicked.connect(self._read_reply)
        read_row.addStretch(1)
        read_row.addWidget(read_button)
        box.addLayout(read_row)
        return panel

    def _open_settings(self) -> None:
        if AISettingsDialog(self).exec() == QDialog.DialogCode.Accepted:
            self.request()  # the way of asking may have changed

    def _copy_prompt(self) -> None:
        QApplication.clipboard().setText(self.prompt_box.toPlainText())
        tooltip("Prompt copied. Paste it into claude.ai.", parent=self)

    def _read_reply(self) -> None:
        try:
            data = extract_json(self.reply_box.toPlainText())
        except SuggestionError as err:
            self._failed(err)
            return
        self._show(data)

    # Asking Claude

    def _busy(self, busy: bool) -> None:
        self.retry_button.setEnabled(not busy)
        self.apply_button.setEnabled(not busy and bool(self.editors))

    def request(self) -> None:
        ai = _ai_config()
        if ai["mode"] == "chat":
            self._clear()
            self.warnings.hide()
            self.notes.hide()
            self.chat_panel.show()
            self.prompt_box.setPlainText(build_chat_prompt(self.snapshot, self.diagnosis))
            self.reply_box.clear()
            self.status.setText(
                "Ask Claude at claude.ai with the prompt below, then paste its reply. "
                "No API key needed."
            )
            self.retry_button.setText("Paste another reply")
            self._busy(False)
            return
        self.chat_panel.hide()
        self.notes.show()
        self.retry_button.setText("Try again")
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
        self.chat_panel.hide()
        self.notes.show()
        what = {
            "keep": "Claude suggests keeping this note as it is.",
            "rewrite": "Claude suggests rewriting this note. Its cards keep their review history.",
            "split": (
                f"Claude suggests splitting this note into {len(suggestion.notes)} notes. "
                "The original is suspended and tagged, not deleted."
            ),
        }[suggestion.action]
        if suggestion.action == "rewrite" and self.snapshot.is_cloze:
            main = self.snapshot.main_field
            added = cloze_numbers(suggestion.notes[0][main]) - cloze_numbers(self.snapshot.as_dict()[main])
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
