"""Offscreen Qt rendering tests for OverlayWindow, HudPillWindow, SettingsDialog, and --self-test."""

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from skydive.__main__ import run_self_test
from skydive.brain.orchestrator import AgentOrchestrator
from skydive.brain.providers import DemoProvider
from skydive.config import AppConfig
from skydive.drivers.base import SimulatedInputDriver
from skydive.models.actions import AnnotateAction
from skydive.screen.capture import ScreenCapturer
from skydive.ui.hud import HudPillWindow
from skydive.ui.overlay import OverlayWindow
from skydive.ui.settings_dialog import SettingsDialog


def _ensure_app():
    return QApplication.instance() or QApplication([])


def test_overlay_renders_annotations_with_visible_pixels():
    app = _ensure_app()
    overlay = OverlayWindow()
    overlay.resize(800, 600)
    overlay.add_annotation(AnnotateAction(shape="circle", x=500, y=500, label="Botón", color="#38bdf8", duration_ms=5000))
    overlay.add_annotation(AnnotateAction(shape="arrow", x=150, y=150, x2=450, y2=450, label="Aquí", color="#a855f7", duration_ms=5000))
    overlay.add_click_ripple(500, 500, "#22c55e")
    overlay.show_subtitle("Prueba visual de overlay", duration_s=5.0)
    app.processEvents()

    pixmap = overlay.grab()
    assert not pixmap.isNull()
    img = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    # Count pixels with non-zero alpha inside the rendered frame
    non_transparent = 0
    for y in range(0, img.height(), 4):
        for x in range(0, img.width(), 4):
            if img.pixelColor(x, y).alpha() > 0:
                non_transparent += 1
    assert non_transparent > 50, f"Expected visible overlay pixels, got {non_transparent}"
    overlay.close()


def test_hud_and_settings_and_demo_orchestrator():
    app = _ensure_app()
    cfg = AppConfig(provider="demo", mode="drive", speak_replies=False)
    cap = ScreenCapturer()
    driver = SimulatedInputDriver()
    orch = AgentOrchestrator(cfg, cap, driver=driver, provider_factory=lambda _c: DemoProvider(fast_for_test=True))
    overlay = OverlayWindow()
    hud = HudPillWindow(cfg, cap, orch, overlay)
    dlg = SettingsDialog(cfg, monitor_count=2)

    finished = []
    orch.run_finished.connect(finished.append)
    orch._run_loop("Prueba integral")
    app.processEvents()

    assert finished, "Expected demo orchestrator run to finish cleanly"
    assert dlg.monitor_spin.maximum() == 2
    assert hud.windowTitle() == "SkyDive para Windows"

    dlg.close()
    hud.close()
    overlay.close()


def test_module_self_test_exits_zero():
    assert run_self_test() == 0
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    proc = subprocess.run(
        [sys.executable, "-m", "skydive", "--self-test"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}"
    assert "SELF_TEST_OK" in proc.stdout
