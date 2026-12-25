"""Spanish Settings Dialog for AI providers, API keys, live model discovery, voice, and safety."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from skydive.brain.providers import create_provider
from skydive.config import AppConfig

DARK_STYLE = """
QDialog {
    background-color: #0f172a;
    color: #f1f5f9;
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 13px;
}
QLabel { color: #e2e8f0; }
QLabel#subtitle { color: #94a3b8; font-size: 12px; }
QLineEdit, QComboBox, QSpinBox {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 7px 10px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #38bdf8;
}
QPushButton {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton:hover { background-color: #334155; }
QPushButton#primary {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #ffffff;
}
QPushButton#primary:hover { background-color: #0369a1; }
QCheckBox { color: #e2e8f0; spacing: 8px; }
"""


class SettingsDialog(QDialog):
    _models_loaded = Signal(list, str)

    def __init__(self, config: AppConfig, monitor_count: int = 1, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configuración — SkyDive para Windows")
        self.setMinimumWidth(520)
        self.setStyleSheet(DARK_STYLE)
        self._config = AppConfig(**config.__dict__)
        self._monitor_count = max(1, monitor_count)

        self._models_loaded.connect(self._on_models_loaded)
        self._build_ui()
        self._load_values()
        self._update_provider_visibility()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 18, 20, 18)

        title = QLabel("Ajustes de SkyDive para Windows")
        title.setStyleSheet("font-size: 17px; font-weight: 700; color: #f8fafc;")
        layout.addWidget(title)

        hint = QLabel(
            'Consigue una clave gratuita de Google Gemini en '
            '<a style="color:#38bdf8;" href="https://aistudio.google.com/apikey">aistudio.google.com/apikey</a> '
            'y pégala abajo para control real de pantalla y voz.'
        )
        hint.setObjectName("subtitle")
        hint.setOpenExternalLinks(True)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.provider_combo = QComboBox()
        self.provider_combo.addItem("Google Gemini (Recomendado — tiene plan gratis)", "gemini")
        self.provider_combo.addItem("OpenAI (GPT-4o / API compatible)", "openai")
        self.provider_combo.addItem("OpenRouter (múltiples modelos)", "openrouter")
        self.provider_combo.addItem("Ollama Local (100% gratis y offline)", "ollama")
        self.provider_combo.addItem("Modo Demo (sin clave API)", "demo")
        self.provider_combo.currentIndexChanged.connect(self._update_provider_visibility)
        form.addRow("Proveedor de IA:", self.provider_combo)

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Pega aquí tu API Key...")
        self.api_key_label = QLabel("API Key:")
        form.addRow(self.api_key_label, self.api_key_edit)

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("http://127.0.0.1:11434")
        self.url_label = QLabel("URL servidor:")
        form.addRow(self.url_label, self.url_edit)

        model_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        model_row.addWidget(self.model_combo, 1)
        self.detect_btn = QPushButton("Detectar modelos")
        self.detect_btn.clicked.connect(self._detect_models)
        model_row.addWidget(self.detect_btn)
        form.addRow("Modelo:", model_row)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("⚡ Controlar (mueve ratón y teclado real)", "drive")
        self.mode_combo.addItem("🎯 Modo Guía (solo dibuja y explica en pantalla)", "guide")
        self.mode_combo.addItem("🧪 Simular (muestra intención sin hacer clic)", "dry_run")
        form.addRow("Modo inicial:", self.mode_combo)

        self.speed_combo = QComboBox()
        self.speed_combo.addItem("Lenta (fácil de seguir)", "slow")
        self.speed_combo.addItem("Normal (equilibrada)", "normal")
        self.speed_combo.addItem("Rápida", "fast")
        self.speed_combo.addItem("Instantánea", "instant")
        form.addRow("Velocidad ratón:", self.speed_combo)

        self.monitor_spin = QSpinBox()
        self.monitor_spin.setRange(1, max(1, self._monitor_count))
        form.addRow("Monitor activo:", self.monitor_spin)

        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(1, 40)
        form.addRow("Pasos máx. por orden:", self.steps_spin)

        self.tts_voice_combo = QComboBox()
        self.tts_voice_combo.addItem("Español (México) — Dalia", "es-MX-DaliaNeural")
        self.tts_voice_combo.addItem("Español (México) — Jorge", "es-MX-JorgeNeural")
        self.tts_voice_combo.addItem("Español (España) — Álvaro", "es-ES-AlvaroNeural")
        self.tts_voice_combo.addItem("Español (España) — Elvira", "es-ES-ElviraNeural")
        form.addRow("Voz de respuesta:", self.tts_voice_combo)

        layout.addLayout(form)

        self.speak_check = QCheckBox("Hablar respuestas en voz alta")
        self.confirm_check = QCheckBox("Pedir confirmación antes de acciones sensibles (pagos, borrar, contraseñas)")
        self.hands_free_check = QCheckBox("Modo manos libres continuo (detecta tu voz automáticamente)")
        layout.addWidget(self.speak_check)
        layout.addWidget(self.confirm_check)
        layout.addWidget(self.hands_free_check)

        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("subtitle")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancelar")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Guardar ajustes")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._save_and_accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _load_values(self) -> None:
        idx = self.provider_combo.findData(self._config.provider)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        self.model_combo.setCurrentText(self._config.model)

        mode_idx = self.mode_combo.findData(self._config.mode)
        if mode_idx >= 0:
            self.mode_combo.setCurrentIndex(mode_idx)
        spd_idx = self.speed_combo.findData(self._config.mouse_speed)
        if spd_idx >= 0:
            self.speed_combo.setCurrentIndex(spd_idx)
        voice_idx = self.tts_voice_combo.findData(self._config.tts_voice)
        if voice_idx >= 0:
            self.tts_voice_combo.setCurrentIndex(voice_idx)

        self.monitor_spin.setValue(min(self.monitor_spin.maximum(), self._config.monitor_index))
        self.steps_spin.setValue(self._config.max_steps)
        self.speak_check.setChecked(self._config.speak_replies)
        self.confirm_check.setChecked(self._config.confirm_sensitive)
        self.hands_free_check.setChecked(self._config.hands_free)

    def _current_provider(self) -> str:
        return str(self.provider_combo.currentData())

    def _update_provider_visibility(self) -> None:
        p = self._current_provider()
        needs_key = p in ("gemini", "openai", "openrouter")
        needs_url = p in ("ollama", "openai", "openrouter")
        self.api_key_label.setVisible(needs_key)
        self.api_key_edit.setVisible(needs_key)
        self.url_label.setVisible(needs_url)
        self.url_edit.setVisible(needs_url)

        if p == "gemini":
            self.api_key_edit.setText(self._config.gemini_api_key)
            if not self.model_combo.currentText() or self.model_combo.currentText() == "demo-offline":
                self.model_combo.setCurrentText("gemini-flash-latest")
        elif p == "openai":
            self.api_key_edit.setText(self._config.openai_api_key)
            self.url_edit.setText(self._config.custom_base_url or "https://api.openai.com/v1")
            if self.model_combo.currentText() in ("demo-offline", "gemini-flash-latest"):
                self.model_combo.setCurrentText("gpt-4o-mini")
        elif p == "openrouter":
            self.api_key_edit.setText(self._config.openrouter_api_key)
            self.url_edit.setText(self._config.custom_base_url or "https://openrouter.ai/api/v1")
        elif p == "ollama":
            self.url_edit.setText(self._config.ollama_url or "http://127.0.0.1:11434")
            if self.model_combo.currentText() in ("demo-offline", "gemini-flash-latest"):
                self.model_combo.setCurrentText("llama3.2-vision")
        else:
            self.model_combo.setCurrentText("demo-offline")

    def _capture_into_config(self) -> AppConfig:
        p = self._current_provider()
        cfg = AppConfig(**self._config.__dict__)
        cfg.provider = p
        cfg.model = self.model_combo.currentText().strip() or "gemini-flash-latest"
        if p == "gemini":
            cfg.gemini_api_key = self.api_key_edit.text().strip()
        elif p == "openai":
            cfg.openai_api_key = self.api_key_edit.text().strip()
            cfg.custom_base_url = self.url_edit.text().strip()
        elif p == "openrouter":
            cfg.openrouter_api_key = self.api_key_edit.text().strip()
            cfg.custom_base_url = self.url_edit.text().strip()
        elif p == "ollama":
            cfg.ollama_url = self.url_edit.text().strip() or "http://127.0.0.1:11434"
        cfg.mode = str(self.mode_combo.currentData())
        cfg.mouse_speed = str(self.speed_combo.currentData())
        cfg.monitor_index = int(self.monitor_spin.value())
        cfg.max_steps = int(self.steps_spin.value())
        cfg.tts_voice = str(self.tts_voice_combo.currentData())
        cfg.speak_replies = self.speak_check.isChecked()
        cfg.confirm_sensitive = self.confirm_check.isChecked()
        cfg.hands_free = self.hands_free_check.isChecked()
        cfg.first_run_completed = True
        return cfg

    def _detect_models(self) -> None:
        cfg = self._capture_into_config()
        self.detect_btn.setEnabled(False)
        self.status_lbl.setText("Consultando modelos disponibles…")

        def worker() -> None:
            try:
                provider = create_provider(cfg)
                models = provider.list_models()
                self._models_loaded.emit(models, f"Conexión OK — {len(models)} modelos encontrados.")
            except Exception as exc:
                self._models_loaded.emit([], f"Error de conexión: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_models_loaded(self, models: list, message: str) -> None:
        self.detect_btn.setEnabled(True)
        self.status_lbl.setText(message)
        if models:
            current = self.model_combo.currentText()
            self.model_combo.clear()
            self.model_combo.addItems(models)
            if current in models:
                self.model_combo.setCurrentText(current)

    def _save_and_accept(self) -> None:
        self._config = self._capture_into_config()
        self.accept()

    def get_config(self) -> AppConfig:
        return self._config
