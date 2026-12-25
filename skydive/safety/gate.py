"""Safety gate enforcing guide/dry-run modes, sensitive confirmations, and global Esc×2 stop."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import re
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable

from skydive.models.actions import (
    Action,
    AnnotateAction,
    AskConfirmAction,
    ClearAnnotationsAction,
    ClickAction,
    DoneAction,
    DragAction,
    HotkeyAction,
    MoveAction,
    OpenTargetAction,
    PressKeyAction,
    SayAction,
    ScrollAction,
    TypeTextAction,
    WaitAction,
)

_SENSITIVE_PATTERNS = [
    r"\bdel\s+/[sqf]",
    r"\brm\s+-rf\b",
    r"\bformat\s+[a-z]:",
    r"\breg\s+delete\b",
    r"\bpowershell\s+-enc",
    r"\bshutdown\b",
    r"\beliminar\b",
    r"\bborrar\s+permanentemente\b",
    r"\bvaciar\s+papelera\b",
    r"\bpagar\b",
    r"\bcomprar\b",
    r"\btransferir\b",
    r"\benviar\s+pago\b",
    r"\bcontrase[ñn]a\b",
    r"\bpassword\b",
    r"\bcard\s+number\b",
    r"\bdelete\s+account\b",
    r"\bdelete\s+permanently\b",
]
_SENSITIVE_RE = re.compile("|".join(_SENSITIVE_PATTERNS), re.IGNORECASE)


def is_sensitive_action(action: Action) -> tuple[bool, str]:
    """Return (is_sensitive, human_reason) for potentially destructive or credential actions."""
    if isinstance(action, AskConfirmAction):
        return True, action.reason
    if isinstance(action, TypeTextAction):
        if _SENSITIVE_RE.search(action.text):
            return True, f"Escribir texto potencialmente sensible: «{action.text[:60]}»"
    elif isinstance(action, OpenTargetAction):
        if _SENSITIVE_RE.search(action.target):
            return True, f"Abrir comando o destino sensible: «{action.target[:60]}»"
    elif isinstance(action, ClickAction):
        if action.label and _SENSITIVE_RE.search(action.label):
            return True, f"Hacer clic en una acción sensible: «{action.label}»"
    elif isinstance(action, HotkeyAction):
        combo = "+".join(action.keys).lower()
        if combo in ("alt+f4", "ctrl+alt+delete", "shift+delete", "win+l"):
            return True, f"Atajo crítico del sistema: {combo.upper()}"
    return False, ""


@dataclass(frozen=True)
class GateDecision:
    execute: bool
    needs_confirmation: bool = False
    reason: str = ""
    overlay_action: AnnotateAction | None = None


class SafetyGate:
    """Evaluates every action against the active mode (drive / guide / dry_run) and risk rules."""

    def __init__(self, mode: str = "drive", confirm_sensitive: bool = True) -> None:
        self.mode = mode
        self.confirm_sensitive = confirm_sensitive

    def evaluate(self, action: Action) -> GateDecision:
        # Non-intrusive actions always pass
        if isinstance(action, (SayAction, AnnotateAction, ClearAnnotationsAction, WaitAction, DoneAction)):
            return GateDecision(execute=True)

        if isinstance(action, AskConfirmAction):
            if self.mode == "drive":
                return GateDecision(execute=False, needs_confirmation=True, reason=action.reason)
            return GateDecision(
                execute=False,
                overlay_action=AnnotateAction(shape="pulse", x=500, y=500, label=f"Confirmar: {action.reason}", color="#f59e0b"),
                reason=action.reason,
            )

        # In guide mode, turn physical actions into educational on-screen annotations
        if self.mode == "guide":
            overlay = self._action_to_overlay(action, color="#f59e0b", prefix="Guía")
            return GateDecision(execute=False, overlay_action=overlay, reason="Modo Guía (sin clic real)")

        # In dry-run mode, visualize without injecting OS input
        if self.mode == "dry_run":
            overlay = self._action_to_overlay(action, color="#a855f7", prefix="Simulado")
            return GateDecision(execute=False, overlay_action=overlay, reason="Modo Simular (sin clic real)")

        # Drive mode: check sensitivity
        if self.confirm_sensitive:
            sensitive, reason = is_sensitive_action(action)
            if sensitive:
                overlay = self._action_to_overlay(action, color="#ef4444", prefix="Confirmar")
                return GateDecision(execute=False, needs_confirmation=True, reason=reason, overlay_action=overlay)

        return GateDecision(execute=True)

    @staticmethod
    def _action_to_overlay(action: Action, color: str, prefix: str) -> AnnotateAction | None:
        if isinstance(action, ClickAction):
            btn = "Clic der." if action.button == "right" else ("Doble clic" if action.clicks >= 2 else "Clic aquí")
            label = f"{prefix}: {action.label or btn}"
            return AnnotateAction(shape="circle", x=action.x, y=action.y, label=label, color=color, duration_ms=5000)
        if isinstance(action, MoveAction):
            return AnnotateAction(shape="pulse", x=action.x, y=action.y, label=prefix, color=color, duration_ms=2500)
        if isinstance(action, DragAction):
            return AnnotateAction(
                shape="arrow",
                x=action.x1,
                y=action.y1,
                x2=action.x2,
                y2=action.y2,
                label=f"{prefix}: Arrastrar",
                color=color,
                duration_ms=4500,
            )
        if isinstance(action, ScrollAction):
            dir_txt = "arriba" if action.dy > 0 else "abajo"
            return AnnotateAction(shape="pulse", x=action.x, y=action.y, label=f"{prefix}: Scroll {dir_txt}", color=color, duration_ms=2500)
        if isinstance(action, TypeTextAction):
            return AnnotateAction(shape="box", x=500, y=500, label=f"{prefix}: Escribir «{action.text[:40]}»", color=color, duration_ms=4000)
        if isinstance(action, PressKeyAction):
            return AnnotateAction(shape="pulse", x=500, y=820, label=f"{prefix}: Tecla {action.key.upper()}", color=color, duration_ms=2500)
        if isinstance(action, HotkeyAction):
            combo = "+".join(k.upper() for k in action.keys)
            return AnnotateAction(shape="pulse", x=500, y=820, label=f"{prefix}: Atajo {combo}", color=color, duration_ms=2500)
        if isinstance(action, OpenTargetAction):
            return AnnotateAction(shape="pulse", x=500, y=820, label=f"{prefix}: Abrir {action.target}", color=color, duration_ms=3000)
        return None


# Win32 constants for GlobalEmergencyMonitor
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
HOTKEY_ID_TOGGLE = 0x51D1


class GlobalEmergencyMonitor:
    """Monitors global toggle hotkey (RegisterHotKey) and Esc×2 kill switch (GetAsyncKeyState).

    Avoids WH_KEYBOARD_LL hooks to prevent antivirus false positives and require zero admin rights.
    """

    def __init__(
        self,
        on_emergency_stop: Callable[[], None],
        on_toggle_hotkey: Callable[[], None],
        hotkey: str = "Ctrl+Shift+Space",
    ) -> None:
        self._on_emergency_stop = on_emergency_stop
        self._on_toggle_hotkey = on_toggle_hotkey
        self._hotkey = hotkey
        self._stop_event = threading.Event()
        self._esc_thread: threading.Thread | None = None
        self._hk_thread: threading.Thread | None = None
        self._hk_thread_id: int = 0

    def start(self) -> None:
        if sys.platform != "win32":
            return
        self._stop_event.clear()
        self._esc_thread = threading.Thread(target=self._poll_double_escape, name="skydive-esc", daemon=True)
        self._esc_thread.start()
        self._hk_thread = threading.Thread(target=self._hotkey_loop, name="skydive-hotkey", daemon=True)
        self._hk_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if sys.platform == "win32" and self._hk_thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._hk_thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._esc_thread is not None:
            self._esc_thread.join(timeout=1.0)
            self._esc_thread = None
        if self._hk_thread is not None:
            self._hk_thread.join(timeout=1.0)
            self._hk_thread = None

    def _poll_double_escape(self) -> None:
        user32 = ctypes.windll.user32
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = wintypes.SHORT
        was_down = False
        last_press = 0.0
        while not self._stop_event.is_set():
            state = user32.GetAsyncKeyState(VK_ESCAPE)
            is_down = bool(state & 0x8000)
            if is_down and not was_down:
                now = time.monotonic()
                if now - last_press <= 1.0:
                    last_press = 0.0
                    try:
                        self._on_emergency_stop()
                    except Exception:
                        pass
                else:
                    last_press = now
            was_down = is_down
            self._stop_event.wait(0.03)

    @staticmethod
    def _parse_hotkey(spec: str) -> tuple[int, int]:
        mods = MOD_NOREPEAT
        vk = VK_SPACE
        for part in spec.split("+"):
            p = part.strip().lower()
            if p in ("ctrl", "control"):
                mods |= MOD_CONTROL
            elif p == "shift":
                mods |= MOD_SHIFT
            elif p == "alt":
                mods |= MOD_ALT
            elif p in ("win", "super"):
                mods |= MOD_WIN
            elif p == "space":
                vk = VK_SPACE
            elif len(p) == 1 and p.isalnum():
                vk = ord(p.upper())
        return mods, vk

    def _hotkey_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._hk_thread_id = kernel32.GetCurrentThreadId()
        mods, vk = self._parse_hotkey(self._hotkey)
        registered = bool(user32.RegisterHotKey(None, HOTKEY_ID_TOGGLE, mods, vk))
        msg = wintypes.MSG()
        try:
            while not self._stop_event.is_set():
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID_TOGGLE:
                    try:
                        self._on_toggle_hotkey()
                    except Exception:
                        pass
        finally:
            if registered:
                try:
                    user32.UnregisterHotKey(None, HOTKEY_ID_TOGGLE)
                except Exception:
                    pass
