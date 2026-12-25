"""Multi-provider streaming vision AI clients (Gemini, OpenAI-compatible, Ollama, Demo)."""

from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from typing import Iterator

import httpx

from skydive.config import AppConfig


class ProviderError(RuntimeError):
    """Raised when an AI provider fails or is misconfigured."""


class AIProvider(ABC):
    name: str = "base"

    @abstractmethod
    def stream_turn(
        self,
        system_prompt: str,
        user_text: str,
        image_b64: str,
        history: list[dict[str, str]],
        cancel_event: threading.Event,
    ) -> Iterator[str]:
        """Yield streamed text chunks containing NDJSON actions."""

    @abstractmethod
    def list_models(self) -> list[str]:
        """Discover available models from the provider."""


class GeminiProvider(AIProvider):
    """Google Gemini v1beta streaming SSE vision provider (works with free AI Studio keys)."""

    name = "gemini"
    BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, api_key: str, model: str = "gemini-flash-latest") -> None:
        self.api_key = api_key.strip()
        self.model = model.strip() or "gemini-flash-latest"

    def _model_path(self) -> str:
        return self.model if self.model.startswith("models/") else f"models/{self.model}"

    def stream_turn(
        self,
        system_prompt: str,
        user_text: str,
        image_b64: str,
        history: list[dict[str, str]],
        cancel_event: threading.Event,
    ) -> Iterator[str]:
        if not self.api_key:
            raise ProviderError("Falta la clave API de Google Gemini. Consigue una gratis en https://aistudio.google.com/apikey")

        contents: list[dict] = []
        for item in history[-8:]:
            role = "model" if item.get("role") == "assistant" else "user"
            txt = item.get("content", "")
            if txt:
                contents.append({"role": role, "parts": [{"text": txt}]})

        user_parts: list[dict] = [{"text": user_text}]
        if image_b64:
            user_parts.append({"inline_data": {"mime_type": "image/jpeg", "data": image_b64}})
        contents.append({"role": "user", "parts": user_parts})

        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.15, "maxOutputTokens": 900},
        }
        url = f"{self.BASE_URL}/{self._model_path()}:streamGenerateContent?alt=sse&key={self.api_key}"

        with httpx.Client(timeout=httpx.Timeout(connect=12.0, read=60.0, write=15.0, pool=12.0)) as client:
            with client.stream("POST", url, json=payload) as resp:
                if resp.status_code >= 400:
                    body = resp.read().decode("utf-8", errors="replace")[:400]
                    raise ProviderError(f"Error de Gemini ({resp.status_code}): {body}")
                for line in resp.iter_lines():
                    if cancel_event.is_set():
                        return
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    for cand in data.get("candidates") or []:
                        for part in (cand.get("content") or {}).get("parts") or []:
                            text = part.get("text")
                            if text:
                                yield text

    def list_models(self) -> list[str]:
        if not self.api_key:
            return ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"]
        url = f"{self.BASE_URL}/models?key={self.api_key}"
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url)
            if resp.status_code >= 400:
                body = resp.text[:300]
                raise ProviderError(f"No se pudo listar modelos de Gemini ({resp.status_code}): {body}")
            data = resp.json()
        models: list[str] = []
        for m in data.get("models") or []:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(m.get("name") or "")
            short = raw_name.removeprefix("models/")
            if short and "gemini" in short.lower() and "embedding" not in short.lower():
                models.append(short)
        return sorted(set(models)) or ["gemini-flash-latest"]


class OpenAICompatibleProvider(AIProvider):
    """Streaming vision client for OpenAI, OpenRouter, Groq, or LM Studio."""

    def __init__(
        self,
        name: str,
        api_key: str,
        base_url: str,
        model: str,
    ) -> None:
        self.name = name
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.model = model.strip()

    def stream_turn(
        self,
        system_prompt: str,
        user_text: str,
        image_b64: str,
        history: list[dict[str, str]],
        cancel_event: threading.Event,
    ) -> Iterator[str]:
        if not self.api_key and "127.0.0.1" not in self.base_url and "localhost" not in self.base_url:
            raise ProviderError(f"Falta la clave API para {self.name}.")

        messages: list[dict] = [{"role": "system", "content": system_prompt}]
        for item in history[-8:]:
            role = item.get("role", "user")
            content = item.get("content", "")
            if content:
                messages.append({"role": role, "content": content})

        user_content: list[dict] | str
        if image_b64:
            user_content = [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ]
        else:
            user_content = user_text
        messages.append({"role": "user", "content": user_content})

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.name == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/rubioivan2988-coder/skydive-windows"
            headers["X-Title"] = "SkyDive para Windows"

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "temperature": 0.15,
            "max_tokens": 900,
        }
        url = f"{self.base_url}/chat/completions"

        with httpx.Client(timeout=httpx.Timeout(connect=12.0, read=60.0, write=15.0, pool=12.0)) as client:
            with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code >= 400:
                    body = resp.read().decode("utf-8", errors="replace")[:400]
                    raise ProviderError(f"Error de {self.name} ({resp.status_code}): {body}")
                for line in resp.iter_lines():
                    if cancel_event.is_set():
                        return
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    for choice in data.get("choices") or []:
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            yield text

    def list_models(self) -> list[str]:
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = f"{self.base_url}/models"
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, headers=headers)
            if resp.status_code >= 400:
                body = resp.text[:300]
                raise ProviderError(f"No se pudo listar modelos de {self.name} ({resp.status_code}): {body}")
            data = resp.json()
        models = [str(m.get("id")) for m in (data.get("data") or []) if m.get("id")]
        return sorted(set(models))


