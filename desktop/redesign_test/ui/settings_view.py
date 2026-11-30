"""
Settings view: every original voice control, restyled.

Language, Piper voice, speaking speed, volume, voice preview and reset.
The view holds no state of its own beyond the widgets; the controller
(main.py) owns the values and persistence.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider,
    QVBoxLayout, QWidget, QListWidget,
)

from ui.theme import MUTED, make_font

RATE_MIN, RATE_MAX = 120, 230


class SettingsView(QWidget):
    language_changed = Signal(str)
    voice_changed = Signal(str)
    rate_changed = Signal(int)
    volume_changed = Signal(int)
    preview_requested = Signal()
    reset_requested = Signal()
    folder_add_requested = Signal()
    folder_remove_requested = Signal(str)
    folder_monitor_toggle_requested = Signal()
    folder_rescan_requested = Signal()

    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 10, 24, 10)
        root.setSpacing(10)

        title = QLabel("SETTINGS")
        title.setFont(make_font(12, spacing=4.0))
        title.setStyleSheet("color: #F2FAFF;")
        root.addWidget(title)

        subtitle = QLabel("Voice & language. Everything runs locally.")
        subtitle.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        root.addWidget(subtitle)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background: rgba(0, 229, 255, 40); border: none;")
        root.addWidget(divider)
        root.addSpacing(6)

        root.addWidget(self._caption("CONVERSATION LANGUAGE"))
        self.language_combo = QComboBox()
        self.language_combo.addItem("English", "en")
        self.language_combo.addItem("हिन्दी", "hi")
        self.language_combo.currentIndexChanged.connect(
            self._language_index_changed
        )
        root.addWidget(self.language_combo)

        root.addWidget(self._caption("NEURAL VOICE MODEL"))
        self.voice_combo = QComboBox()
        self.voice_combo.currentIndexChanged.connect(self._voice_index_changed)
        root.addWidget(self.voice_combo)

        self.rate_label = self._caption("")
        root.addWidget(self.rate_label)
        self.rate_slider = QSlider(Qt.Orientation.Horizontal)
        self.rate_slider.setRange(RATE_MIN, RATE_MAX)
        self.rate_slider.valueChanged.connect(self._rate_slider_changed)
        root.addWidget(self.rate_slider)

        self.volume_label = self._caption("")
        root.addWidget(self.volume_label)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.valueChanged.connect(self._volume_slider_changed)
        root.addWidget(self.volume_slider)

        note = QLabel(
            "Piper runs locally. Add more Piper .onnx voice models to the "
            "models/piper folder to make them selectable here."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {MUTED}; font-size: 8.5pt;")
        root.addWidget(note)

        root.addSpacing(4)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.preview_button = QPushButton("Preview voice")
        self.preview_button.setObjectName("glowButton")
        self.preview_button.clicked.connect(self.preview_requested.emit)
        self.reset_button = QPushButton("Reset")
        self.reset_button.setObjectName("quietButton")
        self.reset_button.clicked.connect(self.reset_requested.emit)
        buttons.addWidget(self.preview_button)
        buttons.addWidget(self.reset_button)
        buttons.addStretch()
        root.addLayout(buttons)

        root.addSpacing(12)
        divider2 = QFrame()
        divider2.setFixedHeight(1)
        divider2.setStyleSheet("background: rgba(0, 229, 255, 40); border: none;")
        root.addWidget(divider2)
        root.addWidget(self._caption("LOCAL DOCUMENT ACCESS"))
        folder_note = QLabel(
            "Spectre can search PDF, TXT and DOCX files only inside folders "
            "you explicitly authorize. Files are read locally and never modified."
        )
        folder_note.setWordWrap(True)
        folder_note.setStyleSheet(f"color: {MUTED}; font-size: 8.5pt;")
        root.addWidget(folder_note)

        self.folder_list = QListWidget()
        self.folder_list.setMinimumHeight(90)
        self.folder_list.setMaximumHeight(150)
        root.addWidget(self.folder_list)

        folder_buttons = QHBoxLayout()
        self.add_folder_button = QPushButton("Add folder")
        self.add_folder_button.setObjectName("glowButton")
        self.add_folder_button.clicked.connect(self.folder_add_requested.emit)
        self.remove_folder_button = QPushButton("Remove selected")
        self.remove_folder_button.setObjectName("quietButton")
        self.remove_folder_button.clicked.connect(self._remove_selected_folder)
        folder_buttons.addWidget(self.add_folder_button)
        folder_buttons.addWidget(self.remove_folder_button)
        root.addLayout(folder_buttons)

        monitor_buttons = QHBoxLayout()
        self.monitor_button = QPushButton("Pause monitoring")
        self.monitor_button.setObjectName("quietButton")
        self.monitor_button.clicked.connect(self.folder_monitor_toggle_requested.emit)
        self.rescan_button = QPushButton("Rescan now")
        self.rescan_button.setObjectName("quietButton")
        self.rescan_button.clicked.connect(self.folder_rescan_requested.emit)
        monitor_buttons.addWidget(self.monitor_button)
        monitor_buttons.addWidget(self.rescan_button)
        root.addLayout(monitor_buttons)
        self.folder_status = QLabel("No folders authorized.")
        self.folder_status.setWordWrap(True)
        self.folder_status.setStyleSheet(f"color: {MUTED}; font-size: 8.5pt;")
        root.addWidget(self.folder_status)
        root.addStretch()

        self.set_rate(175)
        self.set_volume(100)

    def set_authorized_folders(self, folders, paused=False, indexed_count=0):
        self.folder_list.clear()
        for folder in folders:
            self.folder_list.addItem(folder.get("path", ""))
        self.monitor_button.setText(
            "Resume monitoring" if paused else "Pause monitoring"
        )
        self.folder_status.setText(
            f"{len(folders)} authorized folder(s) · "
            f"{indexed_count} indexed document(s) · "
            f"Monitoring {'paused' if paused else 'active'}"
        )

    def _remove_selected_folder(self):
        item = self.folder_list.currentItem()
        if item:
            self.folder_remove_requested.emit(item.text())

    @staticmethod
    def _caption(text):
        label = QLabel(text)
        label.setFont(make_font(8, spacing=2.0))
        label.setStyleSheet(f"color: {MUTED};")
        return label

    # ---- setters used by the controller (never emit change signals) --------

    def set_language(self, code):
        self.language_combo.blockSignals(True)
        self.language_combo.setCurrentIndex(
            max(0, self.language_combo.findData(code))
        )
        self.language_combo.blockSignals(False)

    def set_voices(self, voices, selected_path):
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        for voice in voices:
            self.voice_combo.addItem(voice["name"], voice["path"])
        if voices:
            self.voice_combo.setCurrentIndex(
                max(0, self.voice_combo.findData(selected_path))
            )
        else:
            self.voice_combo.addItem("No Piper voices found", "")
        self.voice_combo.blockSignals(False)

    def set_voice(self, path):
        index = self.voice_combo.findData(path)
        if index >= 0:
            self.voice_combo.blockSignals(True)
            self.voice_combo.setCurrentIndex(index)
            self.voice_combo.blockSignals(False)

    def set_rate(self, value):
        value = max(RATE_MIN, min(RATE_MAX, int(value)))
        self.rate_slider.blockSignals(True)
        self.rate_slider.setValue(value)
        self.rate_slider.blockSignals(False)
        self.rate_label.setText(f"SPEAKING SPEED   {value}")

    def set_volume(self, value):
        value = max(0, min(100, int(value)))
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(value)
        self.volume_slider.blockSignals(False)
        self.volume_label.setText(f"VOLUME   {value}%")

    # ---- user-driven change handlers -----------------------------------------

    def _language_index_changed(self):
        self.language_changed.emit(self.language_combo.currentData() or "en")

    def _voice_index_changed(self):
        self.voice_changed.emit(self.voice_combo.currentData() or "")

    def _rate_slider_changed(self, value):
        self.rate_label.setText(f"SPEAKING SPEED   {value}")
        self.rate_changed.emit(value)

    def _volume_slider_changed(self, value):
        self.volume_label.setText(f"VOLUME   {value}%")
        self.volume_changed.emit(value)
