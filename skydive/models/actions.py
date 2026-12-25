"""Typed action dataclasses and resilient streaming NDJSON parser.

All spatial coordinates use normalized [0, 1000] integers across the active monitor.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, Union

ShapeType = Literal["circle", "arrow", "box", "pulse"]
ButtonType = Literal["left", "right", "middle"]


def clamp_coord(value: Any, default: int = 500) -> int:
    """Clamp a coordinate value into normalized [0, 1000] space."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN check
        return default
    return max(0, min(1000, int(round(num))))


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "si", "sí")
    return default


@dataclass(frozen=True)
class SayAction:
    text: str
    kind: str = "say"


@dataclass(frozen=True)
class AnnotateAction:
    shape: ShapeType = "circle"
    x: int = 500
    y: int = 500
    x2: int = 500
    y2: int = 500
    label: str = ""
    color: str = "#38bdf8"
    duration_ms: int = 4000
    kind: str = "annotate"


@dataclass(frozen=True)
class ClearAnnotationsAction:
    kind: str = "clear_annotations"


@dataclass(frozen=True)
class ClickAction:
    x: int = 500
    y: int = 500
    button: ButtonType = "left"
    clicks: int = 1
    label: str = ""
    kind: str = "click"


@dataclass(frozen=True)
class MoveAction:
    x: int = 500
    y: int = 500
    kind: str = "move"


@dataclass(frozen=True)
class DragAction:
    x1: int = 0
    y1: int = 0
    x2: int = 0
    y2: int = 0
    button: ButtonType = "left"
    kind: str = "drag"


@dataclass(frozen=True)
class ScrollAction:
    x: int = 500
    y: int = 500
    dy: int = -4
    kind: str = "scroll"


@dataclass(frozen=True)
class TypeTextAction:
    text: str = ""
    press_enter: bool = False
    kind: str = "type_text"


@dataclass(frozen=True)
class PressKeyAction:
    key: str = "enter"
    kind: str = "press_key"


@dataclass(frozen=True)
class HotkeyAction:
    keys: tuple[str, ...] = ()
    kind: str = "hotkey"


@dataclass(frozen=True)
class OpenTargetAction:
    target: str = ""
    kind: str = "open_target"


@dataclass(frozen=True)
class WaitAction:
    ms: int = 500
    kind: str = "wait"


@dataclass(frozen=True)
class AskConfirmAction:
    reason: str = ""
    kind: str = "ask_confirm"


@dataclass(frozen=True)
class DoneAction:
    summary: str = ""
    kind: str = "done"


Action = Union[
    SayAction,
    AnnotateAction,
    ClearAnnotationsAction,
    ClickAction,
    MoveAction,
    DragAction,
    ScrollAction,
    TypeTextAction,
    PressKeyAction,
    HotkeyAction,
    OpenTargetAction,
    WaitAction,
    AskConfirmAction,
    DoneAction,
]