class OllamaProvider(AIProvider):
    """Local Ollama streaming vision provider (100% offline/private)."""

    name = "ollama"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "llama3.2-vision") -> None:
        self.base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        self.model = model.strip() or "llama3.2-vision"

    def stream_turn(
        self,
        system_prompt: str,
        user_text: str,
        image_b64: str,
        history: list[dict[str, str]],
        cancel_event: threading.Event,
    ) -> Iterator[str]:
        messages: list[dict] = [{"role": "system", "content": system_prompt}]
        for item in history[-8:]:
            role = item.get("role", "user")
            content = item.get("content", "")
            if content:
                messages.append({"role": role, "content": content})

        user_msg: dict = {"role": "user", "content": user_text}
        if image_b64:
            user_msg["images"] = [image_b64]
        messages.append(user_msg)

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": 0.15},
        }
        url = f"{self.base_url}/api/chat"

        with httpx.Client(timeout=httpx.Timeout(connect=8.0, read=120.0, write=15.0, pool=8.0)) as client:
            with client.stream("POST", url, json=payload) as resp:
                if resp.status_code >= 400:
                    body = resp.read().decode("utf-8", errors="replace")[:400]
                    raise ProviderError(f"Error de Ollama ({resp.status_code}): {body}")
                for line in resp.iter_lines():
                    if cancel_event.is_set():
                        return
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    msg = data.get("message") or {}
                    text = msg.get("content")
                    if text:
                        yield text

    def list_models(self) -> list[str]:
        url = f"{self.base_url}/api/tags"
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(url)
            if resp.status_code >= 400:
                raise ProviderError(f"No se pudo conectar con Ollama en {self.base_url} ({resp.status_code})")
            data = resp.json()
        return sorted({str(m.get("name")) for m in (data.get("models") or []) if m.get("name")})


class DemoProvider(AIProvider):
    """Offline interactive showcase working immediately without any API key."""

    name = "demo"

    def __init__(self, fast_for_test: bool = False) -> None:
        self.fast_for_test = fast_for_test

    def stream_turn(
        self,
        system_prompt: str,
        user_text: str,
        image_b64: str,
        history: list[dict[str, str]],
        cancel_event: threading.Event,
    ) -> Iterator[str]:
        delay = 0.0 if self.fast_for_test else 0.55
        low = user_text.lower()
        steps: list[dict] = [
            {"action": "say", "text": f"Modo Demo activo. Mostrando cómo opero para: «{user_text[:45]}»"},
            {
                "action": "annotate",
                "shape": "circle",
                "x": 500,
                "y": 460,
                "label": "Área principal detectada",
                "color": "#38bdf8",
                "duration_ms": 4200,
            },
            {
                "action": "annotate",
                "shape": "arrow",
                "x": 260,
                "y": 720,
                "x2": 480,
                "y2": 485,
                "label": "Trayectoria de cursor",
                "color": "#a855f7",
                "duration_ms": 4200,
            },
            {"action": "move", "x": 500, "y": 460},
        ]
        if "notepad" in low or "bloc" in low or "notas" in low:
            steps.append({"action": "say", "text": "Ejemplo: para abrir Bloc de notas real di «abre bloc de notas»."})
        else:
            steps.append(
                {
                    "action": "annotate",
                    "shape": "box",
                    "x": 500,
                    "y": 890,
                    "label": "Configura tu clave gratis de Gemini en Ajustes (⚙)",
                    "color": "#22c55e",
                    "duration_ms": 5000,
                }
            )
        steps.append(
            {
                "action": "done",
                "summary": "Demo completada. Pulsa ⚙ para conectar Google Gemini (gratis), OpenAI u Ollama.",
            }
        )
        for step in steps:
            if cancel_event.is_set():
                return
            yield json.dumps(step, ensure_ascii=False) + "\n"
            if delay > 0:
                time.sleep(delay)

    def list_models(self) -> list[str]:
        return ["demo-offline"]


def create_provider(config: AppConfig, fast_demo: bool = False) -> AIProvider:
    p = config.provider.lower()
    if p == "gemini":
        return GeminiProvider(api_key=config.active_api_key(), model=config.model or "gemini-flash-latest")
    if p == "openai":
        base = config.custom_base_url or "https://api.openai.com/v1"
        return OpenAICompatibleProvider("openai", config.active_api_key(), base, config.model or "gpt-4o-mini")
    if p == "openrouter":
        base = config.custom_base_url or "https://openrouter.ai/api/v1"
        return OpenAICompatibleProvider(
            "openrouter",
            config.active_api_key(),
            base,
            config.model or "google/gemini-2.0-flash-001",
        )
    if p == "ollama":
        return OllamaProvider(base_url=config.ollama_url, model=config.model or "llama3.2-vision")
    return DemoProvider(fast_for_test=fast_demo)
