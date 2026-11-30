"""
Spectre visual identity: colours, fonts and the global stylesheet.

Only plain Qt is used here. No external assets, no network.
"""

from PySide6.QtGui import QColor, QFont

# RGB tuples (alpha is applied at paint time).
CYAN = (0, 229, 255)
VIOLET = (139, 92, 246)
BLUE = (59, 130, 246)
WHITE_CYAN = (214, 250, 255)
AMBER = (255, 184, 77)

TEXT = "#DCEBFF"
TEXT_BRIGHT = "#F2FAFF"
MUTED = "#7E92AB"
FAINT = "#51627A"

FONT_FAMILY = "Segoe UI"


def rgba(color, alpha=255):
    """Build a QColor from an (r, g, b) tuple and a 0-255 alpha."""
    return QColor(
        int(color[0]),
        int(color[1]),
        int(color[2]),
        int(max(0, min(255, alpha))),
    )


def make_font(point_size=10, weight=QFont.Weight.Normal, spacing=0.0):
    font = QFont(FONT_FAMILY)
    font.setPointSizeF(float(point_size))
    font.setWeight(weight)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


APP_STYLESHEET = """
/* No font rules on QWidget: they would override per-widget setFont().
   The application font is set once in main.py. */
QWidget { color: #DCEBFF; }

QToolTip {
    background-color: #0A1220;
    color: #CFF6FF;
    border: 1px solid #1B4A66;
    padding: 5px 8px;
}

QLabel { background: transparent; }

QLineEdit {
    background: rgba(10, 18, 32, 215);
    border: 1px solid rgba(0, 229, 255, 55);
    border-radius: 12px;
    padding: 10px 14px;
    color: #EAF6FF;
    selection-background-color: #1B6E8A;
}
QLineEdit:focus { border: 1px solid rgba(0, 229, 255, 170); }
QLineEdit:disabled {
    color: #5B6B80;
    border: 1px solid rgba(0, 229, 255, 22);
}

QComboBox {
    background: rgba(10, 18, 32, 215);
    border: 1px solid rgba(0, 229, 255, 55);
    border-radius: 10px;
    padding: 8px 12px;
    color: #EAF6FF;
}
QComboBox:focus { border: 1px solid rgba(0, 229, 255, 170); }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView {
    background: #0A1220;
    color: #DCEBFF;
    selection-background-color: #16536B;
    border: 1px solid rgba(0, 229, 255, 60);
    outline: 0;
}

QSlider::groove:horizontal {
    height: 4px;
    background: rgba(120, 160, 200, 60);
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #00B8D4, stop:1 #8B5CF6);
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #CFF6FF;
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 7px;
    border: 1px solid #00E5FF;
}

QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 6px; margin: 0; }
QScrollBar::handle:vertical {
    background: rgba(0, 229, 255, 70);
    border-radius: 3px;
    min-height: 30px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}

QPushButton#glowButton {
    background: rgba(0, 229, 255, 26);
    border: 1px solid rgba(0, 229, 255, 110);
    border-radius: 12px;
    padding: 9px 20px;
    color: #CFF6FF;
    font-weight: 600;
}
QPushButton#glowButton:hover {
    background: rgba(0, 229, 255, 52);
    border: 1px solid rgba(0, 229, 255, 190);
}
QPushButton#glowButton:disabled {
    background: rgba(120, 140, 160, 20);
    border: 1px solid rgba(120, 140, 160, 50);
    color: #5B6B80;
}
QPushButton#quietButton {
    background: transparent;
    border: 1px solid rgba(139, 92, 246, 110);
    border-radius: 12px;
    padding: 9px 20px;
    color: #D9CCFF;
    font-weight: 600;
}
QPushButton#quietButton:hover {
    background: rgba(139, 92, 246, 40);
    border: 1px solid rgba(167, 139, 250, 190);
}

QMenu {
    background: #0A1220;
    border: 1px solid rgba(0, 229, 255, 70);
    border-radius: 10px;
    padding: 6px;
}
QMenu::item { padding: 8px 22px 8px 14px; border-radius: 6px; }
QMenu::item:selected { background: #16536B; }
"""
