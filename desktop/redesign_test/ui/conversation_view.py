"""
Conversation / history view.

A clean transcript (not a bubble chat) plus text input and microphone.
It shows the same session and the same messages the Core uses; there is
no second conversation engine here, only a view.
"""

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ui.icons import IconButton
from ui.neural_sphere import NeuralSphere, StateBadge
from ui.theme import MUTED, make_font

MAX_ROWS = 300  # oldest rows are deleted beyond this to bound memory


class MessageRow(QWidget):
    """One transcript entry: accent bar, role label, selectable text."""

    ROLE_STYLE = {
        # role: (label text, accent colour)
        "user": ("YOU", "#A78BFA"),
        "assistant": ("SPECTRE", "#00E5FF"),
        "notice": ("NOTICE", "#FFB84D"),
    }

    def __init__(self, text, role):
        super().__init__()
        label_text, accent = self.ROLE_STYLE.get(
            role, self.ROLE_STYLE["assistant"]
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(14)

        bar = QFrame()
        bar.setFixedWidth(2)
        bar.setStyleSheet(f"background: {accent}; border: none;")
        layout.addWidget(bar)

        column = QVBoxLayout()
        column.setSpacing(3)

        heading = QLabel(("⚠ " if role == "notice" else "") + label_text)
        heading.setFont(make_font(7.5, spacing=2.2))
        heading.setStyleSheet(f"color: {accent};")
        column.addWidget(heading)

        body = QLabel(text)
        body.setWordWrap(True)
        body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        body.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        body.setStyleSheet("color: #E4F1FF; font-size: 11pt;")
        column.addWidget(body)

        layout.addLayout(column, 1)


class ConversationView(QWidget):
    send_requested = Signal(str)
    mic_requested = Signal()

    def __init__(self):
        super().__init__()
        self._rows = []
        self._stick_to_bottom = True

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 4, 8, 4)
        root.setSpacing(10)

        # ---- header: miniature core + title + state ------------------
        header = QHBoxLayout()
        header.setSpacing(12)

        self.mini_sphere = NeuralSphere(self, compact=True, fps=20, idle_fps=15)
        self.mini_sphere.setFixedSize(84, 84)
        header.addWidget(self.mini_sphere)

        titles = QVBoxLayout()
        titles.setSpacing(4)
        title = QLabel("CONVERSATION")
        title.setFont(make_font(12, spacing=4.0))
        title.setStyleSheet("color: #F2FAFF;")
        titles.addStretch()
        titles.addWidget(title)
        self.badge = StateBadge()
        titles.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignLeft)
        self.document_chip = QLabel("")
        self.document_chip.setFont(make_font(8, spacing=1.2))
        self.document_chip.setStyleSheet("color: #FFB84D;")
        self.document_chip.hide()
        titles.addWidget(self.document_chip)
        titles.addStretch()
        header.addLayout(titles)
        header.addStretch()
        root.addLayout(header)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background: rgba(0, 229, 255, 40); border: none;")
        root.addWidget(divider)

        # ---- transcript ----------------------------------------------
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.container = QWidget()
        self.rows_layout = QVBoxLayout(self.container)
        self.rows_layout.setContentsMargins(4, 6, 10, 6)
        self.rows_layout.setSpacing(10)
        self.rows_layout.addStretch()
        self.scroll.setWidget(self.container)
        root.addWidget(self.scroll, 1)

        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(self._range_changed)
        bar.valueChanged.connect(self._value_changed)

        # ---- input ------------------------------------------------------
        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        self.input = QLineEdit()
        self.input.setPlaceholderText("Type a message to Spectre…")
        self.input.setAccessibleName("Message input")
        self.input.returnPressed.connect(self._submit)
        input_row.addWidget(self.input, 1)

        self.mic_button = IconButton("mic", "Speak to Spectre", size=44)
        self.mic_button.clicked.connect(self.mic_requested.emit)
        input_row.addWidget(self.mic_button)

        self.send_button = IconButton("send", "Send message", size=44)
        self.send_button.clicked.connect(self._submit)
        input_row.addWidget(self.send_button)
        root.addLayout(input_row)

        self._placeholder_default = self.input.placeholderText()

    # ---- public API -----------------------------------------------------

    def add_message(self, text, role="assistant"):
        self._stick_to_bottom = True
        row = MessageRow(text, role)
        self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)
        self._rows.append(row)
        while len(self._rows) > MAX_ROWS:
            old = self._rows.pop(0)
            self.rows_layout.removeWidget(old)
            old.deleteLater()

    def clear_messages(self):
        for row in self._rows:
            self.rows_layout.removeWidget(row)
            row.deleteLater()
        self._rows.clear()

    def clear_input(self):
        self.input.clear()

    def focus_input(self):
        if self.input.isEnabled():
            self.input.setFocus()

    def set_input_enabled(self, enabled, placeholder=None):
        self.input.setEnabled(enabled)
        self.send_button.setEnabled(enabled)
        self.input.setPlaceholderText(
            placeholder if (placeholder and not enabled)
            else self._placeholder_default
        )

    def set_mic_mode(self, mode):
        """mode: 'idle' | 'listening' | 'disabled'"""
        if mode == "listening":
            self.mic_button.setEnabled(True)
            self.mic_button.set_icon_name("stop")
            self.mic_button.set_pulse(True)
            self.mic_button.setToolTip("Stop listening")
        else:
            self.mic_button.set_icon_name("mic")
            self.mic_button.set_pulse(False)
            self.mic_button.setEnabled(mode != "disabled")
            self.mic_button.setToolTip("Speak to Spectre")

    def set_state(self, state, text):
        self.mini_sphere.set_state(state)
        self.badge.set_state(state, text)

    def set_level_provider(self, provider):
        self.mini_sphere.set_level_provider(provider)

    def set_document_chip(self, text):
        self.document_chip.setText(text)
        self.document_chip.setVisible(bool(text))

    # ---- internals -----------------------------------------------------------

    def _submit(self):
        text = self.input.text().strip()
        if text:
            self.send_requested.emit(text)

    def _range_changed(self, _minimum, maximum):
        if self._stick_to_bottom:
            QTimer.singleShot(
                0, lambda: self.scroll.verticalScrollBar().setValue(
                    self.scroll.verticalScrollBar().maximum()
                )
            )

    def _value_changed(self, value):
        bar = self.scroll.verticalScrollBar()
        self._stick_to_bottom = value >= bar.maximum() - 6
