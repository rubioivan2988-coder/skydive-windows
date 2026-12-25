"""Floating dark-glass HUD control pill, voice waveform, confirmation card, and system tray."""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from skydive.brain.orchestrator import AgentOrchestrator
from skydive.config import AppConfig
from skydive.safety.gate import GlobalEmergencyMonitor
from skydive.screen.capture import ScreenCapturer
from skydive.ui.overlay import OverlayWindow, exclude_from_capture
from skydive.ui.settings_dialog import SettingsDialog
from skydive.voice.audio_in import VoiceRecorder
from skydive.voice.stt import SpeechTranscriber
from skydive.voice.tts import VoiceSpeaker


class WaveformWidget(QWidget):
    """Animated mini audio level indicator inside the floating HUD pill."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(36, 22)
        self._level = 0.0
        self._active = False
        self._phase = 0.0

    def set_level(self, level: float, active: bool = True) -> None:
        self._level = max(0.0, min(1.0, level))
        self._active = active
        self._phase += 0.35
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bars = 5
        gap = 3
        bw = 4
        start_x = (self.width() - (bars * bw + (bars - 1) * gap)) / 2.0
        cy = self.height() / 2.0
        color = QColor("#22c55e") if self._active else QColor("#475569")
        p.setBrush(color)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(bars):
            wave = 0.55 + 0.45 * math.sin(self._phase + i * 1.1)
            amp = (0.15 + self._level * 0.85 * wave) if self._active else 0.16
            bh = max(4.0, amp * (self.height() - 4))
            x = start_x + i * (bw + gap)
            p.drawRoundedRect(x, cy - bh / 2.0, bw, bh, 2, 2)
        p.end()


class HudPillWindow(QWidget):
    """Draggable always-on-top floating command bar for SkyDive para Windows."""

    _audio_level_sig = Signal(float, bool)
    _transcript_ready = Signal(str)
    _emergency_stop_sig = Signal()
    _toggle_hotkey_sig = Signal()
    _barge_in_sig = Signal()

    def __init__(
        self,
        config: AppConfig,
        capturer: ScreenCapturer,
        orchestrator: AgentOrchestrator,
        overlay: OverlayWindow,
        icon_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.config = config
        self.capturer = capturer
        self.orchestrator = orchestrator
        self.overlay = overlay
        self._icon_path = icon_path
        self._drag_offset: QPoint | None = None
        self._win32_applied = False
        self._confirm_bar_visible = False

        self.speaker = VoiceSpeaker(voice=config.tts_voice, enabled=config.speak_replies)
        self.transcriber = SpeechTranscriber()
        self.recorder = VoiceRecorder(
            on_level=lambda lvl: self._audio_level_sig.emit(lvl, True),
            on_utterance=self._handle_audio_utterance,
            on_speech_start=lambda: self._barge_in_sig.emit(),
        )
        self.emergency_monitor = GlobalEmergencyMonitor(
            on_emergency_stop=lambda: self._emergency_stop_sig.emit(),
            on_toggle_hotkey=lambda: self._toggle_hotkey_sig.emit(),
            hotkey=config.hotkey,
        )

        self.setWindowTitle("SkyDive para Windows")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(690)

        self._build_ui()
        self._connect_signals()
        self._setup_tray()
        self._position_bottom_center()

        if not self.config.first_run_completed:
            self.overlay.show_subtitle(
                "Bienvenido a SkyDive · Pulsa Ctrl+Shift+Space para hablar · Doble Esc para detener",
                duration_s=8.0,
            )

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        # Inline confirmation banner (hidden until a sensitive action needs approval)
        self.confirm_widget = QWidget()
        self.confirm_widget.setStyleSheet(
            "background-color: rgba(120, 53, 15, 235); border: 1px solid #f59e0b; border-radius: 14px;"
        )
        c_layout = QHBoxLayout(self.confirm_widget)
        c_layout.setContentsMargins(14, 8, 14, 8)
        self.confirm_label = QLabel("¿Confirmar acción?")
        self.confirm_label.setStyleSheet("color: #fef3c7; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        self.confirm_label.setWordWrap(True)
        approve_btn = QPushButton("Aprobar")
        approve_btn.setStyleSheet(
            "QPushButton { background: #16a34a; color: white; border: none; border-radius: 8px; padding: 5px 12px; font-weight: 700; }"
            "QPushButton:hover { background: #15803d; }"
        )
        approve_btn.clicked.connect(lambda: self._answer_confirm(True))
        deny_btn = QPushButton("Cancelar")
        deny_btn.setStyleSheet(
            "QPushButton { background: #dc2626; color: white; border: none; border-radius: 8px; padding: 5px 12px; font-weight: 700; }"
            "QPushButton:hover { background: #b91c1c; }"
        )
        deny_btn.clicked.connect(lambda: self._answer_confirm(False))
        c_layout.addWidget(self.confirm_label, 1)
        c_layout.addWidget(approve_btn)
        c_layout.addWidget(deny_btn)
        self.confirm_widget.setVisible(False)
        outer.addWidget(self.confirm_widget)

        # Main dark-glass pill
        self.pill = QWidget()
        self.pill.setObjectName("hudPill")
        self.pill.setStyleSheet(
            """
            QWidget#hudPill {
                background-color: rgba(15, 23, 42, 236);
                border: 1.5px solid rgba(56, 189, 248, 170);
                border-radius: 26px;
            }
            QLineEdit {
                background-color: rgba(30, 41, 59, 220);
                color: #f8fafc;
                border: 1px solid rgba(148, 163, 184, 80);
                border-radius: 16px;
                padding: 7px 14px;
                font-family: "Segoe UI", sans-serif;
                font-size: 13px;
            }
            QLineEdit:focus { border-color: #38bdf8; }
            QComboBox {
                background-color: rgba(30, 41, 59, 220);
                color: #e2e8f0;
                border: 1px solid rgba(148, 163, 184, 80);
                border-radius: 14px;
                padding: 5px 10px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton {
                background-color: rgba(30, 41, 59, 220);
                color: #f8fafc;
                border: 1px solid rgba(148, 163, 184, 90);
                border-radius: 18px;
                padding: 6px 11px;
                font-size: 13px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: rgba(51, 65, 85, 245); }
            QPushButton#micBtn[active="true"] {
                background-color: #16a34a;
                border-color: #4ade80;
            }
            QPushButton#stopBtn {
                background-color: rgba(185, 28, 28, 230);
                border-color: #f87171;
                color: #ffffff;
            }
            QPushButton#stopBtn:hover { background-color: #dc2626; }
            QPushButton#sendBtn {
                background-color: #0284c7;
                border-color: #38bdf8;
                color: #ffffff;
            }
            QPushButton#sendBtn:hover { background-color: #0369a1; }
            """
        )

        row = QHBoxLayout(self.pill)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color: #38bdf8; font-size: 14px; background: transparent; border: none;")
        self.status_dot.setToolTip("SkyDive listo (arrastra la barra para moverla)")
        row.addWidget(self.status_dot)

        self.waveform = WaveformWidget()
        row.addWidget(self.waveform)

        self.mic_btn = QPushButton("🎤")
        self.mic_btn.setFixedSize(38, 36)
        self.mic_btn.setToolTip("Hablar (Ctrl+Shift+Space)")
        self.mic_btn.setObjectName("micBtn")
        self.mic_btn.setProperty("active", "false")
        self.mic_btn.clicked.connect(self.toggle_microphone)
        row.addWidget(self.mic_btn)

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Habla o escribe qué hacer en tu PC…")
        self.input_edit.returnPressed.connect(self._submit_input_text)
        row.addWidget(self.input_edit, 1)

        self.send_btn = QPushButton("➤")
        self.send_btn.setObjectName("sendBtn")
        self.send_btn.setFixedSize(38, 36)
        self.send_btn.setToolTip("Enviar instrucción")
        self.send_btn.clicked.connect(self._submit_input_text)
        row.addWidget(self.send_btn)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("⚡ Controlar", "drive")
        self.mode_combo.addItem("🎯 Guía", "guide")
        self.mode_combo.addItem("🧪 Simular", "dry_run")
        m_idx = self.mode_combo.findData(self.config.mode)
        if m_idx >= 0:
            self.mode_combo.setCurrentIndex(m_idx)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        row.addWidget(self.mode_combo)

        self.stop_btn = QPushButton("⏹")
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.setFixedSize(38, 36)
        self.stop_btn.setToolTip("Detener inmediatamente (Esc×2)")
        self.stop_btn.clicked.connect(self.emergency_stop)
        row.addWidget(self.stop_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setFixedSize(36, 36)
        self.settings_btn.setToolTip("Configuración (Gemini / OpenAI / Ollama)")
        self.settings_btn.clicked.connect(self.open_settings)
        row.addWidget(self.settings_btn)

        outer.addWidget(self.pill)

        # Tiny caption below pill showing active provider/status
        self.footer_lbl = QLabel(self._provider_badge_text())
        self.footer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.footer_lbl.setStyleSheet(
            "color: rgba(226, 232, 240, 220); background: rgba(15, 23, 42, 175); "
            "border-radius: 9px; padding: 2px 10px; font-size: 11px;"
        )
        outer.addWidget(self.footer_lbl, alignment=Qt.AlignmentFlag.AlignCenter)

    def _provider_badge_text(self) -> str:
        labels = {
            "gemini": f"Gemini ({self.config.model})",
            "openai": f"OpenAI ({self.config.model})",
            "openrouter": f"OpenRouter ({self.config.model})",
            "ollama": f"Ollama local ({self.config.model})",
            "demo": "Modo Demo (pulsa ⚙ para conectar tu clave gratis de Gemini)",
        }
        return f"SkyDive · {labels.get(self.config.provider, self.config.provider)} · Ctrl+Shift+Space · Esc×2"

    def _connect_signals(self) -> None:
        self.orchestrator.status_changed.connect(self._on_status_changed)
        self.orchestrator.subtitle_received.connect(self._on_subtitle)
        self.orchestrator.annotation_requested.connect(self.overlay.add_annotation)
        self.orchestrator.clear_annotations_requested.connect(self.overlay.clear_annotations)
        self.orchestrator.click_ripple_requested.connect(self.overlay.add_click_ripple)
        self.orchestrator.confirm_requested.connect(self._on_confirm_requested)
        self._audio_level_sig.connect(self.waveform.set_level)
        self._transcript_ready.connect(self._on_transcript_ready)
        self._emergency_stop_sig.connect(self.emergency_stop)
        self._toggle_hotkey_sig.connect(self._on_global_hotkey)
        self._barge_in_sig.connect(self._on_barge_in)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self)
        if self._icon_path and self._icon_path.exists():
            self.tray.setIcon(QIcon(str(self._icon_path)))
        menu = QMenu()
        act_show = QAction("Mostrar / Ocultar barra", self)
        act_show.triggered.connect(self._toggle_visibility)
        act_demo = QAction("Probar Demo en vivo", self)
        act_demo.triggered.connect(lambda: self.orchestrator.submit_instruction("Muestra cómo funciona SkyDive en mi pantalla"))
        act_cfg = QAction("Configuración (IA y Voz)", self)
        act_cfg.triggered.connect(self.open_settings)
        act_clear = QAction("Limpiar dibujos en pantalla", self)
        act_clear.triggered.connect(self.overlay.clear_annotations)
        act_stop = QAction("Detener (Esc×2)", self)
        act_stop.triggered.connect(self.emergency_stop)
        act_quit = QAction("Salir de SkyDive", self)
        act_quit.triggered.connect(self.quit_app)
        for act in (act_show, act_demo, act_cfg, act_clear, act_stop):
            menu.addAction(act)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("SkyDive para Windows")
        self.tray.activated.connect(lambda reason: self._toggle_visibility() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if not self._win32_applied:
            exclude_from_capture(self)
            self._win32_applied = True

    def start_background_services(self) -> None:
        self.capturer.start()
        self.emergency_monitor.start()
        if self.config.hands_free and self.recorder.is_available:
            self.toggle_microphone()

    def _position_bottom_center(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 18
        self.move(x, y)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        self._drag_offset = None

    def _toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            self.input_edit.setFocus()

    def _on_global_hotkey(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.toggle_microphone()

    def _on_barge_in(self) -> None:
        # Stop spoken reply immediately when user starts speaking
        self.speaker.stop()

    def _submit_input_text(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            return
        self.input_edit.clear()
        self.speaker.stop()
        self.orchestrator.submit_instruction(text)

    def _on_mode_changed(self) -> None:
        self.config.mode = str(self.mode_combo.currentData())
        self.config.save()
        self.orchestrator.update_config(self.config)
        self.overlay.show_subtitle(f"Modo cambiado a: {self.mode_combo.currentText()}", duration_s=2.5)

    def _on_status_changed(self, state: str, message: str) -> None:
        color_map = {
            "idle": "#38bdf8",
            "thinking": "#818cf8",
            "acting": "#22c55e",
            "listening": "#4ade80",
            "paused": "#f59e0b",
            "error": "#ef4444",
        }
        self.status_dot.setStyleSheet(f"color: {color_map.get(state, '#38bdf8')}; font-size: 14px; background: transparent; border: none;")
        self.status_dot.setToolTip(message)
        self.overlay.set_active_state(state)
        if state == "idle":
            self.confirm_widget.setVisible(False)
            self.footer_lbl.setText(self._provider_badge_text())
        elif message:
            self.footer_lbl.setText(message[:85])

    def _on_subtitle(self, text: str) -> None:
        self.overlay.show_subtitle(text)
        if self.config.speak_replies:
            self.speaker.speak(text)

    def _on_confirm_requested(self, reason: str) -> None:
        self.confirm_label.setText(f"⚠ {reason}")
        self.confirm_widget.setVisible(True)
        self.show()
        self.raise_()
        self.speaker.speak("Necesito tu confirmación antes de continuar.")

    def _answer_confirm(self, approved: bool) -> None:
        self.confirm_widget.setVisible(False)
        self.orchestrator.resolve_confirmation(approved)

    def toggle_microphone(self) -> None:
        if self.recorder.is_recording:
            self.mic_btn.setProperty("active", "false")
            self.mic_btn.style().unpolish(self.mic_btn)
            self.mic_btn.style().polish(self.mic_btn)
            self.waveform.set_level(0.0, False)
            self.overlay.set_active_state("thinking")
            self.footer_lbl.setText("Transcribiendo audio…")
            self.recorder.stop(emit_utterance=True)
            return

        self.speaker.stop()
        ok, msg = self.recorder.start(hands_free=self.config.hands_free)
        if ok:
            self.mic_btn.setProperty("active", "true")
            self.mic_btn.style().unpolish(self.mic_btn)
            self.mic_btn.style().polish(self.mic_btn)
            self.overlay.set_active_state("listening")
            self.footer_lbl.setText("Escuchando… habla y vuelve a pulsar 🎤 para enviar")
        else:
            self.overlay.show_subtitle(msg, duration_s=4.0)
            self.footer_lbl.setText(msg)

    def _handle_audio_utterance(self, wav_bytes: bytes) -> None:
        def worker() -> None:
            text = self.transcriber.transcribe(wav_bytes, self.config)
            self._transcript_ready.emit(text)

        threading.Thread(target=worker, name="skydive-stt", daemon=True).start()

    def _on_transcript_ready(self, text: str) -> None:
        if not text:
            if not self.recorder.is_recording:
                self.overlay.set_active_state("idle")
                self.footer_lbl.setText("No se entendió audio (revisa micrófono o API Key).")
            return
        self.overlay.show_subtitle(f"Tú: {text}", duration_s=3.5)
        self.orchestrator.submit_instruction(text)

    def emergency_stop(self) -> None:
        self.speaker.stop()
        if self.recorder.is_recording:
            self.recorder.stop(emit_utterance=False)
            self.mic_btn.setProperty("active", "false")
            self.mic_btn.style().unpolish(self.mic_btn)
            self.mic_btn.style().polish(self.mic_btn)
            self.waveform.set_level(0.0, False)
        self.confirm_widget.setVisible(False)
        self.orchestrator.stop_now("Detenido (Esc×2).")
        self.overlay.clear_annotations()
        self.overlay.show_subtitle("SkyDive detenido.", duration_s=2.0)

    def open_settings(self) -> None:
        mons = len(self.capturer.list_monitors())
        dlg = SettingsDialog(self.config, monitor_count=mons, parent=self)
        if dlg.exec():
            self.config = dlg.get_config()
            self.config.save()
            self.speaker.enabled = self.config.speak_replies
            self.speaker.voice = self.config.tts_voice
            self.orchestrator.update_config(self.config)
            idx = self.mode_combo.findData(self.config.mode)
            if idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(idx)
                self.mode_combo.blockSignals(False)
            self.footer_lbl.setText(self._provider_badge_text())
            self.overlay.show_subtitle("Configuración guardada.", duration_s=2.5)

    def quit_app(self) -> None:
        self.emergency_stop()
        self.emergency_monitor.stop()
        self.capturer.stop()
        self.tray.hide()
        self.overlay.close()
        self.close()
        QApplication.quit()
