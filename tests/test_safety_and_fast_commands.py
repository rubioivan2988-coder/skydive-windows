"""Tests for SafetyGate, Spanish fast commands, and mouse takeover interruption."""

import pytest

from skydive.brain.fast_commands import match_fast_command
from skydive.drivers.base import SimulatedInputDriver, UserTakeoverInterrupt
from skydive.models.actions import (
    AskConfirmAction,
    ClearAnnotationsAction,
    ClickAction,
    HotkeyAction,
    OpenTargetAction,
    ScrollAction,
    TypeTextAction,
)
from skydive.safety.gate import SafetyGate, is_sensitive_action


def test_spanish_fast_commands():
    assert match_fast_command("baja").actions[-1] == ScrollAction(500, 500, -5)
    assert match_fast_command("sube").actions[-1] == ScrollAction(500, 500, 5)
    assert match_fast_command("siguiente pestaña").actions[-1] == HotkeyAction(("ctrl", "tab"))
    assert match_fast_command("abre bloc de notas").actions[-1] == OpenTargetAction("notepad")
    assert match_fast_command("limpia pantalla").actions[0] == ClearAnnotationsAction()
    assert match_fast_command("para").stop_signal is True
    assert match_fast_command("¡Detente!").stop_signal is True

    typed = match_fast_command("escribe hola mundo")
    assert typed is not None
    assert typed.actions[0] == TypeTextAction(text="hola mundo", press_enter=False)

    # Complex request should NOT be intercepted as literal typing
    assert match_fast_command("escribe un correo para Juan") is None


def test_guide_mode_converts_click_to_annotation():
    gate = SafetyGate(mode="guide", confirm_sensitive=True)
    dec = gate.evaluate(ClickAction(x=320, y=410, label="Archivo"))
    assert not dec.execute
    assert not dec.needs_confirmation
    assert dec.overlay_action is not None
    assert dec.overlay_action.shape == "circle"
    assert (dec.overlay_action.x, dec.overlay_action.y) == (320, 410)
    assert "Archivo" in dec.overlay_action.label


def test_dry_run_mode_never_executes_os_input():
    gate = SafetyGate(mode="dry_run", confirm_sensitive=True)
    dec = gate.evaluate(TypeTextAction(text="hola"))
    assert not dec.execute
    assert dec.overlay_action is not None


def test_sensitive_actions_require_confirmation_in_drive_mode():
    gate = SafetyGate(mode="drive", confirm_sensitive=True)

    for act in [
        ClickAction(x=100, y=200, label="Pagar ahora"),
        ClickAction(x=100, y=200, label="Borrar permanentemente"),
        TypeTextAction(text="del /s /q C:\\temp"),
        HotkeyAction(keys=("alt", "f4")),
        AskConfirmAction(reason="Enviar transferencia"),
    ]:
        sens, reason = is_sensitive_action(act)
        assert sens, f"Expected sensitive: {act}"
        dec = gate.evaluate(act)
        assert not dec.execute
        assert dec.needs_confirmation
        assert reason

    safe_dec = gate.evaluate(ClickAction(x=100, y=200, label="Abrir carpeta"))
    assert safe_dec.execute
    assert not safe_dec.needs_confirmation


def test_mouse_takeover_interrupt():
    driver = SimulatedInputDriver()
    driver.move_to(100, 100)
    # Simulate user moving mouse far away
    driver.takeover_override = (300, 300)
    with pytest.raises(UserTakeoverInterrupt):
        driver.click(500, 500)
