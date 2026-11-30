import sys
import json
import io
import wave
import threading
import queue
from pathlib import Path

import numpy as np

import requests
import sounddevice as sd
from faster_whisper import WhisperModel
from piper import PiperVoice, SynthesisConfig

from app_launcher import launch_application

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QLineEdit, QScrollArea,
    QFrame, QSizePolicy, QGraphicsDropShadowEffect,
    QComboBox, QSlider
)

API = "http://localhost:8000"
MODELS_DIR = Path(__file__).parent / "models"
WHISPER_MODELS_DIR = MODELS_DIR / "whisper"
WHISPER_MODEL_NAME = "small"
WHISPER_MODEL_CACHE = None
WHISPER_MODEL_LOCK = threading.Lock()
SAMPLE_RATE = 16000
AUDIO_BLOCK_SIZE = 1600
SILENCE_THRESHOLD = 0.008
SILENCE_DURATION = 1.35
MAX_RECORD_SECONDS = 25
PIPER_MODELS_DIR = Path(__file__).parent / "models" / "piper"
PIPER_VOICE_CACHE = {}
PIPER_VOICE_LOCK = threading.Lock()


# --------------------------------------------------
# BACKEND WORKER
# --------------------------------------------------

class BackendWorker(QThread):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, endpoint, payload=None):
        super().__init__()
        self.endpoint = endpoint
        self.payload = payload or {}

    def run(self):
        try:
            response = requests.post(
                f"{API}{self.endpoint}",
                json=self.payload,
                timeout=120
            )
            response.raise_for_status()
            self.finished.emit(response.json())
        except requests.exceptions.ConnectionError:
            self.failed.emit(
                "I can't reach Spectre's backend. Please check Docker."
            )
        except requests.exceptions.Timeout:
            self.failed.emit(
                "The local AI is taking too long. Try again."
            )
        except Exception as error:
            self.failed.emit(str(error))


# --------------------------------------------------
# OFFLINE SPEECH RECOGNITION
# --------------------------------------------------

class SpeechWorker(QThread):
    recognized = Signal(str)
    failed = Signal(str)

    def __init__(self, language="en"):
        super().__init__()
        self.language = language
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def _get_model(self):
        global WHISPER_MODEL_CACHE
        with WHISPER_MODEL_LOCK:
            if WHISPER_MODEL_CACHE is None:
                WHISPER_MODELS_DIR.mkdir(parents=True, exist_ok=True)
                WHISPER_MODEL_CACHE = WhisperModel(
                    WHISPER_MODEL_NAME,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=4,
                    num_workers=1,
                    download_root=str(WHISPER_MODELS_DIR),
                )
            return WHISPER_MODEL_CACHE

    def run(self):
        try:
            audio_queue = queue.Queue()

            def audio_callback(indata, frames, time_info, status):
                audio_queue.put(indata.copy())

            audio_chunks = []
            pre_roll = []
            speech_started = False
            silence_seconds = 0.0
            elapsed = 0.0
            block_seconds = AUDIO_BLOCK_SIZE / SAMPLE_RATE
            pre_roll_limit = max(1, int(0.30 / block_seconds))

            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                blocksize=AUDIO_BLOCK_SIZE,
                dtype="float32",
                channels=1,
                callback=audio_callback,
            ):
                while not self._stop_event.is_set():
                    try:
                        chunk = audio_queue.get(timeout=0.2)
                    except queue.Empty:
                        continue

                    elapsed += len(chunk) / SAMPLE_RATE
                    rms = float(np.sqrt(np.mean(np.square(chunk))))

                    if not speech_started:
                        pre_roll.append(chunk)
                        if len(pre_roll) > pre_roll_limit:
                            pre_roll.pop(0)
                        if rms >= SILENCE_THRESHOLD:
                            speech_started = True
                            audio_chunks.extend(pre_roll)
                            pre_roll.clear()
                    else:
                        audio_chunks.append(chunk)
                        if rms < SILENCE_THRESHOLD:
                            silence_seconds += len(chunk) / SAMPLE_RATE
                        else:
                            silence_seconds = 0.0
                        if silence_seconds >= SILENCE_DURATION:
                            break

                    if elapsed >= MAX_RECORD_SECONDS:
                        break

            if not audio_chunks:
                self.failed.emit(
                    "I couldn't detect speech. Move closer to the microphone and try again."
                )
                return

            audio = np.concatenate(audio_chunks, axis=0).reshape(-1)
            audio = np.asarray(audio, dtype=np.float32)

            if audio.size < int(0.35 * SAMPLE_RATE):
                self.failed.emit("That was too short. Please speak a little longer.")
                return

            model = self._get_model()
            segments, info = model.transcribe(
                audio,
                language=self.language,
                task="transcribe",
                beam_size=5,
                best_of=5,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500},
            )

            text = " ".join(
                segment.text.strip()
                for segment in segments
                if segment.text.strip()
            ).strip()

            if text:
                self.recognized.emit(text)
            else:
                self.failed.emit("I couldn't understand that. Please try speaking again.")

        except Exception as error:
            self.failed.emit(f"Speech recognition error: {error}")


