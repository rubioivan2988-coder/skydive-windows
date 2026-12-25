"""Microphone recorder with Push-to-Talk, live RMS waveform, and VAD hands-free mode."""

from __future__ import annotations

import io
import threading
import time
import wave
from typing import Callable

import numpy as np

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - optional on headless servers without audio libs
    sd = None  # type: ignore[assignment]

SAMPLE_RATE = 16000
CHANNELS = 1
BLOCK_MS = 30
BLOCK_SAMPLES = int(SAMPLE_RATE * BLOCK_MS / 1000)


def pcm16_to_wav_bytes(pcm: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Encode int16 mono numpy array into WAV bytes in memory."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.astype(np.int16).tobytes())
    return buf.getvalue()


class VoiceRecorder:
    """Captures 16 kHz mono audio with live RMS metering and optional hands-free VAD."""

    def __init__(
        self,
        on_level: Callable[[float], None] | None = None,
        on_utterance: Callable[[bytes], None] | None = None,
        on_speech_start: Callable[[], None] | None = None,
        vad_threshold: float = 0.025,
        silence_ms: int = 650,
    ) -> None:
        self._on_level = on_level
        self._on_utterance = on_utterance
        self._on_speech_start = on_speech_start
        self.vad_threshold = vad_threshold
        self.silence_ms = silence_ms
        self._stream = None
        self._recording = False
        self._hands_free = False
        self._frames: list[np.ndarray] = []
        self._in_speech = False
        self._last_voice_time = 0.0
        self._lock = threading.Lock()

    @property
    def is_available(self) -> bool:
        return sd is not None

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start(self, hands_free: bool = False) -> tuple[bool, str]:
        if sd is None:
            return False, "No se detectó módulo de micrófono (sounddevice)."
        if self._recording:
            self._hands_free = hands_free
            return True, "Micrófono activo."
        self._hands_free = hands_free
        with self._lock:
            self._frames.clear()
        self._in_speech = False
        self._last_voice_time = time.monotonic()
        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=BLOCK_SAMPLES,
                callback=self._callback,
            )
            self._stream.start()
            self._recording = True
            return True, "Escuchando…"
        except Exception as exc:
            self._stream = None
            self._recording = False
            return False, f"No se pudo abrir el micrófono: {exc}"

    def stop(self, emit_utterance: bool = True) -> bytes | None:
        if not self._recording:
            return None
        self._recording = False
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        if self._on_level:
            self._on_level(0.0)
        wav = self._drain_buffer()
        if emit_utterance and wav and self._on_utterance:
            self._on_utterance(wav)
        return wav

    def _drain_buffer(self) -> bytes | None:
        with self._lock:
            if not self._frames:
                return None
            pcm = np.concatenate(self._frames, axis=0)
            self._frames.clear()
        # Require at least ~0.2 s of audio
        if len(pcm) < int(SAMPLE_RATE * 0.2):
            return None
        return pcm16_to_wav_bytes(pcm)

    def _callback(self, indata, frames, time_info, status) -> None:  # type: ignore[no-untyped-def]
        if not self._recording:
            return
        chunk = np.copy(indata[:, 0])
        rms = float(np.sqrt(np.mean((chunk.astype(np.float32) / 32768.0) ** 2)))
        if self._on_level:
            self._on_level(min(1.0, rms * 8.0))

        now = time.monotonic()
        if self._hands_free:
            if rms >= self.vad_threshold:
                if not self._in_speech:
                    self._in_speech = True
                    if self._on_speech_start:
                        self._on_speech_start()
                self._last_voice_time = now
                with self._lock:
                    self._frames.append(chunk)
            elif self._in_speech:
                with self._lock:
                    self._frames.append(chunk)
                if (now - self._last_voice_time) * 1000.0 >= self.silence_ms:
                    self._in_speech = False
                    wav = self._drain_buffer()
                    if wav and self._on_utterance:
                        threading.Thread(target=self._on_utterance, args=(wav,), daemon=True).start()
        else:
            with self._lock:
                self._frames.append(chunk)
