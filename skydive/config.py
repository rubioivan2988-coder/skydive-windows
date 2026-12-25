"""Persistent configuration for SkyDive para Windows."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Literal

ProviderName = Literal["gemini", "openai", "openrouter", "ollama", "demo"]
RunMode = Literal["drive", "guide", "dry_run"]
MouseSpeed = Literal["slow", "normal", "fast", "instant"]


def get_app_data_dir() -> Path:
    """Return OS-appropriate configuration directory."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(base) / "SkyDive"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = xdg if xdg else str(Path.home() / ".config")
        path = Path(base) / "skydive"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_config_path() -> Path:
    return get_app_data_dir() / "config.json"


def get_log_path() -> Path:
    return get_app_data_dir() / "skydive.log"


@dataclass
class AppConfig:
    provider: str = "demo"
    model: str = "gemini-flash-latest"
    gemini_api_key: str = ""
    openai_api_key: str = ""
    openrouter_api_key: str = ""
    custom_base_url: str = ""
    ollama_url: str = "http://127.0.0.1:11434"
    mode: str = "drive"  # "drive" | "guide" | "dry_run"
    mouse_speed: str = "normal"  # "slow" | "normal" | "fast" | "instant"
    speak_replies: bool = True
    voice_language: str = "es"
    tts_voice: str = "es-MX-DaliaNeural"
    hotkey: str = "Ctrl+Shift+Space"
    max_steps: int = 15
    confirm_sensitive: bool = True
    monitor_index: int = 1
    hands_free: bool = False
    first_run_completed: bool = False

    def active_api_key(self) -> str:
        if self.provider == "gemini":
            return self.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
        if self.provider == "openai":
            return self.openai_api_key or os.environ.get("OPENAI_API_KEY", "")
        if self.provider == "openrouter":
            return self.openrouter_api_key or os.environ.get("OPENROUTER_API_KEY", "")
        return ""

    def effective_provider(self) -> str:
        """If the user selected a cloud provider without an API key, keep it explicit."""
        return self.provider

    def save(self, path: Path | None = None) -> Path:
        target = path or get_config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path | None = None) -> "AppConfig":
        target = path or get_config_path()
        if not target.exists():
            cfg = cls()
            # Automatically pick Gemini if user already has GEMINI_API_KEY in env
            if os.environ.get("GEMINI_API_KEY"):
                cfg.provider = "gemini"
            return cfg
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        valid_names = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in raw.items() if k in valid_names}
        cfg = cls(**filtered)
        # Validate enumerated fields defensively
        if cfg.provider not in ("gemini", "openai", "openrouter", "ollama", "demo"):
            cfg.provider = "demo"
        if cfg.mode not in ("drive", "guide", "dry_run"):
            cfg.mode = "drive"
        if cfg.mouse_speed not in ("slow", "normal", "fast", "instant"):
            cfg.mouse_speed = "normal"
        try:
            cfg.max_steps = max(1, min(50, int(cfg.max_steps)))
        except (TypeError, ValueError):
            cfg.max_steps = 15
        try:
            cfg.monitor_index = max(1, int(cfg.monitor_index))
        except (TypeError, ValueError):
            cfg.monitor_index = 1
        return cfg
