"""Multi-backend Speech-to-Text (Gemini Native Audio, OpenAI Whisper, Local Whisper, Windows SAPI)."""

from __future__ import annotations

import base64
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

from skydive.config import AppConfig


class SpeechTranscriber:
    """Transcribes WAV bytes to Spanish/multilingual text using the best configured backend."""

    def transcribe(self, wav_bytes: bytes, config: AppConfig) -> str:
        if not wav_bytes:
            return ""
        lang = config.voice_language or "es"

        # 1. Gemini Native Audio (works with free Gemini key!)
        gemini_key = config.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
        if config.provider == "gemini" and gemini_key:
            text = self._via_gemini(wav_bytes, gemini_key, config.model or "gemini-flash-latest", lang)
            if text:
                return text

        # 2. OpenAI Whisper API
        openai_key = config.openai_api_key or os.environ.get("OPENAI_API_KEY", "")
        if openai_key:
            text = self._via_openai(wav_bytes, openai_key, lang)
            if text:
                return text

        # 3. Fallback to Gemini if key exists even if another provider is selected
        if gemini_key:
            text = self._via_gemini(wav_bytes, gemini_key, "gemini-flash-latest", lang)
            if text:
                return text

        # 4. Local Whisper server (127.0.0.1:8178) if running
        local_url = os.environ.get("SKYDIVE_WHISPER_URL", "http://127.0.0.1:8178/v1/audio/transcriptions")
        text = self._via_local_whisper(wav_bytes, local_url, lang)
        if text:
            return text

        # 5. Offline Windows SAPI fallback
        if sys.platform == "win32":
            return self._via_windows_sapi(wav_bytes)
        return ""

    @staticmethod
    def _via_gemini(wav_bytes: bytes, api_key: str, model: str, lang: str) -> str:
        model_path = model if model.startswith("models/") else f"models/{model}"
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:generateContent?key={api_key}"
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": (
                                f"Transcribe exactamente lo que dice el usuario en idioma '{lang}'. "
                                "Devuelve únicamente el texto transcrito, sin comillas ni explicaciones. "
                                "Si solo hay silencio o ruido, devuelve cadena vacía."
                            )
                        },
                        {
                            "inline_data": {
                                "mime_type": "audio/wav",
                                "data": base64.b64encode(wav_bytes).decode("ascii"),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 200},
        }
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(url, json=payload)
                if resp.status_code >= 400:
                    return ""
                data = resp.json()
            for cand in data.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    txt = str(part.get("text") or "").strip()
                    if txt:
                        return txt
        except Exception:
            return ""
        return ""

    @staticmethod
    def _via_openai(wav_bytes: bytes, api_key: str, lang: str) -> str:
        url = "https://api.openai.com/v1/audio/transcriptions"
        headers = {"Authorization": f"Bearer {api_key}"}
        files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
        data = {"model": "whisper-1", "language": lang[:2]}
        try:
            with httpx.Client(timeout=25.0) as client:
                resp = client.post(url, headers=headers, files=files, data=data)
                if resp.status_code >= 400:
                    return ""
                return str(resp.json().get("text") or "").strip()
        except Exception:
            return ""

    @staticmethod
    def _via_local_whisper(wav_bytes: bytes, url: str, lang: str) -> str:
        try:
            files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
            data = {"language": lang[:2]}
            with httpx.Client(timeout=15.0, trust_env=False) as client:
                resp = client.post(url, files=files, data=data)
                if resp.status_code >= 400:
                    return ""
                return str(resp.json().get("text") or "").strip()
        except Exception:
            return ""

    @staticmethod
    def _via_windows_sapi(wav_bytes: bytes) -> str:
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tf.write(wav_bytes)
                tmp_path = Path(tf.name)
            escaped = str(tmp_path).replace("'", "''")
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
                "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
                f"$r.SetInputToWaveFile('{escaped}'); "
                "$res = $r.Recognize(); "
                "if ($res) { [Console]::Out.Write($res.Text) }"
            )
            creationflags = 0x08000000  # CREATE_NO_WINDOW
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=12,
                creationflags=creationflags,
            )
            return proc.stdout.strip()
        except Exception:
            return ""
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass
