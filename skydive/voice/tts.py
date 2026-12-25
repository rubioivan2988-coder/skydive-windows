"""Text-to-Speech speaker using edge-tts + native WinMM MP3 playback with offline SAPI fallback."""

from __future__ import annotations

import asyncio
import ctypes
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

try:
    import edge_tts
except Exception:  # pragma: no cover
    edge_tts = None  # type: ignore[assignment]


class VoiceSpeaker:
    """Non-blocking Spanish TTS with instant stop() support for Esc×2 or barge-in."""

    def __init__(self, voice: str = "es-MX-DaliaNeural", enabled: bool = True) -> None:
        self.voice = voice
        self.enabled = enabled
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._alias = "skydive_tts"

    def speak(self, text: str) -> None:
        if not self.enabled or not text.strip():
            return
        self.stop()
        self._stop_event.clear()
        with self._lock:
            self._thread = threading.Thread(
                target=self._speak_worker,
                args=(text.strip(),),
                name="skydive-tts",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if sys.platform == "win32":
            self._mci(f"stop {self._alias}")
            self._mci(f"close {self._alias}")

    def _speak_worker(self, text: str) -> None:
        if sys.platform != "win32":
            return
        # Try neural edge-tts first; fall back to offline Windows SAPI immediately if offline
        if edge_tts is not None:
            tmp_mp3: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                    tmp_mp3 = Path(tf.name)
                asyncio.run(self._synth_edge(text, tmp_mp3))
                if self._stop_event.is_set():
                    return
                if tmp_mp3.exists() and tmp_mp3.stat().st_size > 0:
                    self._play_mp3_winmm(tmp_mp3)
                    return
            except Exception:
                pass
            finally:
                if tmp_mp3 is not None:
                    try:
                        tmp_mp3.unlink(missing_ok=True)
                    except Exception:
                        pass
        if not self._stop_event.is_set():
            self._speak_sapi(text)

    async def _synth_edge(self, text: str, out_path: Path) -> None:
        communicate = edge_tts.Communicate(text, self.voice)
        await communicate.save(str(out_path))

    @staticmethod
    def _mci(command: str) -> int:
        try:
            winmm = ctypes.windll.winmm
            buf = ctypes.create_unicode_buffer(256)
            return int(winmm.mciSendStringW(command, buf, len(buf), None))
        except Exception:
            return -1

    def _play_mp3_winmm(self, path: Path) -> None:
        self._mci(f"close {self._alias}")
        if self._mci(f'open "{path}" type mpegvideo alias {self._alias}') != 0:
            raise RuntimeError("WinMM open failed")
        try:
            if self._mci(f"play {self._alias}") != 0:
                raise RuntimeError("WinMM play failed")
            buf = ctypes.create_unicode_buffer(64)
            winmm = ctypes.windll.winmm
            while not self._stop_event.is_set():
                winmm.mciSendStringW(f"status {self._alias} mode", buf, len(buf), None)
                if buf.value.strip().lower() != "playing":
                    break
                time.sleep(0.08)
        finally:
            self._mci(f"stop {self._alias}")
            self._mci(f"close {self._alias}")

    def _speak_sapi(self, text: str) -> None:
        safe = text.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Speak('{safe}')"
        )
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000,
            )
            while proc.poll() is None:
                if self._stop_event.is_set():
                    proc.terminate()
                    break
                time.sleep(0.08)
        except Exception:
            pass
