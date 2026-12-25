"""Abstract InputDriver, takeover exception, and simulated driver for dry-run/CI."""

from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class UserTakeoverInterrupt(Exception):
    """Raised when the user moves the physical mouse while the agent is driving."""


class InputDriver(ABC):
    def __init__(self, mouse_speed: str = "normal") -> None:
        self.mouse_speed = mouse_speed

    @abstractmethod
    def get_cursor_pos(self) -> tuple[int, int]:
        """Return current cursor position in physical pixels."""

    @abstractmethod
    def move_to(self, x: int, y: int, check_takeover: bool = True) -> None:
        """Move cursor to physical desktop coordinates."""

    @abstractmethod
    def click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> None:
        """Click at physical desktop coordinates."""

    @abstractmethod
    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left") -> None:
        """Press, move smoothly, and release mouse button."""

    @abstractmethod
    def scroll(self, x: int, y: int, dy: int) -> None:
        """Scroll mouse wheel vertically at (x, y); dy > 0 up, dy < 0 down."""

    @abstractmethod
    def type_text(self, text: str, press_enter: bool = False) -> None:
        """Type Unicode text accurately regardless of keyboard layout."""

    @abstractmethod
    def press_key(self, key: str) -> None:
        """Tap a single named key."""

    @abstractmethod
    def hotkey(self, keys: tuple[str, ...] | list[str]) -> None:
        """Press a key combination like ('ctrl', 'shift', 't')."""

    @abstractmethod
    def open_target(self, target: str) -> str:
        """Open an application alias or URL."""


WINDOWS_APP_ALIASES: dict[str, str] = {
    "notepad": "notepad.exe",
    "bloc de notas": "notepad.exe",
    "calc": "calc.exe",
    "calculadora": "calc.exe",
    "explorer": "explorer.exe",
    "explorador": "explorer.exe",
    "archivos": "explorer.exe",
    "cmd": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "mspaint": "mspaint.exe",
    "paint": "mspaint.exe",
    "taskmgr": "taskmgr.exe",
    "settings": "ms-settings:",
    "configuracion": "ms-settings:",
    "configuración": "ms-settings:",
    "excel": "excel",
    "winword": "winword",
    "word": "winword",
    "powerpnt": "powerpnt",
    "powerpoint": "powerpnt",
    "chrome": "chrome",
    "edge": "msedge",
    "firefox": "firefox",
    "vscode": "code",
}


def launch_target(target: str) -> str:
    """Safely launch an allow-listed Windows app alias, executable, or HTTP(S) URL."""
    cleaned = target.strip()
    if not cleaned:
        return "Destino vacío"
    low = cleaned.lower()
    if low.startswith(("http://", "https://")):
        webbrowser.open(cleaned)
        return f"Abriendo URL: {cleaned}"
    if low.startswith("ms-settings:"):
        if sys.platform == "win32":
            os.startfile(cleaned)  # type: ignore[attr-defined]
        return f"Abriendo configuración: {cleaned}"
    exe = WINDOWS_APP_ALIASES.get(low, cleaned)
    if sys.platform == "win32":
        try:
            os.startfile(exe)  # type: ignore[attr-defined]
            return f"Abriendo {exe}"
        except OSError:
            subprocess.Popen([exe], shell=False)
            return f"Ejecutando {exe}"
    return f"[Simulado] open_target({exe})"


@dataclass
class RecordedEvent:
    kind: str
    args: dict = field(default_factory=dict)


class SimulatedInputDriver(InputDriver):
    """Records all input calls without touching the OS cursor or keyboard."""

    def __init__(self, mouse_speed: str = "normal") -> None:
        super().__init__(mouse_speed=mouse_speed)
        self.events: list[RecordedEvent] = []
        self._cursor: tuple[int, int] = (500, 500)
        self.takeover_override: tuple[int, int] | None = None

    def get_cursor_pos(self) -> tuple[int, int]:
        if self.takeover_override is not None:
            return self.takeover_override
        return self._cursor

    def _check_takeover(self) -> None:
        if self.takeover_override is not None:
            dx = self.takeover_override[0] - self._cursor[0]
            dy = self.takeover_override[1] - self._cursor[1]
            if (dx * dx + dy * dy) ** 0.5 > 45:
                raise UserTakeoverInterrupt("El usuario movió el ratón.")

    def move_to(self, x: int, y: int, check_takeover: bool = True) -> None:
        if check_takeover:
            self._check_takeover()
        self._cursor = (int(x), int(y))
        self.events.append(RecordedEvent("move", {"x": int(x), "y": int(y)}))

    def click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> None:
        self._check_takeover()
        self._cursor = (int(x), int(y))
        self.events.append(RecordedEvent("click", {"x": int(x), "y": int(y), "button": button, "clicks": clicks}))

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left") -> None:
        self._check_takeover()
        self._cursor = (int(x2), int(y2))
        self.events.append(RecordedEvent("drag", {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2), "button": button}))

    def scroll(self, x: int, y: int, dy: int) -> None:
        self._cursor = (int(x), int(y))
        self.events.append(RecordedEvent("scroll", {"x": int(x), "y": int(y), "dy": int(dy)}))

    def type_text(self, text: str, press_enter: bool = False) -> None:
        self.events.append(RecordedEvent("type_text", {"text": text, "press_enter": press_enter}))

    def press_key(self, key: str) -> None:
        self.events.append(RecordedEvent("press_key", {"key": key}))

    def hotkey(self, keys: tuple[str, ...] | list[str]) -> None:
        self.events.append(RecordedEvent("hotkey", {"keys": list(keys)}))

    def open_target(self, target: str) -> str:
        self.events.append(RecordedEvent("open_target", {"target": target}))
        return f"[Simulado] open_target({target})"


def create_input_driver(mouse_speed: str = "normal", force_simulated: bool = False) -> InputDriver:
    if force_simulated or sys.platform != "win32":
        return SimulatedInputDriver(mouse_speed=mouse_speed)
    from .win32_input import Win32InputDriver

    return Win32InputDriver(mouse_speed=mouse_speed)
