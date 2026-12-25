"""Real-time perception-action orchestrator with mid-run steering and safety confirmations."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from PySide6.QtCore import QObject, Signal

from skydive.brain.fast_commands import match_fast_command
from skydive.brain.prompts import build_system_prompt
from skydive.brain.providers import AIProvider, ProviderError, create_provider
from skydive.config import AppConfig
from skydive.drivers.base import InputDriver, UserTakeoverInterrupt, create_input_driver
from skydive.models.actions import (
    Action,
    AnnotateAction,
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
    StreamingActionParser,
    TypeTextAction,
    WaitAction,
)
from skydive.safety.gate import SafetyGate
from skydive.screen.capture import ScreenCapturer, norm_to_physical

logger = logging.getLogger("skydive.orchestrator")


class AgentOrchestrator(QObject):
    """Runs multi-step streaming screen+action turns off the Qt main thread."""

    status_changed = Signal(str, str)  # (state: idle|thinking|acting|paused|error, message)
    subtitle_received = Signal(str)
    annotation_requested = Signal(object)  # AnnotateAction
    clear_annotations_requested = Signal()
    click_ripple_requested = Signal(int, int, str)  # (nx, ny, color)
    confirm_requested = Signal(str)  # reason
    log_event = Signal(str)
    run_finished = Signal(str)

    def __init__(
        self,
        config: AppConfig,
        capturer: ScreenCapturer,
        driver: InputDriver | None = None,
        provider_factory: Callable[[AppConfig], AIProvider] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.capturer = capturer
        self.driver = driver or create_input_driver(mouse_speed=config.mouse_speed)
        self._provider_factory = provider_factory or create_provider
        self._cancel_event = threading.Event()
        self._confirm_event = threading.Event()
        self._confirm_result = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._history: list[dict[str, str]] = []
        self._pending_steering: str | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def update_config(self, config: AppConfig) -> None:
        self.config = config
        self.driver.mouse_speed = config.mouse_speed
        self.capturer.set_monitor(config.monitor_index)

    def submit_instruction(self, text: str) -> None:
        instruction = text.strip()
        if not instruction:
            return

        # Fast-path stop keywords work immediately even mid-run
        fast = match_fast_command(instruction)
        if fast and fast.stop_signal:
            self.stop_now("Detenido por comando de voz/texto.")
            return

        if self.is_running:
            # Mid-run steering: interrupt current stream and pivot immediately
            with self._lock:
                self._pending_steering = instruction
            self._cancel_event.set()
            self._confirm_event.set()
            self.log_event.emit(f"Redirigiendo instrucción: {instruction}")
            return

        self._cancel_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(instruction,),
            name="skydive-orchestrator",
            daemon=True,
        )
        self._thread.start()

    def stop_now(self, reason: str = "Detenido.") -> None:
        with self._lock:
            self._pending_steering = None
        self._cancel_event.set()
        self._confirm_result = False
        self._confirm_event.set()
        self.capturer.set_active(False)
        self.status_changed.emit("idle", reason)
        self.log_event.emit(reason)

    def resolve_confirmation(self, approved: bool) -> None:
        self._confirm_result = bool(approved)
        self._confirm_event.set()

    def clear_history(self) -> None:
        self._history.clear()

    def _run_loop(self, initial_instruction: str) -> None:
        instruction = initial_instruction
        self.capturer.set_active(True)
        try:
            while instruction:
                # 1. Check instant local fast command (<5 ms, zero API call)
                fast = match_fast_command(instruction)
                if fast and not fast.stop_signal and fast.actions:
                    self.status_changed.emit("acting", f"Comando rápido: {instruction}")
                    gate = SafetyGate(mode=self.config.mode, confirm_sensitive=self.config.confirm_sensitive)
                    for act in fast.actions:
                        if self._cancel_event.is_set():
                            break
                        self._execute_action(act, gate, self.capturer.get_monitor())
                    self.run_finished.emit(f"Ejecutado: {instruction}")
                    self.status_changed.emit("idle", "Listo.")
                    return

                # 2. Full multimodal streaming turn loop
                provider = self._provider_factory(self.config)
                system_prompt = build_system_prompt(mode=self.config.mode, language=self.config.voice_language)
                gate = SafetyGate(mode=self.config.mode, confirm_sensitive=self.config.confirm_sensitive)

                self._history.append({"role": "user", "content": instruction})
                step = 0
                completed_summary = ""
                steered = False

                while step < self.config.max_steps:
                    if self._cancel_event.is_set():
                        with self._lock:
                            if self._pending_steering:
                                instruction = self._pending_steering
                                self._pending_steering = None
                                self._cancel_event.clear()
                                steered = True
                        break

                    step += 1
                    self.status_changed.emit("thinking", f"Viendo pantalla… (paso {step}/{self.config.max_steps})")
                    frame = self.capturer.capture_once()
                    prompt_text = (
                        instruction
                        if step == 1
                        else f"Continúa con la instrucción del usuario: «{instruction}». Esta es la pantalla actualizada después de tus acciones anteriores (paso {step})."
                    )

                    parser = StreamingActionParser()
                    emitted_actions: list[Action] = []
                    did_input_action = False
                    got_done = False

                    try:
                        for chunk in provider.stream_turn(
                            system_prompt=system_prompt,
                            user_text=prompt_text,
                            image_b64=frame.jpeg_b64,
                            history=self._history,
                            cancel_event=self._cancel_event,
                        ):
                            if self._cancel_event.is_set():
                                break
                            for act in parser.feed(chunk):
                                emitted_actions.append(act)
                                acted, finished = self._execute_action(act, gate, frame.monitor)
                                if acted:
                                    did_input_action = True
                                if finished:
                                    got_done = True
                                    completed_summary = act.summary if isinstance(act, DoneAction) else "Listo."
                                    break
                            if got_done or self._cancel_event.is_set():
                                break

                        if not got_done and not self._cancel_event.is_set():
                            for act in parser.flush():
                                emitted_actions.append(act)
                                acted, finished = self._execute_action(act, gate, frame.monitor)
                                if acted:
                                    did_input_action = True
                                if finished:
                                    got_done = True
                                    completed_summary = act.summary if isinstance(act, DoneAction) else "Listo."
                                    break
                    except UserTakeoverInterrupt as exc:
                        self.status_changed.emit("paused", str(exc))
                        self.subtitle_received.emit(str(exc))
                        self.run_finished.emit(str(exc))
                        return
                    except ProviderError as exc:
                        self.status_changed.emit("error", str(exc))
                        self.subtitle_received.emit(str(exc))
                        self.log_event.emit(str(exc))
                        return
                    except Exception as exc:
                        logger.exception("Error during streaming turn")
                        msg = f"Error inesperado: {exc}"
                        self.status_changed.emit("error", msg)
                        self.subtitle_received.emit(msg)
                        return

                    if emitted_actions:
                        summary_lines = ", ".join(a.kind for a in emitted_actions)
                        self._history.append({"role": "assistant", "content": f"Acciones ejecutadas: {summary_lines}"})

                    if got_done:
                        self.subtitle_received.emit(completed_summary or "Listo.")
                        self.status_changed.emit("idle", completed_summary or "Listo.")
                        self.run_finished.emit(completed_summary or "Listo.")
                        return

                    if not emitted_actions:
                        self.status_changed.emit("idle", "No recibí más acciones del modelo.")
                        self.run_finished.emit("Sin acciones adicionales.")
                        return

                    if self.config.mode in ("guide", "dry_run") or not did_input_action:
                        # Single observation turn suffices when nothing changed on screen
                        self.status_changed.emit("idle", "Listo.")
                        self.run_finished.emit("Listo.")
                        return

                    # Wait briefly for UI to settle before next capture
                    self.capturer.wait_for_screen_change(frame.thumb, timeout_s=1.2)

                if steered:
                    continue

                if not self._cancel_event.is_set():
                    msg = f"Límite de {self.config.max_steps} pasos alcanzado."
                    self.status_changed.emit("idle", msg)
                    self.run_finished.emit(msg)
                else:
                    self.status_changed.emit("idle", "Detenido.")
                return
        finally:
            self.capturer.set_active(False)

    def _execute_action(self, action: Action, gate: SafetyGate, monitor) -> tuple[bool, bool]:
        """Execute a single action respecting SafetyGate. Returns (mutated_screen, is_done)."""
        if isinstance(action, SayAction):
            self.subtitle_received.emit(action.text)
            self.log_event.emit(f"IA: {action.text}")
            return False, False

        if isinstance(action, AnnotateAction):
            self.annotation_requested.emit(action)
            return False, False

        if isinstance(action, ClearAnnotationsAction):
            self.clear_annotations_requested.emit()
            return False, False

        if isinstance(action, WaitAction):
            end = time.monotonic() + action.ms / 1000.0
            while time.monotonic() < end and not self._cancel_event.is_set():
                time.sleep(0.05)
            return False, False

        if isinstance(action, DoneAction):
            return False, True

        decision = gate.evaluate(action)
        if decision.overlay_action is not None:
            self.annotation_requested.emit(decision.overlay_action)

        if decision.needs_confirmation:
            self.status_changed.emit("paused", f"Confirmación requerida: {decision.reason}")
            self._confirm_event.clear()
            self._confirm_result = False
            self.confirm_requested.emit(decision.reason)
            while not self._confirm_event.is_set():
                if self._cancel_event.is_set():
                    return False, False
                self._confirm_event.wait(0.1)
            if not self._confirm_result:
                self.log_event.emit(f"Acción cancelada por el usuario: {decision.reason}")
                return False, False
            self.status_changed.emit("acting", "Confirmado; ejecutando…")
        elif not decision.execute:
            self.log_event.emit(f"[{self.config.mode}] {action.kind}: {decision.reason}")
            return False, False

        self.status_changed.emit("acting", f"Ejecutando {action.kind}…")
        if isinstance(action, ClickAction):
            px, py = norm_to_physical(action.x, action.y, monitor)
            self.click_ripple_requested.emit(action.x, action.y, "#38bdf8")
            self.driver.click(px, py, button=action.button, clicks=action.clicks)
            self.log_event.emit(f"Clic ({action.button}×{action.clicks}) en {px},{py} {action.label}")
            return True, False

        if isinstance(action, MoveAction):
            px, py = norm_to_physical(action.x, action.y, monitor)
            self.driver.move_to(px, py, check_takeover=True)
            return False, False

        if isinstance(action, DragAction):
            x1, y1 = norm_to_physical(action.x1, action.y1, monitor)
            x2, y2 = norm_to_physical(action.x2, action.y2, monitor)
            self.annotation_requested.emit(
                AnnotateAction(shape="arrow", x=action.x1, y=action.y1, x2=action.x2, y2=action.y2, color="#38bdf8", duration_ms=1500)
            )
            self.driver.drag(x1, y1, x2, y2, button=action.button)
            self.log_event.emit(f"Arrastre {x1},{y1} → {x2},{y2}")
            return True, False

        if isinstance(action, ScrollAction):
            px, py = norm_to_physical(action.x, action.y, monitor)
            self.driver.scroll(px, py, dy=action.dy)
            self.log_event.emit(f"Scroll dy={action.dy}")
            return True, False

        if isinstance(action, TypeTextAction):
            self.driver.type_text(action.text, press_enter=action.press_enter)
            # Never log typed text to protect privacy if user writes personal info
            self.log_event.emit(f"Texto escrito ({len(action.text)} caracteres)")
            return True, False

        if isinstance(action, PressKeyAction):
            self.driver.press_key(action.key)
            self.log_event.emit(f"Tecla: {action.key}")
            return True, False

        if isinstance(action, HotkeyAction):
            self.driver.hotkey(action.keys)
            self.log_event.emit(f"Atajo: {'+'.join(action.keys)}")
            return True, False

        if isinstance(action, OpenTargetAction):
            msg = self.driver.open_target(action.target)
            self.log_event.emit(msg)
            time.sleep(0.5)
            return True, False

        return False, False
