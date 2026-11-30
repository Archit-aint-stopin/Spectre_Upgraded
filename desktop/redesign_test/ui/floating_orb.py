"""
Floating holographic orb: the minimized form of Spectre.

It is a miniature of the central neural core (same renderer, compact mode)
with a stylized "S" drawn into it. Click opens the Core; drag moves it.
"""

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import (
    QBrush, QGuiApplication, QLinearGradient, QPainterPath, QPen, QTransform,
)
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget

from ui.neural_sphere import NeuralSphere
from ui.theme import CYAN, VIOLET, WHITE_CYAN, rgba

ORB_SIZE = 88
_CLICK_SLOP = 5  # pixels of movement still treated as a click


def _build_s_path():
    """Unit-space S curve spanning roughly -1..1."""
    path = QPainterPath()
    path.moveTo(0.52, -0.50)
    path.cubicTo(0.30, -0.82, -0.56, -0.80, -0.56, -0.36)
    path.cubicTo(-0.56, 0.04, 0.56, -0.04, 0.56, 0.40)
    path.cubicTo(0.56, 0.84, -0.30, 0.84, -0.52, 0.50)
    return path


class FloatingOrb(QWidget):
    clicked = Signal()
    moved = Signal(QPoint)
    quit_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(ORB_SIZE, ORB_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Open Spectre")
        self.setAccessibleName("Open Spectre")

        self._s_path = _build_s_path()
        self._press_global = None
        self._drag_offset = None
        self._dragging = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.sphere = NeuralSphere(self, compact=True, fps=20, idle_fps=15)
        self.sphere.post_paint = self._paint_glyph
        layout.addWidget(self.sphere)

    # ---- state passthrough ---------------------------------------------

    def set_state(self, state):
        self.sphere.set_state(state)

    def set_level_provider(self, provider):
        self.sphere.set_level_provider(provider)

    # ---- glyph -----------------------------------------------------------

    def _paint_glyph(self, p, cx, cy, radius, boost):
        scale = radius * 0.64
        transform = QTransform()
        transform.translate(cx, cy)
        transform.scale(scale, scale)
        path = transform.map(self._s_path)

        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)

        underglow = QPen(rgba(CYAN, 55 + 70 * boost), max(3.0, scale * 0.34))
        underglow.setCapStyle(Qt.PenCapStyle.RoundCap)
        underglow.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(underglow)
        p.drawPath(path)

        gradient = QLinearGradient(cx - scale, cy - scale, cx + scale, cy + scale)
        gradient.setColorAt(0.0, rgba(CYAN, 255))
        gradient.setColorAt(0.5, rgba(WHITE_CYAN, 255))
        gradient.setColorAt(1.0, rgba(VIOLET, 255))
        stroke = QPen(QBrush(gradient), max(1.7, scale * 0.14))
        stroke.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroke.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(stroke)
        p.drawPath(path)

        # Node dots at both ends tie the S into the neural network.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(rgba(WHITE_CYAN, 255))
        for ratio in (0.0, 1.0):
            point = path.pointAtPercent(ratio)
            p.drawEllipse(point, 1.9 + boost, 1.9 + boost)
        p.restore()

    # ---- hover -------------------------------------------------------------

    def enterEvent(self, event):
        self.sphere.set_boost(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.sphere.set_boost(0.0)
        super().leaveEvent(event)

    # ---- click / drag --------------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = (
                self._press_global - self.frameGeometry().topLeft()
            )
            self._dragging = False

    def mouseMoveEvent(self, event):
        if self._press_global is None:
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        here = event.globalPosition().toPoint()
        if not self._dragging:
            if (here - self._press_global).manhattanLength() < _CLICK_SLOP:
                return
            self._dragging = True
        self.move(here - self._drag_offset)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        was_dragging = self._dragging
        self._press_global = None
        self._drag_offset = None
        self._dragging = False
        if was_dragging:
            self._keep_on_screen()
            self.moved.emit(self.pos())
        else:
            self.clicked.emit()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        open_action = menu.addAction("Open Spectre")
        quit_action = menu.addAction("Quit Spectre")
        chosen = menu.exec(event.globalPos())
        if chosen is open_action:
            self.clicked.emit()
        elif chosen is quit_action:
            self.quit_requested.emit()

    def _keep_on_screen(self):
        center = self.geometry().center()
        screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = max(area.left(), min(self.x(), area.right() - self.width() + 1))
        y = max(area.top(), min(self.y(), area.bottom() - self.height() + 1))
        self.move(x, y)
