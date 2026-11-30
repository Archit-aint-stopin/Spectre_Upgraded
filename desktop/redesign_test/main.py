"""
Spectre desktop assistant: holographic Core redesign.

This file is the application controller. It keeps every behaviour of the
original desktop/main.py (session, messaging, app launching, offline speech
in/out, language + voice settings, document-permission replies) and connects
them to the new UI:

    workers.py                 BackendWorker, SpeechWorker, SpeechOutputWorker
    ui/neural_sphere.py        animated sphere + state badge
    ui/floating_orb.py         minimized orb
    ui/core_window.py          main Core window + toolbar
    ui/conversation_view.py    history / text input view
    ui/settings_view.py        voice + language settings
    ui/theme.py, ui/icons.py   look and feel

The backend API contract is untouched.
"""

import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QSettings, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog

from app_launcher import launch_application
from workers import (
    PIPER_MODELS_DIR,
    BackendWorker,
    SpeechOutputWorker,
    SpeechWorker,
)
from ui.core_window import (
    MIN_HEIGHT, MIN_WIDTH, VIEW_CONVERSATION, CoreWindow,
)
from ui.floating_orb import ORB_SIZE, FloatingOrb
from ui.neural_sphere import CoreState
from ui.theme import APP_STYLESHEET

DEFAULT_RATE = 175
DEFAULT_VOLUME = 100
GREETING = "Hey! I'm Spectre. What can I help you with?"
SUPPORTED_LANGUAGES = ("en", "hi")