# --------------------------------------------------
# OFFLINE NEURAL TEXT TO SPEECH (PIPER)
# --------------------------------------------------

class SpeechOutputWorker(QThread):
    finished_speaking = Signal()
    failed = Signal(str)

    def __init__(self, text, model_path, rate=175, volume=1.0):
        super().__init__()
        self.text = text
        self.model_path = str(model_path)
        self.rate = rate
        self.volume = volume
        self._cancel_event = threading.Event()
        self._playback_lock = threading.Lock()

    def cancel(self):
        self._cancel_event.set()
        # Immediately interrupt audio already playing.
        with self._playback_lock:
            sd.stop()

    def run(self):
        try:
            if not Path(self.model_path).is_file():
                raise FileNotFoundError(
                    f"Piper voice model not found:\\n{self.model_path}"
                )

            with PIPER_VOICE_LOCK:
                voice = PIPER_VOICE_CACHE.get(self.model_path)
                if voice is None:
                    voice = PiperVoice.load(self.model_path)
                    PIPER_VOICE_CACHE[self.model_path] = voice

            if self._cancel_event.is_set():
                self.finished_speaking.emit()
                return

            length_scale = 175.0 / max(1, self.rate)
            synthesis = SynthesisConfig(
                volume=max(0.0, min(1.0, self.volume)),
                length_scale=length_scale
            )

            audio_buffer = io.BytesIO()
            with wave.open(audio_buffer, "wb") as wav_file:
                voice.synthesize_wav(
                    self.text, wav_file, syn_config=synthesis
                )

            audio_buffer.seek(0)
            with wave.open(audio_buffer, "rb") as wav_file:
                sample_rate = wav_file.getframerate()
                channels = wav_file.getnchannels()
                frames = wav_file.readframes(wav_file.getnframes())

            audio = np.frombuffer(frames, dtype=np.int16)
            if channels > 1:
                audio = (
                    audio.reshape(-1, channels)
                    .mean(axis=1)
                    .astype(np.int16)
                )

            # Lock makes cancellation reliable even at playback startup.
            with self._playback_lock:
                if self._cancel_event.is_set():
                    self.finished_speaking.emit()
                    return
                sd.play(audio, samplerate=sample_rate)

            sd.wait()
            self.finished_speaking.emit()

        except Exception as error:
            self.failed.emit(f"Piper speech error: {error}")


# --------------------------------------------------
# CHAT MESSAGE
# --------------------------------------------------

class ChatBubble(QFrame):
    def __init__(self, message, is_user=False):
        super().__init__()
        self.setObjectName("userBubble" if is_user else "assistantBubble")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 10, 13, 10)

        label = QLabel(message)
        label.setWordWrap(True)
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(label)


# --------------------------------------------------
# MAIN SPECTRE WINDOW
# --------------------------------------------------

