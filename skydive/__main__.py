"""Main entrypoint for SkyDive para Windows (GUI, --self-test, and --dry-run)."""

from __future__ import annotations

import argparse
import io
import logging
import sys
import traceback
from pathlib import Path

from skydive import APP_NAME, __version__
from skydive.config import AppConfig, get_log_path


def _ensure_safe_streams() -> None:
    """Guard against PyInstaller --noconsole setting sys.stdout/sys.stderr to None."""
    if sys.stdout is None or sys.stderr is None:
        try:
            log_file = open(get_log_path(), "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        except Exception:
            log_file = io.StringIO()  # type: ignore[assignment]
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


_ensure_safe_streams()


def _configure_logging() -> None:
    handlers: list[logging.Handler] = []
    try:
        handlers.append(logging.FileHandler(get_log_path(), encoding="utf-8"))
    except Exception:
        pass
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def _resolve_icon_path() -> Path | None:
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "assets" / "skydive.ico")  # type: ignore[attr-defined]
        candidates.append(Path(sys._MEIPASS) / "assets" / "skydive.png")  # type: ignore[attr-defined]
    root = Path(__file__).resolve().parent.parent
    candidates.extend([root / "assets" / "skydive.ico", root / "assets" / "skydive.png"])
    for c in candidates:
        if c.exists():
            return c
    return None


def run_self_test() -> int:
    """Headless smoke test verifying all core subsystems, Demo run, and offscreen Qt rendering."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication

    from skydive.brain.fast_commands import match_fast_command
    from skydive.brain.orchestrator import AgentOrchestrator
    from skydive.brain.providers import DemoProvider
    from skydive.drivers.base import SimulatedInputDriver
    from skydive.models.actions import AnnotateAction, StreamingActionParser
    from skydive.safety.gate import SafetyGate
    from skydive.screen.capture import MonitorInfo, ScreenCapturer, enable_dpi_awareness, norm_to_physical
    from skydive.ui.hud import HudPillWindow
    from skydive.ui.overlay import OverlayWindow
    from skydive.ui.settings_dialog import SettingsDialog

    enable_dpi_awareness()

    # 1. Config & parser checks
    cfg = AppConfig(provider="demo", mode="dry_run", speak_replies=False)
    parser = StreamingActionParser()
    acts = parser.feed('{"action":"say","text":"Hola"}\n{"action":"click","x":1200,"y":-5}\n')
    assert len(acts) == 2, f"Expected 2 actions, got {len(acts)}"

    # 2. Coordinate mapping
    px, py = norm_to_physical(500, 500, MonitorInfo(1, 0, 0, 1920, 1080))
    assert (px, py) == (960, 540), f"Unexpected center coord: {(px, py)}"

    # 3. Fast commands + safety gate
    fast = match_fast_command("baja")
    assert fast is not None and len(fast.actions) >= 1
    gate = SafetyGate(mode="guide", confirm_sensitive=True)
    dec = gate.evaluate(acts[1])
    assert not dec.execute and dec.overlay_action is not None

    # 4. Screen capturer (falls back cleanly to synthetic frame if headless)
    cap = ScreenCapturer()
    frame = cap.capture_once()
    assert len(frame.jpeg_bytes) > 100

    # 5. Qt offscreen UI widgets
    app = QApplication.instance() or QApplication([])
    overlay = OverlayWindow()
    overlay.resize(1280, 720)
    overlay.add_annotation(AnnotateAction(shape="circle", x=500, y=500, label="Test", color="#38bdf8"))
    overlay.add_click_ripple(500, 500, "#38bdf8")
    pix = overlay.grab()
    assert not pix.isNull()

    driver = SimulatedInputDriver()
    orch = AgentOrchestrator(
        cfg,
        cap,
        driver=driver,
        provider_factory=lambda _c: DemoProvider(fast_for_test=True),
    )
    hud = HudPillWindow(cfg, cap, orch, overlay, icon_path=_resolve_icon_path())
    dlg = SettingsDialog(cfg)
    assert hud.windowTitle() == "SkyDive para Windows"
    assert dlg.windowTitle().startswith("Configuración")

    # 6. End-to-end demo orchestrator run
    finished: list[str] = []
    orch.run_finished.connect(finished.append)
    orch._run_loop("Prueba automática de SkyDive")
    app.processEvents()

    overlay.close()
    hud.close()
    dlg.close()

    print(f"SELF_TEST_OK {APP_NAME} v{__version__} (synthetic={cap.is_synthetic})")
    return 0


def run_dry_cli(instruction: str) -> int:
    from PySide6.QtCore import QCoreApplication

    from skydive.brain.orchestrator import AgentOrchestrator
    from skydive.drivers.base import SimulatedInputDriver
    from skydive.screen.capture import ScreenCapturer

    cfg = AppConfig.load()
    cfg.mode = "dry_run"
    app = QCoreApplication.instance() or QCoreApplication([])
    cap = ScreenCapturer(monitor_index=cfg.monitor_index)
    driver = SimulatedInputDriver(mouse_speed=cfg.mouse_speed)
    orch = AgentOrchestrator(cfg, cap, driver=driver)
    orch.log_event.connect(lambda m: print(f"[LOG] {m}"))
    orch.subtitle_received.connect(lambda m: print(f"[IA] {m}"))
    orch._run_loop(instruction)
    app.processEvents()
    return 0


def run_gui() -> int:
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from skydive.brain.orchestrator import AgentOrchestrator
    from skydive.screen.capture import ScreenCapturer, enable_dpi_awareness
    from skydive.ui.hud import HudPillWindow
    from skydive.ui.overlay import OverlayWindow

    enable_dpi_awareness()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    icon_path = _resolve_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))

    config = AppConfig.load()
    capturer = ScreenCapturer(monitor_index=config.monitor_index)
    overlay = OverlayWindow()
    screen = app.primaryScreen()
    overlay.sync_to_screen(screen)
    overlay.show()

    orchestrator = AgentOrchestrator(config, capturer)
    hud = HudPillWindow(config, capturer, orchestrator, overlay, icon_path=icon_path)
    hud.show()
    hud.start_background_services()

    return app.exec()


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    parser = argparse.ArgumentParser(description=f"{APP_NAME} v{__version__}")
    parser.add_argument("--self-test", action="store_true", help="Ejecuta prueba automática interna y sale.")
    parser.add_argument("--dry-run", type=str, default="", help="Ejecuta una instrucción en modo simulado por consola.")
    args = parser.parse_args(argv)

    try:
        if args.self_test:
            return run_self_test()
        if args.dry_run:
            return run_dry_cli(args.dry_run)
        return run_gui()
    except Exception:
        tb = traceback.format_exc()
        logging.getLogger("skydive").critical("Fatal error:\n%s", tb)
        if sys.stderr is not None:
            sys.stderr.write(tb + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
