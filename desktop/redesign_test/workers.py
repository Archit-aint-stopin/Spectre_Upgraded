"""
Background workers for Spectre (moved verbatim from the original main.py,
with small, backwards-compatible additions marked  # NEW).

  * BackendWorker      HTTP calls to the local FastAPI backend (QThread)
  * SpeechWorker       offline microphone capture + Faster-Whisper (QThread)
  * SpeechOutputWorker offline Piper synthesis + playback (QThread)

All long-running work stays off the UI thread. Results come back to the
UI through Qt signals.
"""

import io
import os
import queue
import threading
import wave
from pathlib import Path

import numpy as np
import requests
import sounddevice as sd
from faster_whisper import WhisperModel
from piper import PiperVoice, SynthesisConfig

from PySide6.QtCore import QThread, Signal

API = os.environ.get("SPECTRE_API_URL", "http://127.0.0.1:8001").rstrip("/")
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

    def __init__(self, endpoint, payload=None, method="POST"):  # NEW: method
        super().__init__()
        self.endpoint = endpoint
        self.payload = payload or {}
        self.method = method

    def run(self):
        try:
            if self.method == "GET":                              # NEW
                response = requests.get(
                    f"{API}{self.endpoint}",
                    timeout=20
                )
            else:
                response = requests.post(
                    f"{API}{self.endpoint}",
                    json=self.payload,
                    timeout=120
                )
            response.raise_for_status()
            self.finished.emit(response.json())
        except requests.exceptions.ConnectionError:
            self.failed.emit(
                "I can't reach Spectre's local backend. Please make sure Spectre is running."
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
    level = Signal(float)        # NEW: live microphone level, 0..1
    transcribing = Signal()      # NEW: recording ended, Whisper is working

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

                    # NEW: report the real microphone level for the UI.
                    self.level.emit(min(1.0, (rms / 0.06) ** 0.6))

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

            self.transcribing.emit()                              # NEW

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
    playback_started = Signal()  # NEW: audio is now actually playing

    _ENVELOPE_HOP_SECONDS = 0.02  # NEW: 20 ms RMS windows

    def __init__(self, text, model_path, rate=175, volume=1.0):
        super().__init__()
        self.text = text
        self.model_path = str(model_path)
        self.rate = rate
        self.volume = volume
        self._cancel_event = threading.Event()
        self._playback_lock = threading.Lock()

        # NEW: playback bookkeeping used for audio-synchronised animation.
        self._stream = None
        self._playing = False
        self._position = 0            # frames handed to the sound card
        self._latency_frames = 0      # output latency, in frames
        self._envelope = np.zeros(1, dtype=np.float32)
        self._hop = 1

    def cancel(self):
        self._cancel_event.set()
        # Immediately interrupt audio already playing.
        with self._playback_lock:
            stream = self._stream
            if stream is not None:
                try:
                    stream.abort()
                except Exception:
                    pass

    def is_cancelled(self):
        return self._cancel_event.is_set()

    def current_level(self):
        """
        NEW: loudness (0..1) of the audio the speakers are playing right now,
        taken from the synthesized waveform itself (RMS per 20 ms window),
        corrected for the sound card's output latency.
        """
        if not self._playing:
            return 0.0
        index = max(0, self._position - self._latency_frames) // self._hop
        envelope = self._envelope
        if 0 <= index < len(envelope):
            return float(envelope[index])
        return 0.0

    def _build_envelope(self, audio, sample_rate):
        hop = max(1, int(sample_rate * self._ENVELOPE_HOP_SECONDS))
        windows = len(audio) // hop
        if windows <= 0:
            return np.zeros(1, dtype=np.float32), hop
        samples = audio[: windows * hop].astype(np.float32) / 32768.0
        rms = np.sqrt(np.mean(np.square(samples.reshape(windows, hop)), axis=1))
        reference = max(float(np.percentile(rms, 95)), 1e-4)
        envelope = np.clip(rms / reference, 0.0, 1.0) ** 0.8
        return envelope.astype(np.float32), hop

    def run(self):
        stream = None
        try:
            if not Path(self.model_path).is_file():
                raise FileNotFoundError(
                    f"Piper voice model not found:\n{self.model_path}"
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

            # NEW: amplitude envelope of the real synthesized audio.
            self._envelope, self._hop = self._build_envelope(
                audio, sample_rate
            )
            self._position = 0

            # NEW: play through an OutputStream so the playback position is
            # known (sd.play() gives no position). Interruption is preserved:
            # cancel() aborts the stream and the callback also checks the flag.
            done = threading.Event()

            def callback(outdata, frame_count, time_info, status):
                if self._cancel_event.is_set():
                    outdata.fill(0)
                    raise sd.CallbackStop
                start = self._position
                chunk = audio[start:start + frame_count]
                count = len(chunk)
                if count:
                    outdata[:count, 0] = chunk
                if count < frame_count:
                    outdata[count:, 0] = 0
                    self._position = len(audio)
                    raise sd.CallbackStop
                self._position = start + frame_count

            stream = sd.OutputStream(
                samplerate=sample_rate,
                channels=1,
                dtype="int16",
                callback=callback,
                finished_callback=done.set,
            )

            # Lock makes cancellation reliable even at playback startup.
            with self._playback_lock:
                if self._cancel_event.is_set():
                    self.finished_speaking.emit()
                    return
                self._stream = stream
                try:
                    self._latency_frames = int(
                        float(stream.latency) * sample_rate
                    )
                except Exception:
                    self._latency_frames = 0
                stream.start()
                self._playing = True

            self.playback_started.emit()

            while not done.wait(0.05):
                if self._cancel_event.is_set():
                    break

            self._playing = False
            self.finished_speaking.emit()

        except Exception as error:
            self._playing = False
            self.failed.emit(f"Piper speech error: {error}")

        finally:
            self._playing = False
            with self._playback_lock:
                self._stream = None
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