class SpectreWindow(QWidget):
    def __init__(self):
        super().__init__()

        self.settings = QSettings("Spectre", "DesktopAssistant")
        self.session_id = None
        self.backend_worker = None
        self.speech_worker = None
        self.tts_worker = None

        self.expanded = False
        self.drag_position = None
        self.saved_position = None
        self.available_voices = []
        self.voice_model_path = self.settings.value("voice_model_path", "", type=str)
        self.conversation_language = self.settings.value(
            "conversation_language", "en", type=str
        )

        self.voice_rate = self.settings.value("voice_rate", 175, type=int)
        self.voice_volume = self.settings.value(
            "voice_volume", 100, type=int
        )

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.setStyleSheet("""
            QWidget {
                color: #F1F1F5;
                font-family: 'Segoe UI';
                font-size: 10pt;
            }
            #panel {
                background: #17171D;
                border: 1px solid #383842;
                border-radius: 20px;
            }
            #header {
                background: #202029;
                border-radius: 14px;
            }
            #title {
                font-size: 15pt;
                font-weight: 700;
                color: white;
            }
            #subtitle {
                color: #9292A3;
                font-size: 8pt;
            }
            #userBubble {
                background: #35305C;
                border-radius: 13px;
            }
            #assistantBubble {
                background: #262630;
                border-radius: 13px;
            }
            QLineEdit, QComboBox {
                background: #25252F;
                border: 1px solid #42424E;
                border-radius: 10px;
                padding: 9px;
                color: white;
            }
            QComboBox QAbstractItemView {
                background: #25252F;
                color: white;
                selection-background-color: #7659DB;
            }
            QLineEdit:focus, QComboBox:focus {
                border: 1px solid #9B83FF;
            }
            QPushButton {
                background: #7659DB;
                border: none;
                border-radius: 12px;
                padding: 9px 14px;
                color: white;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #896EF0;
            }
            QPushButton:disabled {
                background: #484451;
                color: #AAAAAA;
            }
            #closeButton, #settingsButton {
                background: transparent;
                color: #AAAAAA;
                padding: 5px 9px;
            }
            #closeButton {
                font-size: 15pt;
            }
            #closeButton:hover {
                background: #493039;
                color: white;
            }
            #settingsButton:hover {
                background: #35305C;
                color: white;
            }
            #micButton {
                background: #35305C;
                font-size: 15pt;
                padding: 8px 12px;
            }
            #settingsPanel {
                background: #202029;
                border: 1px solid #383842;
                border-radius: 13px;
            }
            QSlider::groove:horizontal {
                height: 5px;
                background: #454552;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #A895FF;
                width: 14px;
                margin: -5px 0;
                border-radius: 7px;
            }
            QScrollArea {
                border: none;
                background: transparent;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 5px;
            }
            QScrollBar::handle:vertical {
                background: #555563;
                border-radius: 2px;
            }
        """)

        self.build_orb()
        self.build_panel()
        self.show_orb()
        self.load_piper_voices()
        self.create_session()

    # --------------------------------------------------
    # ORB
    # --------------------------------------------------

    def build_orb(self):
        self.orb = QPushButton("S", self)
        self.orb.setFixedSize(64, 64)
        self.orb.setStyleSheet("""
            QPushButton {
                background: qradialgradient(
                    cx:0.35, cy:0.3, radius:0.9,
                    stop:0 #A895FF,
                    stop:0.5 #7052D5,
                    stop:1 #32245E
                );
                border: 2px solid #B9A9FF;
                border-radius: 32px;
                color: white;
                font-size: 23pt;
                font-weight: bold;
            }
            QPushButton:hover {
                border: 3px solid #D4C9FF;
            }
        """)

        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(30)
        shadow.setColor(QColor(115, 82, 230, 170))
        shadow.setOffset(0, 0)
        self.orb.setGraphicsEffect(shadow)
        self.orb.clicked.connect(self.expand)

    # --------------------------------------------------
    # PANEL
    # --------------------------------------------------

    def build_panel(self):
        self.panel = QFrame()
        self.panel.setObjectName("panel")
        self.panel.setFixedSize(430, 690)

        root = QVBoxLayout(self.panel)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(65)

        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 5, 10, 5)

        title_layout = QVBoxLayout()
        title = QLabel("SPECTRE")
        title.setObjectName("title")
        subtitle = QLabel("Your local digital assistant")
        subtitle.setObjectName("subtitle")
        title_layout.addWidget(title)
        title_layout.addWidget(subtitle)
        header_layout.addLayout(title_layout)
        header_layout.addStretch()

        self.settings_button = QPushButton("⚙")
        self.settings_button.setObjectName("settingsButton")
        self.settings_button.setToolTip("Voice settings")
        self.settings_button.clicked.connect(self.toggle_settings)
        header_layout.addWidget(self.settings_button)

        self.close_button = QPushButton("×")
        self.close_button.setObjectName("closeButton")
        self.close_button.clicked.connect(self.collapse)
        header_layout.addWidget(self.close_button)
        root.addWidget(header)

        self.settings_panel = self.build_settings_panel()
        self.settings_panel.hide()
        root.addWidget(self.settings_panel)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)

        self.chat_container = QWidget()
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.chat_layout.setSpacing(12)

        self.scroll.setWidget(self.chat_container)
        root.addWidget(self.scroll, 1)

        input_layout = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask Spectre anything...")
        self.input.returnPressed.connect(self.send_message)

        self.mic_button = QPushButton("🎙")
        self.mic_button.setObjectName("micButton")
        self.mic_button.setToolTip("Click to speak; click again to finish early")
        self.mic_button.clicked.connect(self.start_listening)

        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self.send_message)

        input_layout.addWidget(self.input, 1)
        input_layout.addWidget(self.mic_button)
        input_layout.addWidget(self.send_button)
        root.addLayout(input_layout)

        self.status_label = QLabel("LOCAL AI  •  VOICE READY")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setStyleSheet("color: #777787; font-size: 8pt;")
        root.addWidget(self.status_label)

    # --------------------------------------------------
    # VOICE SETTINGS
    # --------------------------------------------------

    def build_settings_panel(self):
        panel = QFrame()
        panel.setObjectName("settingsPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(13, 11, 13, 11)
        layout.setSpacing(7)

        heading = QLabel("VOICE SETTINGS")
        heading.setStyleSheet("font-weight: 700; color: #C7BAFF;")
        layout.addWidget(heading)

        layout.addWidget(QLabel("Conversation language"))
        self.language_combo = QComboBox()
        self.language_combo.addItem("English", "en")
        self.language_combo.addItem("हिन्दी", "hi")
        current_language_index = self.language_combo.findData(
            self.settings.value("conversation_language", "en", type=str)
        )
        self.language_combo.setCurrentIndex(max(0, current_language_index))
        self.language_combo.currentIndexChanged.connect(
            self.language_changed
        )
        layout.addWidget(self.language_combo)

        layout.addWidget(QLabel("Neural voice model"))
        self.voice_combo = QComboBox()
        self.voice_combo.currentIndexChanged.connect(self.voice_changed)
        layout.addWidget(self.voice_combo)

        self.rate_value_label = QLabel()
        layout.addWidget(self.rate_value_label)
        self.rate_slider = QSlider(Qt.Orientation.Horizontal)
        self.rate_slider.setRange(120, 230)
        self.rate_slider.setValue(max(120, min(230, self.voice_rate)))
        self.rate_slider.valueChanged.connect(self.rate_changed)
        layout.addWidget(self.rate_slider)

        self.volume_value_label = QLabel()
        layout.addWidget(self.volume_value_label)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(max(0, min(100, self.voice_volume)))
        self.volume_slider.valueChanged.connect(self.volume_changed)
        layout.addWidget(self.volume_slider)

        note = QLabel(
            "Piper runs locally. Add more Piper .onnx voice models to "
            "the models/piper folder to make them selectable here."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #9292A3; font-size: 8pt;")
        layout.addWidget(note)

        buttons = QHBoxLayout()
        self.preview_button = QPushButton("Preview voice")
        self.preview_button.clicked.connect(self.preview_voice)
        self.reset_button = QPushButton("Reset")
        self.reset_button.clicked.connect(self.reset_voice_settings)
        buttons.addWidget(self.preview_button)
        buttons.addWidget(self.reset_button)
        layout.addLayout(buttons)

        self.update_voice_labels()
        return panel

    def load_piper_voices(self):
        PIPER_MODELS_DIR.mkdir(parents=True, exist_ok=True)
        self.available_voices = []

        for model_path in sorted(PIPER_MODELS_DIR.glob("*.onnx")):
            config_path = Path(str(model_path) + ".json")
            if config_path.is_file():
                self.available_voices.append({
                    "name": model_path.stem.replace("_", " "),
                    "path": str(model_path)
                })

        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        for voice in self.available_voices:
            self.voice_combo.addItem(voice["name"], voice["path"])

        selected_index = self.voice_combo.findData(self.voice_model_path)
        selected_voice_name = Path(self.voice_model_path).name
        voice_matches_language = (
            selected_voice_name.startswith("hi_IN-")
            if self.conversation_language == "hi"
            else selected_voice_name.startswith("en_")
        )
        if selected_index < 0 or not voice_matches_language:
            selected_index = self.find_voice_for_language(
                self.conversation_language
            )
        if selected_index < 0 and self.available_voices:
            selected_index = 0
        if selected_index >= 0:
            self.voice_combo.setCurrentIndex(selected_index)
            self.voice_model_path = self.voice_combo.currentData()
            self.settings.setValue("voice_model_path", self.voice_model_path)
        else:
            self.voice_combo.addItem("No Piper voices found", "")
            self.voice_model_path = ""

        self.voice_combo.blockSignals(False)

    def find_voice_for_language(self, language):
        prefix = "hi_IN-" if language == "hi" else "en_"
        for index, voice in enumerate(self.available_voices):
            if Path(voice["path"]).name.startswith(prefix):
                return index
        return -1

    def language_changed(self):
        self.conversation_language = (
            self.language_combo.currentData() or "en"
        )
        self.settings.setValue(
            "conversation_language", self.conversation_language
        )

        # Switch to a matching neural voice when one is installed.
        index = self.find_voice_for_language(self.conversation_language)
        if index >= 0:
            self.voice_combo.setCurrentIndex(index)

        language_name = (
            "Hindi" if self.conversation_language == "hi" else "English"
        )
        self.status_label.setText(f"{language_name.upper()} MODE SELECTED")

    def voice_changed(self):
        self.voice_model_path = self.voice_combo.currentData() or ""
        self.settings.setValue("voice_model_path", self.voice_model_path)

    def rate_changed(self, value):
        self.voice_rate = value
        self.settings.setValue("voice_rate", value)
        self.update_voice_labels()

    def volume_changed(self, value):
        self.voice_volume = value
        self.settings.setValue("voice_volume", value)
        self.update_voice_labels()

    def update_voice_labels(self):
        if hasattr(self, "rate_value_label"):
            self.rate_value_label.setText(
                f"Speaking speed: {self.voice_rate}"
            )
        if hasattr(self, "volume_value_label"):
            self.volume_value_label.setText(
                f"Volume: {self.voice_volume}%"
            )

    def toggle_settings(self):
        self.settings_panel.setVisible(not self.settings_panel.isVisible())

    def preview_voice(self):
        if self.conversation_language == "hi":
            self.speak("नमस्ते! मैं स्पेक्टर हूँ। मेरी आवाज़ कैसी लगती है?")
        else:
            self.speak("Hello! I'm Spectre. This is how my voice sounds.")

    def reset_voice_settings(self):
        self.voice_rate = 175
        self.voice_volume = 100
        self.settings.setValue("voice_rate", self.voice_rate)
        self.settings.setValue("voice_volume", self.voice_volume)

        if self.available_voices:
            self.voice_combo.setCurrentIndex(0)
            self.voice_model_path = self.voice_combo.currentData() or ""
            self.settings.setValue("voice_model_path", self.voice_model_path)

        self.rate_slider.setValue(self.voice_rate)
        self.volume_slider.setValue(self.voice_volume)
        self.update_voice_labels()

    # --------------------------------------------------
    # POSITIONING
    # --------------------------------------------------

    def position_window(self, width, height):
        if self.saved_position is not None:
            self.move(self.saved_position)
            return

        screen = QApplication.primaryScreen()
        area = screen.availableGeometry()
        self.setGeometry(
            area.right() - width - 25,
            area.bottom() - height - 25,
            width,
            height
        )

    def show_orb(self):
        self.panel.hide()
        self.orb.show()
        self.setFixedSize(64, 64)
        self.position_window(64, 64)
        self.expanded = False
        self.show()

    def expand(self):
        self.orb.hide()
        self.setFixedSize(430, 690)
        self.position_window(430, 690)
        self.panel.setParent(self)
        self.panel.move(0, 0)
        self.panel.show()
        self.expanded = True
        self.input.setFocus()

    def collapse(self):
        self.panel.hide()
        self.show_orb()

    # --------------------------------------------------
    # DRAGGING
    # --------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_position = (
                event.globalPosition().toPoint()
                - self.frameGeometry().topLeft()
            )

    def mouseMoveEvent(self, event):
        if (
            self.drag_position is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self.move(
                event.globalPosition().toPoint() - self.drag_position
            )

    def mouseReleaseEvent(self, event):
        if self.drag_position is not None:
            self.saved_position = self.pos()

        self.drag_position = None
    # --------------------------------------------------
    # CHAT DISPLAY
    # --------------------------------------------------

    def add_message(self, message, is_user=False):
        bubble = ChatBubble(message, is_user)
        bubble.setMaximumWidth(340)
        bubble.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Minimum
        )

        row = QHBoxLayout()
        if is_user:
            row.addStretch()
            row.addWidget(bubble)
        else:
            row.addWidget(bubble)
            row.addStretch()

        self.chat_layout.addLayout(row)
        QTimer.singleShot(
            100,
            lambda: self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().maximum()
            )
        )

    # --------------------------------------------------
    # SESSION
    # --------------------------------------------------

    def create_session(self):
        self.start_request(
            f"/sessions?language={self.conversation_language}",
            {},
            self.session_created
        )

    def session_created(self, data):
        self.session_id = data.get("session_id")
        if not self.session_id:
            self.add_message("I couldn't create a conversation session.")
            return
        self.add_message("Hey! I'm Spectre. What can I help you with?")

    # --------------------------------------------------
    # SEND MESSAGE
    # --------------------------------------------------

    def send_message(self):
        text = self.input.text().strip()
        if not text or not self.session_id:
            return

        if self.backend_worker and self.backend_worker.isRunning():
            return

        self.input.clear()
        self.add_message(text, True)
        self.input.setEnabled(False)
        self.send_button.setEnabled(False)
        self.mic_button.setEnabled(False)

        self.start_request(
            "/assistant",
            {
                "text": text,
                "language": self.conversation_language,
                "session_id": self.session_id
            },
            self.message_received
        )

    def message_received(self, data):
        self.input.setEnabled(True)
        self.send_button.setEnabled(True)
        self.mic_button.setEnabled(True)
        self.mic_button.setText("🎙")
        self.mic_button.setToolTip(
            "Click to speak; click again to finish early"
        )

        # App launching must happen in this Windows desktop process,
        # not inside the Docker backend.
        if data.get("status") == "app_launch":
            app_name = data.get("app_name", "")
            try:
                launch_result = launch_application(app_name)
                reply = launch_result.get(
                    "message",
                    f"I couldn't launch {app_name or 'that application'}."
                )
            except Exception as error:
                reply = f"Couldn't launch {app_name}: {error}"

            self.add_message(reply)
            self.input.setFocus()
            self.speak(reply)
            return

        reply = data.get("reply", "I couldn't generate a response.")
        self.add_message(reply)
        self.input.setFocus()
        self.speak(reply)

    # --------------------------------------------------
    # MICROPHONE
    # --------------------------------------------------

    def start_listening(self):
        if self.speech_worker and self.speech_worker.isRunning():
            # A second mic click manually ends the current recording.
            self.status_label.setText("FINALIZING YOUR SPEECH...")
            self.mic_button.setEnabled(False)
            self.speech_worker.stop()
            return

        # Whisper downloads its model on first use and caches it locally.
        # Subsequent recognition runs offline.

        if self.backend_worker and self.backend_worker.isRunning():
            return

        # Speaking should never block the user. A mic press interrupts it.
        if self.tts_worker and self.tts_worker.isRunning():
            self.status_label.setText("INTERRUPTING SPEECH...")
            self.mic_button.setEnabled(False)
            self.tts_worker.cancel()
            QTimer.singleShot(120, self.start_listening)
            return

        self.input.setEnabled(False)
        self.send_button.setEnabled(False)
        self.mic_button.setEnabled(True)
        self.mic_button.setText("■")
        self.mic_button.setToolTip("Click to stop listening")
        self.status_label.setText("🎙 LISTENING — SPEAK NOW")

        self.speech_worker = SpeechWorker(self.conversation_language)
        self.speech_worker.recognized.connect(self.speech_received)
        self.speech_worker.failed.connect(self.speech_failed)
        self.speech_worker.start()

    def speech_received(self, text):
        self.status_label.setText("PROCESSING VOICE...")
        self.input.setEnabled(True)
        self.send_button.setEnabled(True)
        self.mic_button.setEnabled(True)
        self.mic_button.setText("🎙")
        self.mic_button.setToolTip(
            "Click to speak; click again to finish early"
        )
        self.input.setText(text)
        self.send_message()

    def speech_failed(self, error):
        self.status_label.setText("LOCAL AI  •  VOICE READY")
        self.input.setEnabled(True)
        self.send_button.setEnabled(True)
        self.mic_button.setEnabled(True)
        self.mic_button.setText("🎙")
        self.mic_button.setToolTip(
            "Click to speak; click again to finish early"
        )
        self.add_message(error)

    # --------------------------------------------------
    # TEXT TO SPEECH
    # --------------------------------------------------

    def speak(self, text):
        if not text.strip():
            return
        if self.tts_worker and self.tts_worker.isRunning():
            return

        self.status_label.setText("SPECTRE IS SPEAKING...")
        if not self.voice_model_path:
            self.add_message(
                "No Piper voice is selected. Check desktop/models/piper."
            )
            return

        self.tts_worker = SpeechOutputWorker(
            text,
            model_path=self.voice_model_path,
            rate=self.voice_rate,
            volume=self.voice_volume / 100.0
        )
        self.tts_worker.finished_speaking.connect(self.speech_finished)
        self.tts_worker.failed.connect(self.speech_failed)
        self.tts_worker.start()

    def speech_finished(self):
        if self.speech_worker and self.speech_worker.isRunning():
            self.status_label.setText("🎙 LISTENING — SPEAK NOW")
        else:
            self.status_label.setText("LOCAL AI  •  VOICE READY")

    # --------------------------------------------------
    # NETWORK
    # --------------------------------------------------

    def start_request(self, endpoint, payload, success_callback):
        if self.backend_worker and self.backend_worker.isRunning():
            return

        self.backend_worker = BackendWorker(endpoint, payload)
        self.backend_worker.finished.connect(success_callback)
        self.backend_worker.failed.connect(self.request_failed)
        self.backend_worker.start()

    def request_failed(self, error):
        self.input.setEnabled(True)
        self.send_button.setEnabled(True)
        self.mic_button.setEnabled(True)
        self.add_message(f"Sorry, something went wrong:\n{error}")

    # --------------------------------------------------
    # CLOSE
    # --------------------------------------------------

    def closeEvent(self, event):
        workers = [
            self.backend_worker,
            self.speech_worker,
            self.tts_worker
        ]
        for worker in workers:
            if worker and worker.isRunning():
                worker.wait(2000)
        event.accept()


# --------------------------------------------------
# APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Spectre")
    spectre = SpectreWindow()
    spectre.show()
    sys.exit(app.exec())
