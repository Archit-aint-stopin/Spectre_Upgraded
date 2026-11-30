"""
Vector icons drawn with QPainter, plus the toolbar IconButton.

Icons are painted in code so the app needs no image assets.
"""

import math

from PySide6.QtCore import Qt, QPointF, QRectF, QSize
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton

from ui.theme import CYAN, WHITE_CYAN, make_font, rgba


def _pen(color, width):
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def draw_icon(p, name, rect, color, width=1.7):
    """Draw icon `name` centred in `rect` (QRectF) using QColor `color`."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)

    c = rect.center()
    s = min(rect.width(), rect.height())
    h = s / 2.0

    if name == "history":
        body = QRectF(c.x() - h, c.y() - h * 0.82, s, s * 0.70)
        p.drawRoundedRect(body, 4, 4)
        tail = QPainterPath()
        tail.moveTo(c.x() - h * 0.45, body.bottom())
        tail.lineTo(c.x() - h * 0.55, c.y() + h * 0.92)
        tail.lineTo(c.x() - h * 0.05, body.bottom())
        p.drawPath(tail)
        p.drawLine(
            QPointF(c.x() - h * 0.5, c.y() - h * 0.32),
            QPointF(c.x() + h * 0.5, c.y() - h * 0.32),
        )
        p.drawLine(
            QPointF(c.x() - h * 0.5, c.y() + h * 0.02),
            QPointF(c.x() + h * 0.18, c.y() + h * 0.02),
        )

    elif name == "mic":
        cap = QRectF(c.x() - h * 0.32, c.y() - h, h * 0.64, h * 1.24)
        p.drawRoundedRect(cap, h * 0.32, h * 0.32)
        arc_rect = QRectF(c.x() - h * 0.66, c.y() - h * 0.5, h * 1.32, h * 1.2)
        p.drawArc(arc_rect, 200 * 16, 140 * 16)
        p.drawLine(
            QPointF(c.x(), c.y() + h * 0.7),
            QPointF(c.x(), c.y() + h * 0.98),
        )
        p.drawLine(
            QPointF(c.x() - h * 0.32, c.y() + h * 0.98),
            QPointF(c.x() + h * 0.32, c.y() + h * 0.98),
        )

    elif name == "stop":
        box = QRectF(c.x() - h * 0.58, c.y() - h * 0.58, h * 1.16, h * 1.16)
        p.drawRoundedRect(box, 3, 3)

    elif name == "language":
        r = h * 0.95
        p.drawEllipse(c, r, r)
        p.drawEllipse(c, r * 0.42, r)
        p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x() + r, c.y()))
        p.drawArc(
            QRectF(c.x() - r * 0.86, c.y() - r * 0.62, r * 1.72, r * 0.5),
            0, 180 * 16,
        )
        p.drawArc(
            QRectF(c.x() - r * 0.86, c.y() + r * 0.12, r * 1.72, r * 0.5),
            180 * 16, 180 * 16,
        )

    elif name == "settings":
        gear = QPainterPath()
        outer = h * 0.98
        inner = h * 0.74
        teeth = 8
        first = True
        for k in range(teeth):
            base = k * 2 * math.pi / teeth
            for angle, radius in (
                (base - 0.30, inner),
                (base - 0.17, outer),
                (base + 0.17, outer),
                (base + 0.30, inner),
            ):
                point = QPointF(
                    c.x() + math.cos(angle) * radius,
                    c.y() + math.sin(angle) * radius,
                )
                if first:
                    gear.moveTo(point)
                    first = False
                else:
                    gear.lineTo(point)
        gear.closeSubpath()
        p.drawPath(gear)
        p.drawEllipse(c, h * 0.30, h * 0.30)

    elif name == "minimize":
        p.drawLine(
            QPointF(c.x() - h * 0.8, c.y() + h * 0.45),
            QPointF(c.x() + h * 0.8, c.y() + h * 0.45),
        )

    elif name == "close":
        d = h * 0.68
        p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
        p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))

    elif name == "send":
        arrow = QPainterPath()
        arrow.moveTo(c.x() - h * 0.9, c.y() - h * 0.75)
        arrow.lineTo(c.x() + h * 0.95, c.y())
        arrow.lineTo(c.x() - h * 0.9, c.y() + h * 0.75)
        arrow.lineTo(c.x() - h * 0.45, c.y())
        arrow.closeSubpath()
        p.drawPath(arrow)

    p.restore()


class IconButton(QAbstractButton):
    """Flat, glowing toolbar button with a painted vector icon."""

    def __init__(self, icon_name, tooltip, size=44, checkable=False,
                 danger=False, parent=None):
        super().__init__(parent)
        self._icon_name = icon_name
        self._danger = danger
        self._badge = ""
        self._pulse = False
        self._hover = False
        self._size = size
        self.setCheckable(checkable)
        self.setFixedSize(size, size)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sizeHint(self):
        return QSize(self._size, self._size)

    def set_icon_name(self, name):
        if name != self._icon_name:
            self._icon_name = name
            self.update()

    def set_badge(self, text):
        self._badge = text
        self.update()

    def set_pulse(self, enabled):
        """Highlight ring used while the microphone is recording."""
        if enabled != self._pulse:
            self._pulse = enabled
            self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        enabled = self.isEnabled()
        accent = (255, 120, 140) if self._danger else CYAN
        box = QRectF(self.rect()).adjusted(3, 3, -3, -3)

        active = self.isChecked() or self._pulse
        if enabled and (self._hover or active):
            alpha = 46 if active else 26
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(rgba(accent, alpha))
            p.drawRoundedRect(box, 12, 12)

        if enabled and self._pulse:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(_pen(rgba(accent, 200), 1.4))
            p.drawRoundedRect(box, 12, 12)

        if enabled and self.isChecked():
            # Shape cue (not colour only): a bar on the active button.
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(rgba(accent, 230))
            p.drawRoundedRect(
                QRectF(self.width() - 4, box.top() + 8, 2.5, box.height() - 16),
                1.2, 1.2,
            )

        if not enabled:
            color = rgba((120, 140, 160), 90)
        elif self._hover or active:
            color = rgba(WHITE_CYAN if not self._danger else (255, 190, 200), 255)
        else:
            color = rgba(accent if not self._danger else (255, 150, 165), 190)

        icon_rect = QRectF(self.rect()).adjusted(11, 11, -11, -11)
        draw_icon(p, self._icon_name, icon_rect, color)

        if self._badge:
            p.setFont(make_font(6.5))
            p.setPen(rgba(WHITE_CYAN, 235 if enabled else 90))
            p.drawText(
                QRectF(0, self.height() - 13, self.width() - 3, 12),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                self._badge,
            )