class SpectreController(QObject):
    def __init__(self):
        super().__init__()

        self.settings = QSettings("Spectre", "DesktopAssistant")
        self.session_id = None
        self.backend_worker = None
        self.history_worker = None
        self.folder_status_worker = None
        self._folders_paused = False
        self.speech_worker = None
        self.tts_worker = None

        self.expanded = False
        self.available_voices = []
        self.voice_model_path = self.settings.value(
            "voice_model_path", "", type=str
        )
        language = self.settings.value("conversation_language", "en", type=str)
        self.conversation_language = (
            language if language in SUPPORTED_LANGUAGES else "en"
        )
        self.voice_rate = self.settings.value(
            "voice_rate", DEFAULT_RATE, type=int
        )
        self.voice_volume = self.settings.value(
            "voice_volume", DEFAULT_VOLUME, type=int
        )

        # Live activity flags. The sphere state is derived from these, so it
        # can only change when something real happens.
        self._mic_phase = ""          # "", "listening", "transcribing"
        self._mic_blocked = False     # finalizing / interrupting speech
        self._request_phase = ""      # "", "THINKING", "CONNECTING"
        self._tts_phase = ""          # "", "preparing", "speaking"
        self._mic_level = 0.0
        self._mic_level_time = 0.0
        self._persisted_count = 0     # messages the backend has saved for us
        self._shutting_down = False

        self.orb = FloatingOrb()
        self.core = CoreWindow()

        self._wire_ui()
        self.core.set_level_provider(self.current_level)
        self.orb.set_level_provider(self.current_level)

        settings_view = self.core.settings_view
        settings_view.set_rate(self.voice_rate)
        settings_view.set_volume(self.voice_volume)
        self.core.set_language(self.conversation_language)

        self.load_piper_voices()
        self.refresh_state()
        self.sync_controls()
        self.show_orb()
        self.create_session()

    # --------------------------------------------------
    # WIRING
    # --------------------------------------------------

    def _wire_ui(self):
        self.orb.clicked.connect(self.expand)
        self.orb.moved.connect(self.orb_moved)
        self.orb.quit_requested.connect(QApplication.quit)

        core = self.core
        core.minimize_requested.connect(self.collapse)
        core.close_requested.connect(QApplication.quit)
        core.send_requested.connect(self.send_message)
        core.mic_requested.connect(self.start_listening)
        core.language_selected.connect(self.set_language)
        core.conversation_opened.connect(self.refresh_history)

        view = core.settings_view
        view.language_changed.connect(self.set_language)
        view.voice_changed.connect(self.voice_changed)
        view.rate_changed.connect(self.rate_changed)
        view.volume_changed.connect(self.volume_changed)
        view.preview_requested.connect(self.preview_voice)
        view.reset_requested.connect(self.reset_voice_settings)
        view.folder_add_requested.connect(self.add_authorized_folder)
        view.folder_remove_requested.connect(self.remove_authorized_folder)
        view.folder_monitor_toggle_requested.connect(self.toggle_folder_monitoring)
        view.folder_rescan_requested.connect(self.rescan_authorized_folders)
        self.refresh_folder_access()

    # --------------------------------------------------
    # LOCAL DOCUMENT FOLDER PERMISSIONS
    # --------------------------------------------------

    def refresh_folder_access(self):
        worker = BackendWorker("/files/folders", method="GET")
        self.folder_status_worker = worker
        worker.finished.connect(self.folder_access_loaded)
        worker.failed.connect(lambda error: self.core.settings_view.folder_status.setText(
            f"Backend unavailable: {error}"
        ))
        worker.start()

    def folder_access_loaded(self, data):
        self._folders_paused = bool(data.get("paused", False))
        self.core.settings_view.set_authorized_folders(
            data.get("folders", []),
            self._folders_paused,
            data.get("indexed_count", 0),
        )

    def add_authorized_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self.core, "Choose a folder Spectre can access"
        )
        if folder:
            self.start_request(
                "/files/folders", {"path": folder},
                self.folder_operation_finished, phase="INDEXING",
            )

    def remove_authorized_folder(self, folder):
        self.start_request(
            "/files/folders/remove", {"path": folder},
            self.folder_operation_finished, phase="UPDATING",
        )

    def toggle_folder_monitoring(self):
        endpoint = (
            "/files/folders/resume" if getattr(self, "_folders_paused", False)
            else "/files/folders/pause"
        )
        self.start_request(
            endpoint, {}, self.folder_operation_finished, phase="UPDATING"
        )

    def rescan_authorized_folders(self):
        self.start_request(
            "/files/folders/rescan", {},
            self.folder_operation_finished, phase="INDEXING",
        )

    def folder_operation_finished(self, data):
        self._request_phase = ""
        self.folder_access_loaded(data)
        self.refresh_state()
        self.sync_controls()

    # --------------------------------------------------
    # SPHERE STATE (derived from real events)
    # --------------------------------------------------

    def refresh_state(self):
        if self._mic_phase == "listening":
            state, text = CoreState.LISTENING, "LISTENING"
        elif self._mic_phase == "transcribing":
            state, text = CoreState.THINKING, "TRANSCRIBING"
        elif self._request_phase:
            state, text = CoreState.THINKING, self._request_phase
        elif self._tts_phase == "preparing":
            state, text = CoreState.SPEAKING, "PREPARING VOICE"
        elif self._tts_phase == "speaking":
            state, text = CoreState.SPEAKING, "SPEAKING"
        else:
            state, text = CoreState.IDLE, "IDLE"
        self.core.set_state(state, text)
        self.orb.set_state(state)

    def current_level(self):
        """Audio level 0..1 sampled by the sphere every frame."""
        if self._mic_phase == "listening":
            age = time.perf_counter() - self._mic_level_time
            return self._mic_level * max(0.0, 1.0 - age / 0.35)
        if self._tts_phase == "speaking" and self.tts_worker is not None:
            return self.tts_worker.current_level()
        return 0.0

    def sync_controls(self):
        busy = bool(self._request_phase)
        listening = self._mic_phase == "listening"

        if busy:
            placeholder = "Spectre is thinking…"
        elif self._mic_phase:
            placeholder = "Listening…" if listening else "Transcribing…"
        else:
            placeholder = None
        self.core.set_input_enabled(
            not (busy or self._mic_phase), placeholder
        )

        if self._mic_blocked:
            # Finalizing a recording, or interrupting speech: not clickable.
            self.core.set_mic_mode("disabled")
        elif listening:
            self.core.set_mic_mode("listening")
        elif busy or self._mic_phase:
            self.core.set_mic_mode("disabled")
        else:
            self.core.set_mic_mode("idle")

    # --------------------------------------------------
    # ORB / CORE WINDOW + POSITIONING
    # --------------------------------------------------

    @staticmethod
    def _visible_enough(rect):
        for screen in QGuiApplication.screens():
            overlap = screen.availableGeometry().intersected(rect)
            if overlap.width() >= 80 and overlap.height() >= 60:
                return True
        return False

    def _orb_position(self):
        if (
            self.settings.contains("orb_x")
            and self.settings.contains("orb_y")
        ):
            point = QPoint(
                self.settings.value("orb_x", 0, type=int),
                self.settings.value("orb_y", 0, type=int),
            )
            if self._visible_enough(QRect(point, self.orb.size())):
                return point

        area = QGuiApplication.primaryScreen().availableGeometry()
        return QPoint(
            area.right() - ORB_SIZE - 24,
            area.bottom() - ORB_SIZE - 24,
        )

    def orb_moved(self, position):
        self.settings.setValue("orb_x", position.x())
        self.settings.setValue("orb_y", position.y())

    def _core_geometry(self):
        keys = ("core_x", "core_y", "core_w", "core_h")
        if all(self.settings.contains(key) for key in keys):
            rect = QRect(
                self.settings.value("core_x", 0, type=int),
                self.settings.value("core_y", 0, type=int),
                max(MIN_WIDTH, self.settings.value("core_w", 0, type=int)),
                max(MIN_HEIGHT, self.settings.value("core_h", 0, type=int)),
            )
            if self._visible_enough(rect):
                return rect

        screen = (
            QGuiApplication.screenAt(self.orb.geometry().center())
            or QGuiApplication.primaryScreen()
        )
        area = screen.availableGeometry()
        width = max(MIN_WIDTH, min(1120, int(area.width() * 0.72)))
        height = max(MIN_HEIGHT, min(700, int(area.height() * 0.78)))
        return QRect(
            area.x() + (area.width() - width) // 2,
            area.y() + (area.height() - height) // 2,
            width,
            height,
        )

    def _save_core_geometry(self):
        geometry = self.core.geometry()
        self.settings.setValue("core_x", geometry.x())
        self.settings.setValue("core_y", geometry.y())
        self.settings.setValue("core_w", geometry.width())
        self.settings.setValue("core_h", geometry.height())

    def show_orb(self):
        self.core.hide()
        self.orb.move(self._orb_position())
        self.orb.show()
        self.expanded = False

    def expand(self):
        self.orb.hide()
        self.core.setGeometry(self._core_geometry())
        self.core.show()
        self.core.raise_()
        self.core.activateWindow()
        self.expanded = True
        self.refresh_state()

    def collapse(self):
        if self.core.isVisible():
            self._save_core_geometry()
        self.show_orb()

    # --------------------------------------------------
    # VOICE SETTINGS
    # --------------------------------------------------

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

        selected_index = -1
        for index, voice in enumerate(self.available_voices):
            if voice["path"] == self.voice_model_path:
                selected_index = index
                break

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
            self.voice_model_path = self.available_voices[selected_index]["path"]
            self.settings.setValue("voice_model_path", self.voice_model_path)
        else:
            self.voice_model_path = ""

        self.core.settings_view.set_voices(
            self.available_voices, self.voice_model_path
        )

    def find_voice_for_language(self, language):
        prefix = "hi_IN-" if language == "hi" else "en_"
        for index, voice in enumerate(self.available_voices):
            if Path(voice["path"]).name.startswith(prefix):
                return index
        return -1

    def set_language(self, code):
        if code not in SUPPORTED_LANGUAGES:
            return
        changed = code != self.conversation_language
        self.conversation_language = code
        self.settings.setValue("conversation_language", code)
        self.core.set_language(code)

        # Switch to a matching neural voice when one is installed.
        index = self.find_voice_for_language(code)
        if index >= 0:
            self.voice_model_path = self.available_voices[index]["path"]
            self.settings.setValue("voice_model_path", self.voice_model_path)
            self.core.settings_view.set_voice(self.voice_model_path)

        if changed:
            name = "Hindi" if code == "hi" else "English"
            self.core.set_caption("LANGUAGE", f"{name} mode selected.")

    def voice_changed(self, path):
        self.voice_model_path = path or ""
        self.settings.setValue("voice_model_path", self.voice_model_path)

    def rate_changed(self, value):
        self.voice_rate = value
        self.settings.setValue("voice_rate", value)

    def volume_changed(self, value):
        self.voice_volume = value
        self.settings.setValue("voice_volume", value)

    def preview_voice(self):
        if self.conversation_language == "hi":
            self.speak("नमस्ते! मैं स्पेक्टर हूँ। मेरी आवाज़ कैसी लगती है?")
        else:
            self.speak("Hello! I'm Spectre. This is how my voice sounds.")

    def reset_voice_settings(self):
        self.voice_rate = DEFAULT_RATE
        self.voice_volume = DEFAULT_VOLUME
        self.settings.setValue("voice_rate", self.voice_rate)
        self.settings.setValue("voice_volume", self.voice_volume)

        if self.available_voices:
            index = self.find_voice_for_language(self.conversation_language)
            if index < 0:
                index = 0
            self.voice_model_path = self.available_voices[index]["path"]
            self.settings.setValue("voice_model_path", self.voice_model_path)
            self.core.settings_view.set_voice(self.voice_model_path)

        self.core.settings_view.set_rate(self.voice_rate)
        self.core.settings_view.set_volume(self.voice_volume)

    # --------------------------------------------------
    # SESSION
    # --------------------------------------------------

    def create_session(self):
        self.start_request(
            f"/sessions?language={self.conversation_language}",
            {},
            self.session_created,
            phase="CONNECTING",
        )

    def session_created(self, data):
        self._request_phase = ""
        self.session_id = data.get("session_id")
        if not self.session_id:
            self.notify("I couldn't create a conversation session.")
        else:
            self.core.add_message(GREETING, "assistant")
            self.core.set_caption("SPECTRE", GREETING)
        self.refresh_state()
        self.sync_controls()

    def notify(self, text):
        """Show an error/notice in the Core caption and the transcript."""
        self.core.add_message(text, "notice")
        self.core.set_caption("NOTICE", text)

    # --------------------------------------------------
    # SEND MESSAGE
    # --------------------------------------------------

    def send_message(self, text):
        text = (text or "").strip()
        if not text:
            return

        if not self.session_id:
            # The backend wasn't reachable at start-up. Try again now.
            self.notify("Not connected to Spectre's backend yet. Reconnecting…")
            self.create_session()
            return

        if self.backend_worker and self.backend_worker.isRunning():
            return

        # A new request interrupts any speech still playing.
        if self.tts_worker and self.tts_worker.isRunning():
            self.cancel_speech()

        self.core.clear_input()
        self.core.add_message(text, "user")
        self.core.set_caption("YOU", text)
        self._persisted_count += 1

        self.start_request(
            "/assistant",
            {
                "text": text,
                "language": self.conversation_language,
                "session_id": self.session_id
            },
            self.message_received,
            phase="THINKING",
        )

    def message_received(self, data):
        self._request_phase = ""
        self._persisted_count += 1
        status = data.get("status")

        # App launching must happen in this Windows desktop process,
        # not inside the Docker backend.
        if status == "app_launch":
            app_name = data.get("app_name", "")
            try:
                launch_result = launch_application(app_name)
                reply = launch_result.get(
                    "message",
                    f"I couldn't launch {app_name or 'that application'}."
                )
            except Exception as error:
                reply = f"Couldn't launch {app_name}: {error}"
        else:
            reply = data.get("reply", "I couldn't generate a response.")

        self.update_document_chip(status, data)
        self.core.add_message(reply, "assistant")
        self.core.set_caption("SPECTRE", reply)
        self.core.focus_input()
        self.refresh_state()
        self.sync_controls()
        self.speak(reply)

    def update_document_chip(self, status, data):
        """
        Mirror the backend's document-permission state without implying a
        document was read before approval.
        """
        name = data.get("document_name", "")
        if status == "awaiting_document_permission":
            self.core.set_document_chip(
                f"PERMISSION NEEDED  ·  {name}  ·  NOT READ"
            )
        elif status in ("document_approved", "document_answered"):
            self.core.set_document_chip(f"DOCUMENT OPEN  ·  {name}")
        elif status in (
            "document_closed",
            "document_permission_denied",
            "file_not_found",
            "clarifying",
        ):
            self.core.set_document_chip("")

    # --------------------------------------------------
    # HISTORY (same session, via the existing endpoint)
    # --------------------------------------------------

    def refresh_history(self):
        """
        Reconcile the transcript with the backend for this session. If the
        backend holds more messages than this window recorded (for example a
        reply saved after a client-side timeout), rebuild from the backend.
        """
        if not self.session_id:
            return
        if self.history_worker and self.history_worker.isRunning():
            return

        self.history_worker = BackendWorker(
            f"/sessions/{self.session_id}", method="GET"
        )
        self.history_worker.finished.connect(self.history_loaded)
        self.history_worker.failed.connect(self.history_failed)
        self.history_worker.start()

    def history_failed(self, _error):
        pass  # The local transcript is still valid; stay quiet.

    def history_loaded(self, data):
        if self._request_phase:
            return

        entries = []
        for item in data.get("messages") or []:
            if not isinstance(item, dict):
                continue
            role = item.get("role") or item.get("sender")
            text = (
                item.get("content")
                or item.get("text")
                or item.get("message")
            )
            if role in ("user", "assistant") and text:
                entries.append((role, str(text)))

        if not entries or len(entries) <= self._persisted_count:
            return

        self.core.clear_messages()
        self.core.add_message(GREETING, "assistant")
        for role, text in entries:
            self.core.add_message(text, role)
        self._persisted_count = len(entries)

    # --------------------------------------------------
    # MICROPHONE
    # --------------------------------------------------

    def start_listening(self):
        if self.speech_worker and self.speech_worker.isRunning():
            if self._mic_phase == "listening":
                # A second mic click manually ends the current recording.
                self._mic_blocked = True
                self.core.set_caption("", "Finalizing your speech…")
                self.sync_controls()
                self.speech_worker.stop()
            return

        # Whisper downloads its model on first use and caches it locally.
        # Subsequent recognition runs offline.

        if self.backend_worker and self.backend_worker.isRunning():
            self._mic_blocked = False
            self.sync_controls()
            return

        # Speaking should never block the user. A mic press interrupts it.
        if self.tts_worker and self.tts_worker.isRunning():
            self._mic_blocked = True
            self.core.set_caption("", "Interrupting speech…")
            self.cancel_speech()
            self.sync_controls()
            QTimer.singleShot(120, self.start_listening)
            return

        self._mic_blocked = False
        self._mic_phase = "listening"
        self._mic_level = 0.0
        self._mic_level_time = time.perf_counter()
        self.core.set_caption("", "Listening — speak now.")

        self.speech_worker = SpeechWorker(self.conversation_language)
        self.speech_worker.recognized.connect(self.speech_received)
        self.speech_worker.failed.connect(self.speech_failed)
        self.speech_worker.level.connect(self.mic_level_received)
        self.speech_worker.transcribing.connect(self.mic_transcribing)
        self.speech_worker.start()

        self.refresh_state()
        self.sync_controls()

    def mic_level_received(self, value):
        self._mic_level = value
        self._mic_level_time = time.perf_counter()

    def mic_transcribing(self):
        if self._mic_phase == "listening":
            self._mic_phase = "transcribing"
            self.core.set_caption("", "Transcribing…")
            self.refresh_state()
            self.sync_controls()

    def _mic_finished(self):
        self._mic_phase = ""
        self._mic_blocked = False
        self._mic_level = 0.0

    def speech_received(self, text):
        self._mic_finished()
        self.refresh_state()
        self.sync_controls()
        self.core.set_caption("YOU", text)
        self.send_message(text)

    def speech_failed(self, error):
        self._mic_finished()
        self.refresh_state()
        self.sync_controls()
        self.notify(error)

    # --------------------------------------------------
    # TEXT TO SPEECH
    # --------------------------------------------------

    def speak(self, text):
        if not text.strip():
            return
        if self.tts_worker and self.tts_worker.isRunning():
            return

        if not self.voice_model_path:
            self.notify(
                "No Piper voice is selected. Check desktop/models/piper."
            )
            return

        self._tts_phase = "preparing"
        self.tts_worker = SpeechOutputWorker(
            text,
            model_path=self.voice_model_path,
            rate=self.voice_rate,
            volume=self.voice_volume / 100.0
        )
        self.tts_worker.playback_started.connect(self.tts_playback_started)
        self.tts_worker.finished_speaking.connect(self.speech_finished)
        self.tts_worker.failed.connect(self.tts_failed)
        self.tts_worker.start()
        self.refresh_state()

    def cancel_speech(self):
        if self.tts_worker is not None:
            self.tts_worker.cancel()
        self._tts_phase = ""
        self.refresh_state()

    def _is_current_tts(self):
        sender = self.sender()
        return sender is None or sender is self.tts_worker

    def tts_playback_started(self):
        if (
            self._is_current_tts()
            and self.tts_worker is not None
            and not self.tts_worker.is_cancelled()
        ):
            self._tts_phase = "speaking"
            self.refresh_state()

    def speech_finished(self):
        if not self._is_current_tts():
            return
        self._tts_phase = ""
        self.refresh_state()

    def tts_failed(self, error):
        if not self._is_current_tts():
            return
        self._tts_phase = ""
        self.refresh_state()
        self.notify(error)

    # --------------------------------------------------
    # NETWORK
    # --------------------------------------------------

    def start_request(self, endpoint, payload, success_callback, phase="THINKING"):
        if self.backend_worker and self.backend_worker.isRunning():
            return False

        self.backend_worker = BackendWorker(endpoint, payload)
        self.backend_worker.finished.connect(success_callback)
        self.backend_worker.failed.connect(self.request_failed)
        self._request_phase = phase
        self.backend_worker.start()
        self.refresh_state()
        self.sync_controls()
        return True

    def request_failed(self, error):
        self._request_phase = ""
        self.refresh_state()
        self.sync_controls()
        self.notify(f"Sorry, something went wrong:\n{error}")

    # --------------------------------------------------
    # SHUTDOWN
    # --------------------------------------------------

    def shutdown(self):
        """Called from QApplication.aboutToQuit: stop workers cleanly."""
        if self._shutting_down:
            return
        self._shutting_down = True

        if self.core.isVisible():
            self._save_core_geometry()

        if self.tts_worker and self.tts_worker.isRunning():
            self.tts_worker.cancel()
        if self.speech_worker and self.speech_worker.isRunning():
            self.speech_worker.stop()

        for worker in (
            self.tts_worker,
            self.speech_worker,
            self.backend_worker,
            self.history_worker,
            self.folder_status_worker,
        ):
            if worker and worker.isRunning():
                if not worker.wait(2000):
                    # A blocking HTTP call cannot be cancelled cooperatively;
                    # the process is exiting, so force it as a last resort.
                    worker.terminate()
                    worker.wait(500)


# --------------------------------------------------
# APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Spectre")
    app.setQuitOnLastWindowClosed(False)  # the orb and Core swap visibility
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(APP_STYLESHEET)

    controller = SpectreController()
    app.aboutToQuit.connect(controller.shutdown)
    sys.exit(app.exec())