_CODE_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*|\s*```$")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def parse_action_dict(data: dict[str, Any]) -> Action | None:
    """Convert a parsed JSON dict into a typed Action, or None if unrecognized."""
    raw_kind = str(data.get("action") or data.get("type") or data.get("kind") or "").strip().lower()
    if not raw_kind:
        return None

    # Friendly aliases models sometimes emit
    aliases = {
        "speak": "say",
        "message": "say",
        "draw": "annotate",
        "highlight": "annotate",
        "clear": "clear_annotations",
        "double_click": "click",
        "right_click": "click",
        "type": "type_text",
        "write": "type_text",
        "key": "press_key",
        "shortcut": "hotkey",
        "open": "open_target",
        "launch": "open_target",
        "confirm": "ask_confirm",
        "finish": "done",
    }
    kind = aliases.get(raw_kind, raw_kind)

    if kind == "say":
        text = str(data.get("text") or data.get("message") or "").strip()
        return SayAction(text=text) if text else None

    if kind == "annotate":
        shape_raw = str(data.get("shape") or "circle").strip().lower()
        shape: ShapeType = shape_raw if shape_raw in ("circle", "arrow", "box", "pulse") else "circle"  # type: ignore[assignment]
        color_raw = str(data.get("color") or "#38bdf8").strip()
        color = color_raw if _HEX_COLOR_RE.match(color_raw) else "#38bdf8"
        x = clamp_coord(data.get("x"), 500)
        y = clamp_coord(data.get("y"), 500)
        x2 = clamp_coord(data.get("x2"), x)
        y2 = clamp_coord(data.get("y2"), y)
        duration_ms = max(300, min(30000, _as_int(data.get("duration_ms"), 4000)))
        label = str(data.get("label") or "").strip()[:120]
        return AnnotateAction(
            shape=shape,
            x=x,
            y=y,
            x2=x2,
            y2=y2,
            label=label,
            color=color,
            duration_ms=duration_ms,
        )

    if kind == "clear_annotations":
        return ClearAnnotationsAction()

    if kind == "click":
        btn_raw = str(data.get("button") or ("right" if raw_kind == "right_click" else "left")).strip().lower()
        button: ButtonType = btn_raw if btn_raw in ("left", "right", "middle") else "left"  # type: ignore[assignment]
        default_clicks = 2 if raw_kind == "double_click" else 1
        clicks = max(1, min(3, _as_int(data.get("clicks"), default_clicks)))
        return ClickAction(
            x=clamp_coord(data.get("x"), 500),
            y=clamp_coord(data.get("y"), 500),
            button=button,
            clicks=clicks,
            label=str(data.get("label") or "").strip()[:120],
        )

    if kind == "move":
        return MoveAction(
            x=clamp_coord(data.get("x"), 500),
            y=clamp_coord(data.get("y"), 500),
        )

    if kind == "drag":
        btn_raw = str(data.get("button") or "left").strip().lower()
        button = btn_raw if btn_raw in ("left", "right", "middle") else "left"  # type: ignore[assignment]
        return DragAction(
            x1=clamp_coord(data.get("x1", data.get("x")), 500),
            y1=clamp_coord(data.get("y1", data.get("y")), 500),
            x2=clamp_coord(data.get("x2"), 500),
            y2=clamp_coord(data.get("y2"), 500),
            button=button,
        )

    if kind == "scroll":
        return ScrollAction(
            x=clamp_coord(data.get("x"), 500),
            y=clamp_coord(data.get("y"), 500),
            dy=max(-30, min(30, _as_int(data.get("dy"), -4))),
        )

    if kind == "type_text":
        text = str(data.get("text") if data.get("text") is not None else "")
        press_enter = _as_bool(data.get("press_enter"), False)
        if not text and not press_enter:
            return None
        return TypeTextAction(text=text, press_enter=press_enter)

    if kind == "press_key":
        key = str(data.get("key") or "").strip().lower()
        return PressKeyAction(key=key) if key else None

    if kind == "hotkey":
        raw_keys = data.get("keys")
        if isinstance(raw_keys, str):
            parts = [p.strip().lower() for p in re.split(r"[+\s,]+", raw_keys) if p.strip()]
        elif isinstance(raw_keys, list):
            parts = [str(p).strip().lower() for p in raw_keys if str(p).strip()]
        else:
            parts = []
        return HotkeyAction(keys=tuple(parts)) if parts else None

    if kind == "open_target":
        target = str(data.get("target") or data.get("app") or data.get("url") or "").strip()
        return OpenTargetAction(target=target) if target else None

    if kind == "wait":
        ms = max(50, min(15000, _as_int(data.get("ms"), 500)))
        return WaitAction(ms=ms)

    if kind == "ask_confirm":
        reason = str(data.get("reason") or data.get("text") or "Confirmar acción sensible").strip()
        return AskConfirmAction(reason=reason)

    if kind == "done":
        summary = str(data.get("summary") or data.get("text") or "Listo.").strip()
        return DoneAction(summary=summary)

    return None


def _strip_line(line: str) -> str:
    cleaned = line.strip()
    if cleaned.startswith("```"):
        cleaned = _CODE_FENCE_RE.sub("", cleaned).strip()
    if cleaned.startswith("data:"):
        cleaned = cleaned[5:].strip()
    if cleaned.endswith(","):
        cleaned = cleaned[:-1].strip()
    return cleaned


def _extract_balanced_json(text: str) -> tuple[str | None, str]:
    """Find the first complete balanced JSON object inside text, returning (json_str, remainder)."""
    start = text.find("{")
    if start == -1:
        return None, text
    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : idx + 1], text[idx + 1 :]
    return None, text[start:]


def parse_action_line(line: str) -> Action | None:
    """Parse a single line (possibly containing markdown fences or prefix prose) into an Action."""
    cleaned = _strip_line(line)
    if not cleaned or cleaned in ("[DONE]", "```"):
        return None
    json_str, _ = _extract_balanced_json(cleaned)
    if not json_str:
        return None
    try:
        obj = json.loads(json_str)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    return parse_action_dict(obj)


class StreamingActionParser:
    """Incrementally parses streamed LLM text chunks into typed Actions as soon as each JSON completes."""

    def __init__(self) -> None:
        self._buffer: str = ""

    def feed(self, chunk: str) -> list[Action]:
        if not chunk:
            return []
        self._buffer += chunk
        actions: list[Action] = []
        # Strip markdown fences progressively
        self._buffer = self._buffer.replace("```json", "\n").replace("```ndjson", "\n").replace("```", "\n")

        while True:
            json_str, remainder = _extract_balanced_json(self._buffer)
            if json_str is None:
                # Keep from first '{' onward (discard irrelevant prose before it)
                brace = self._buffer.find("{")
                if brace == -1:
                    if len(self._buffer) > 4096:
                        self._buffer = self._buffer[-512:]
                else:
                    self._buffer = self._buffer[brace:]
                break
            self._buffer = remainder
            try:
                obj = json.loads(json_str)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                act = parse_action_dict(obj)
                if act is not None:
                    actions.append(act)
        return actions

    def flush(self) -> list[Action]:
        """Attempt to parse any trailing buffered object at end of stream."""
        actions = self.feed("\n")
        self._buffer = ""
        return actions
