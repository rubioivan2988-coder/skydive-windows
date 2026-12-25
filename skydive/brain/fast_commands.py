"""Instant (<5 ms, zero API call) bilingual Spanish/English command matcher."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from skydive.models.actions import (
    Action,
    ClearAnnotationsAction,
    HotkeyAction,
    OpenTargetAction,
    PressKeyAction,
    SayAction,
    ScrollAction,
    TypeTextAction,
)


def _normalize(text: str) -> str:
    lowered = text.strip().lower()
    # Strip trailing punctuation
    lowered = re.sub(r"[.!?,;:¡¿]+$", "", lowered).strip()
    lowered = re.sub(r"^[¡¿]+", "", lowered).strip()
    # Remove accents for robust voice recognition matching
    nfkd = unicodedata.normalize("NFKD", lowered)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


@dataclass(frozen=True)
class FastCommandResult:
    stop_signal: bool = False
    actions: tuple[Action, ...] = ()


_EXACT_COMMANDS: dict[str, FastCommandResult] = {
    # Emergency / Stop
    "para": FastCommandResult(stop_signal=True),
    "parar": FastCommandResult(stop_signal=True),
    "detente": FastCommandResult(stop_signal=True),
    "detener": FastCommandResult(stop_signal=True),
    "alto": FastCommandResult(stop_signal=True),
    "cancela": FastCommandResult(stop_signal=True),
    "cancelar": FastCommandResult(stop_signal=True),
    "stop": FastCommandResult(stop_signal=True),
    # Scrolling
    "baja": FastCommandResult(actions=(SayAction("Bajando."), ScrollAction(500, 500, -5))),
    "bajar": FastCommandResult(actions=(SayAction("Bajando."), ScrollAction(500, 500, -5))),
    "scroll abajo": FastCommandResult(actions=(ScrollAction(500, 500, -5),)),
    "desplaza abajo": FastCommandResult(actions=(ScrollAction(500, 500, -5),)),
    "desplazar abajo": FastCommandResult(actions=(ScrollAction(500, 500, -5),)),
    "scroll down": FastCommandResult(actions=(ScrollAction(500, 500, -5),)),
    "sube": FastCommandResult(actions=(SayAction("Subiendo."), ScrollAction(500, 500, 5))),
    "subir": FastCommandResult(actions=(SayAction("Subiendo."), ScrollAction(500, 500, 5))),
    "scroll arriba": FastCommandResult(actions=(ScrollAction(500, 500, 5),)),
    "desplaza arriba": FastCommandResult(actions=(ScrollAction(500, 500, 5),)),
    "desplazar arriba": FastCommandResult(actions=(ScrollAction(500, 500, 5),)),
    "scroll up": FastCommandResult(actions=(ScrollAction(500, 500, 5),)),
    # Browser tabs
    "siguiente pestana": FastCommandResult(actions=(SayAction("Siguiente pestaña."), HotkeyAction(("ctrl", "tab")))),
    "next tab": FastCommandResult(actions=(HotkeyAction(("ctrl", "tab")),)),
    "pestana anterior": FastCommandResult(actions=(SayAction("Pestaña anterior."), HotkeyAction(("ctrl", "shift", "tab")))),
    "previous tab": FastCommandResult(actions=(HotkeyAction(("ctrl", "shift", "tab")),)),
    "nueva pestana": FastCommandResult(actions=(SayAction("Nueva pestaña."), HotkeyAction(("ctrl", "t")))),
    "new tab": FastCommandResult(actions=(HotkeyAction(("ctrl", "t")),)),
    "cierra pestana": FastCommandResult(actions=(SayAction("Cerrando pestaña."), HotkeyAction(("ctrl", "w")))),
    "cerrar pestana": FastCommandResult(actions=(SayAction("Cerrando pestaña."), HotkeyAction(("ctrl", "w")))),
    "close tab": FastCommandResult(actions=(HotkeyAction(("ctrl", "w")),)),
    "recarga": FastCommandResult(actions=(SayAction("Recargando."), HotkeyAction(("ctrl", "r")))),
    "recargar": FastCommandResult(actions=(SayAction("Recargando."), HotkeyAction(("ctrl", "r")))),
    # Editing shortcuts
    "copia": FastCommandResult(actions=(SayAction("Copiado."), HotkeyAction(("ctrl", "c")))),
    "copiar": FastCommandResult(actions=(SayAction("Copiado."), HotkeyAction(("ctrl", "c")))),
    "copy": FastCommandResult(actions=(HotkeyAction(("ctrl", "c")),)),
    "pega": FastCommandResult(actions=(SayAction("Pegando."), HotkeyAction(("ctrl", "v")))),
    "pegar": FastCommandResult(actions=(SayAction("Pegando."), HotkeyAction(("ctrl", "v")))),
    "paste": FastCommandResult(actions=(HotkeyAction(("ctrl", "v")),)),
    "deshacer": FastCommandResult(actions=(SayAction("Deshaciendo."), HotkeyAction(("ctrl", "z")))),
    "undo": FastCommandResult(actions=(HotkeyAction(("ctrl", "z")),)),
    "rehacer": FastCommandResult(actions=(SayAction("Rehaciendo."), HotkeyAction(("ctrl", "y")))),
    "seleccionar todo": FastCommandResult(actions=(HotkeyAction(("ctrl", "a")),)),
    "enter": FastCommandResult(actions=(PressKeyAction("enter"),)),
    "presiona enter": FastCommandResult(actions=(PressKeyAction("enter"),)),
    # Overlay cleanup
    "limpia pantalla": FastCommandResult(actions=(ClearAnnotationsAction(), SayAction("Pantalla limpia."))),
    "limpiar pantalla": FastCommandResult(actions=(ClearAnnotationsAction(), SayAction("Pantalla limpia."))),
    "borra dibujos": FastCommandResult(actions=(ClearAnnotationsAction(), SayAction("Dibujos borrados."))),
    "borrar dibujos": FastCommandResult(actions=(ClearAnnotationsAction(), SayAction("Dibujos borrados."))),
    "clear screen": FastCommandResult(actions=(ClearAnnotationsAction(),)),
    # Common Windows apps
    "abre bloc de notas": FastCommandResult(actions=(SayAction("Abriendo Bloc de notas."), OpenTargetAction("notepad"))),
    "abrir bloc de notas": FastCommandResult(actions=(SayAction("Abriendo Bloc de notas."), OpenTargetAction("notepad"))),
    "abre notepad": FastCommandResult(actions=(SayAction("Abriendo Bloc de notas."), OpenTargetAction("notepad"))),
    "open notepad": FastCommandResult(actions=(OpenTargetAction("notepad"),)),
    "abre calculadora": FastCommandResult(actions=(SayAction("Abriendo Calculadora."), OpenTargetAction("calc"))),
    "abrir calculadora": FastCommandResult(actions=(SayAction("Abriendo Calculadora."), OpenTargetAction("calc"))),
    "abre la calculadora": FastCommandResult(actions=(SayAction("Abriendo Calculadora."), OpenTargetAction("calc"))),
    "open calculator": FastCommandResult(actions=(OpenTargetAction("calc"),)),
    "abre explorador": FastCommandResult(actions=(SayAction("Abriendo Explorador de archivos."), OpenTargetAction("explorer"))),
    "abrir explorador": FastCommandResult(actions=(SayAction("Abriendo Explorador de archivos."), OpenTargetAction("explorer"))),
    "abre el explorador": FastCommandResult(actions=(SayAction("Abriendo Explorador de archivos."), OpenTargetAction("explorer"))),
    "abre archivos": FastCommandResult(actions=(SayAction("Abriendo Explorador de archivos."), OpenTargetAction("explorer"))),
    "abre paint": FastCommandResult(actions=(SayAction("Abriendo Paint."), OpenTargetAction("mspaint"))),
    "abre configuracion": FastCommandResult(actions=(SayAction("Abriendo Configuración."), OpenTargetAction("ms-settings:"))),
    # Zoom
    "acerca": FastCommandResult(actions=(HotkeyAction(("ctrl", "plus")),)),
    "aleja": FastCommandResult(actions=(HotkeyAction(("ctrl", "minus")),)),
}

_TYPE_RE = re.compile(r"^(?:escribe|type|dicta)\s+(.+)$", re.IGNORECASE)
_OPEN_URL_RE = re.compile(r"^(?:abre|abrir|open)\s+(https?://\S+)$", re.IGNORECASE)


def match_fast_command(text: str) -> FastCommandResult | None:
    """Match a spoken/typed instruction to an instant local action without calling any LLM."""
    raw = text.strip()
    if not raw:
        return None
    norm = _normalize(raw)
    if norm in _EXACT_COMMANDS:
        return _EXACT_COMMANDS[norm]

    m_url = _OPEN_URL_RE.match(raw)
    if m_url:
        url = m_url.group(1)
        return FastCommandResult(actions=(SayAction(f"Abriendo {url}"), OpenTargetAction(url)))

    m_type = _TYPE_RE.match(raw)
    if m_type and len(raw) <= 240:
        content = m_type.group(1).strip()
        # Avoid intercepting complex requests like "escribe un correo explicando..."
        if not re.match(r"^(un|una|el|la|los|las|sobre|acerca)\s+", _normalize(content)):
            return FastCommandResult(actions=(TypeTextAction(text=content, press_enter=False),))

    return None
