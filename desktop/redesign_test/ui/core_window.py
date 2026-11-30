"""
Spectre Core: the large, borderless, floating main window.

Layout:   [ stacked views (Core | Conversation | Settings) ][ toolbar ]

It is a pure UI shell. It emits signals for user intent and exposes small
setter methods; all behaviour (backend, speech, session) lives in main.py.
"""

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
)
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QSizePolicy, QStackedWidget,
    QVBoxLayout, QWidget, QScrollArea,
)

from ui.conversation_view import ConversationView
from ui.icons import IconButton
from ui.neural_sphere import CoreState, NeuralSphere, StateBadge
from ui.settings_view import SettingsView
from ui.theme import CYAN, MUTED, VIOLET, WHITE_CYAN, make_font, rgba

MIN_WIDTH, MIN_HEIGHT = 760, 520
RESIZE_MARGIN = 8
CAPTION_MAX_CHARS = 240

VIEW_CORE, VIEW_CONVERSATION, VIEW_SETTINGS = 0, 1, 2

LANGUAGES = (("en", "English", "EN"), ("hi", "हिन्दी", "HI"))


def _shorten(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ----------------------------------------------------------------------
# Core page: sphere + state + caption
# ----------------------------------------------------------------------

class CorePage(QWidget):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 6, 8, 10)
        root.setSpacing(6)

        top = QHBoxLayout()
        wordmark = QLabel("SPECTRE")
        wordmark.setFont(make_font(13, QFont.Weight.DemiBold, 6.0))
        wordmark.setStyleSheet("color: #F2FAFF;")
        tagline = QLabel("LOCAL AI  ·  OFFLINE")
        tagline.setFont(make_font(7.5, spacing=2.4))
        tagline.setStyleSheet(f"color: {MUTED};")
        column = QVBoxLayout()
        column.setSpacing(0)
        column.addWidget(wordmark)
        column.addWidget(tagline)
        top.addLayout(column)
        top.addStretch()
        root.addLayout(top)

        self.sphere = NeuralSphere(self)
        root.addWidget(self.sphere, 1)

        self.badge = StateBadge()
        root.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignHCenter)

        self.document_chip = QLabel("")
        self.document_chip.setFont(make_font(8, spacing=1.4))
        self.document_chip.setStyleSheet("color: #FFB84D;")
        self.document_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.document_chip.hide()
        root.addWidget(self.document_chip)

        self.caption_label = QLabel("")
        self.caption_label.setFont(make_font(7.5, spacing=2.4))
        self.caption_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption_label.setStyleSheet(f"color: {MUTED};")
        root.addWidget(self.caption_label)

        self.caption = QLabel("")
        self.caption.setWordWrap(True)
        self.caption.setAlignment(
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
        )
        self.caption.setFixedHeight(84)
        self.caption.setMaximumWidth(760)
        self.caption.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.caption.setStyleSheet("color: #D6EAFF; font-size: 12pt;")
        root.addWidget(self.caption, 0, Qt.AlignmentFlag.AlignHCenter)

    def set_caption(self, label, text):
        self.caption_label.setText(label)
        self.caption.setText(_shorten(text, CAPTION_MAX_CHARS))


# ----------------------------------------------------------------------
# Right-side vertical toolbar
# ----------------------------------------------------------------------

class Toolbar(QFrame):
    def __init__(self):
        super().__init__()
        self.setFixedWidth(58)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 10, 6, 10)
        layout.setSpacing(6)

        self.history_button = IconButton(
            "history", "Conversation", checkable=True
        )
        self.mic_button = IconButton("mic", "Speak to Spectre")
        self.language_button = IconButton("language", "Language")
        self.settings_button = IconButton(
            "settings", "Settings", checkable=True
        )
        self.minimize_button = IconButton("minimize", "Minimize to orb")
        self.close_button = IconButton("close", "Close Spectre", danger=True)

        for button in (
            self.history_button, self.mic_button,
            self.language_button, self.settings_button,
        ):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)

        layout.addStretch()

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background: rgba(0, 229, 255, 35); border: none;")
        layout.addWidget(divider)

        layout.addWidget(self.minimize_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignHCenter)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(rgba(CYAN, 30), 1.0))
        p.setBrush(rgba((10, 22, 38), 120))
        p.drawRoundedRect(rect, 16, 16)


# ----------------------------------------------------------------------
# The window
# ----------------------------------------------------------------------

class CoreWindow(QWidget):
    minimize_requested = Signal()
    close_requested = Signal()
    send_requested = Signal(str)
    mic_requested = Signal()
    language_selected = Signal(str)
    conversation_opened = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
        self.setWindowTitle("Spectre")

        self._drag_offset = None
        self._language = "en"
        self._current_view = VIEW_CORE

        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)

        self.stack = QStackedWidget()
        self.core_page = CorePage()
        self.conversation = ConversationView()
        self.settings_view = SettingsView()
        self.settings_scroll = QScrollArea()
        self.settings_scroll.setWidgetResizable(True)
        self.settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.settings_scroll.setWidget(self.settings_view)
        self.stack.addWidget(self.core_page)
        self.stack.addWidget(self.conversation)
        self.stack.addWidget(self.settings_scroll)
        outer.addWidget(self.stack, 1)
        # Children must not inherit the edge-resize cursor from this window.
        self.stack.setCursor(Qt.CursorShape.ArrowCursor)

        self.toolbar = Toolbar()
        self.toolbar.setCursor(Qt.CursorShape.ArrowCursor)
        outer.addWidget(self.toolbar)

        # Toolbar wiring.
        self.toolbar.history_button.clicked.connect(
            lambda: self.toggle_view(VIEW_CONVERSATION)
        )
        self.toolbar.settings_button.clicked.connect(
            lambda: self.toggle_view(VIEW_SETTINGS)
        )
        self.toolbar.mic_button.clicked.connect(self.mic_requested.emit)
        self.toolbar.language_button.clicked.connect(self._show_language_menu)
        self.toolbar.minimize_button.clicked.connect(
            self.minimize_requested.emit
        )
        self.toolbar.close_button.clicked.connect(self.close_requested.emit)

        self.conversation.send_requested.connect(self.send_requested.emit)
        self.conversation.mic_requested.connect(self.mic_requested.emit)

        self.set_language(self._language)
        self.set_caption(
            "",
            "Tap the microphone to speak, or open the conversation to type.",
        )

    # ---- views ------------------------------------------------------------

    def toggle_view(self, view):
        self.show_view(VIEW_CORE if self._current_view == view else view)

    def show_view(self, view):
        self._current_view = view
        self.stack.setCurrentIndex(view)
        self.toolbar.history_button.setChecked(view == VIEW_CONVERSATION)
        self.toolbar.settings_button.setChecked(view == VIEW_SETTINGS)
        if view == VIEW_CONVERSATION:
            self.conversation.focus_input()
            self.conversation_opened.emit()

    def current_view(self):
        return self._current_view

    # ---- state / level -----------------------------------------------------

    def set_state(self, state, text):
        self.core_page.sphere.set_state(state)
        self.core_page.badge.set_state(state, text)
        self.conversation.set_state(state, text)

    def set_level_provider(self, provider):
        self.core_page.sphere.set_level_provider(provider)
        self.conversation.set_level_provider(provider)

    # ---- content ---------------------------------------------------------------

    def add_message(self, text, role="assistant"):
        self.conversation.add_message(text, role)

    def clear_messages(self):
        self.conversation.clear_messages()

    def set_caption(self, label, text):
        self.core_page.set_caption(label, text)

    def set_document_chip(self, text):
        self.core_page.document_chip.setText(text)
        self.core_page.document_chip.setVisible(bool(text))
        self.conversation.set_document_chip(text)

    def clear_input(self):
        self.conversation.clear_input()

    def focus_input(self):
        if self._current_view == VIEW_CONVERSATION:
            self.conversation.focus_input()

    def set_input_enabled(self, enabled, placeholder=None):
        self.conversation.set_input_enabled(enabled, placeholder)

    def set_mic_mode(self, mode):
        """mode: 'idle' | 'listening' | 'disabled'"""
        button = self.toolbar.mic_button
        if mode == "listening":
            button.setEnabled(True)
            button.set_icon_name("stop")
            button.set_pulse(True)
            button.setToolTip("Stop listening")
        else:
            button.set_icon_name("mic")
            button.set_pulse(False)
            button.setEnabled(mode != "disabled")
            button.setToolTip("Speak to Spectre")
        self.conversation.set_mic_mode(mode)

    # ---- language --------------------------------------------------------------

    def set_language(self, code):
        self._language = code
        for value, _name, badge in LANGUAGES:
            if value == code:
                self.toolbar.language_button.set_badge(badge)
                self.toolbar.language_button.setToolTip(
                    f"Language: {_name}"
                )
        self.settings_view.set_language(code)

    def _show_language_menu(self):
        menu = QMenu(self)
        for value, name, _badge in LANGUAGES:
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(value == self._language)
            action.setData(value)
        button = self.toolbar.language_button
        anchor = button.mapToGlobal(QPoint(0, 0))
        chosen = menu.exec(
            QPoint(anchor.x() - menu.sizeHint().width() - 8, anchor.y())
        )
        if chosen is not None and chosen.data() != self._language:
            self.language_selected.emit(chosen.data())

    # ---- painting ----------------------------------------------------------------

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        path = QPainterPath()
        path.addRoundedRect(rect, 24, 24)

        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, QColor(3, 5, 12, 242))
        gradient.setColorAt(0.55, QColor(7, 10, 22, 240))
        gradient.setColorAt(1.0, QColor(10, 7, 26, 242))
        p.fillPath(path, gradient)

        p.setPen(QPen(rgba(CYAN, 55), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        # Fine HUD corner ticks.
        pen = QPen(rgba(CYAN, 120), 1.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        inset, size = 10.0, 16.0
        l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
        for sx, sy, x, y in (
            (1, 1, l + inset, t + inset), (-1, 1, r - inset, t + inset),
            (1, -1, l + inset, b - inset), (-1, -1, r - inset, b - inset),
        ):
            p.drawLine(QPointF(x, y), QPointF(x + sx * size, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + sy * size))

    # ---- drag + edge resize ---------------------------------------------------------

    def _edges_at(self, pos):
        edges = Qt.Edge(0)
        if pos.x() <= RESIZE_MARGIN:
            edges |= Qt.Edge.LeftEdge
        if pos.x() >= self.width() - RESIZE_MARGIN:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= RESIZE_MARGIN:
            edges |= Qt.Edge.TopEdge
        if pos.y() >= self.height() - RESIZE_MARGIN:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for(edges):
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
        if horizontal and vertical:
            diagonal_main = (
                (edges & Qt.Edge.LeftEdge and edges & Qt.Edge.TopEdge)
                or (edges & Qt.Edge.RightEdge and edges & Qt.Edge.BottomEdge)
            )
            return (
                Qt.CursorShape.SizeFDiagCursor
                if diagonal_main else Qt.CursorShape.SizeBDiagCursor
            )
        if horizontal:
            return Qt.CursorShape.SizeHorCursor
        if vertical:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        edges = self._edges_at(event.position().toPoint())
        if edges:
            handle = self.windowHandle()
            if handle is not None and handle.startSystemResize(edges):
                return
        self._drag_offset = (
            event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        )

    def mouseMoveEvent(self, event):
        if (
            self._drag_offset is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            return
        self.setCursor(self._cursor_for(self._edges_at(event.position().toPoint())))

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
