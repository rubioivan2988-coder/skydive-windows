"""Transparent click-through full-screen overlay with WDA_EXCLUDEFROMCAPTURE and 60 FPS animations."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import math
import sys
import time
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from skydive.models.actions import AnnotateAction
from skydive.screen.capture import norm_to_logical

# Win32 window style constants
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def exclude_from_capture(widget: QWidget) -> None:
    """Apply WDA_EXCLUDEFROMCAPTURE on Windows so mss never sees SkyDive's own HUD or drawings."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
        user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), wintypes.DWORD(WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        pass


def apply_click_through(widget: QWidget) -> None:
    """Apply WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE (64-bit safe).

    NOTE: Never call SetLayeredWindowAttributes on Qt WA_TranslucentBackground widgets;
    it conflicts with Qt's UpdateLayeredWindow per-pixel alpha pipeline.
    """
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
        long_ptr = ctypes.c_ssize_t

        get_fn = user32.GetWindowLongPtrW if is_64 else user32.GetWindowLongW
        set_fn = user32.SetWindowLongPtrW if is_64 else user32.SetWindowLongW
        get_fn.argtypes = [wintypes.HWND, ctypes.c_int]
        get_fn.restype = long_ptr
        set_fn.argtypes = [wintypes.HWND, ctypes.c_int, long_ptr]
        set_fn.restype = long_ptr

        ex_style = int(get_fn(wintypes.HWND(hwnd), GWL_EXSTYLE))
        ex_style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        set_fn(wintypes.HWND(hwnd), GWL_EXSTYLE, long_ptr(ex_style))
    except Exception:
        pass


@dataclass
class _ActiveAnnotation:
    action: AnnotateAction
    created_at: float
    expires_at: float


@dataclass
class _ClickRipple:
    nx: int
    ny: int
    color: str
    created_at: float
    duration_s: float = 0.85


class OverlayWindow(QWidget):
    """Full-screen click-through transparent annotation and live subtitle layer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SkyDive Overlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._annotations: list[_ActiveAnnotation] = []
        self._ripples: list[_ClickRipple] = []
        self._subtitle: str = ""
        self._subtitle_expires: float = 0.0
        self._active_state: str = "idle"  # idle | thinking | acting | listening | paused | error
        self._win32_applied = False

        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60 FPS animation tick when active
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if not self._win32_applied:
            apply_click_through(self)
            exclude_from_capture(self)
            self._win32_applied = True

    def sync_to_screen(self, screen) -> None:
        if screen is not None:
            self.setGeometry(screen.geometry())

    def set_active_state(self, state: str) -> None:
        self._active_state = state
        self._ensure_timer()
        self.update()

    def add_annotation(self, action: AnnotateAction) -> None:
        now = time.monotonic()
        dur = max(0.3, action.duration_ms / 1000.0)
        self._annotations.append(_ActiveAnnotation(action=action, created_at=now, expires_at=now + dur))
        if len(self._annotations) > 24:
            self._annotations = self._annotations[-24:]
        self._ensure_timer()
        self.update()

    def add_click_ripple(self, nx: int, ny: int, color: str = "#38bdf8") -> None:
        self._ripples.append(_ClickRipple(nx=nx, ny=ny, color=color, created_at=time.monotonic()))
        self._ensure_timer()
        self.update()

    def show_subtitle(self, text: str, duration_s: float = 6.0) -> None:
        self._subtitle = text.strip()
        self._subtitle_expires = time.monotonic() + max(2.0, duration_s)
        self._ensure_timer()
        self.update()

    def clear_annotations(self) -> None:
        self._annotations.clear()
        self._ripples.clear()
        self.update()

    def _ensure_timer(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self) -> None:
        now = time.monotonic()
        self._annotations = [a for a in self._annotations if a.expires_at > now]
        self._ripples = [r for r in self._ripples if now - r.created_at < r.duration_s]
        if self._subtitle and now > self._subtitle_expires:
            self._subtitle = ""
        has_work = bool(self._annotations or self._ripples or self._subtitle or self._active_state in ("thinking", "acting", "listening"))
        self.update()
        if not has_work and self._timer.isActive():
            self._timer.stop()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        now = time.monotonic()
        w = self.width()
        h = self.height()

        # Subtle glowing edge frame when actively listening, thinking, or driving
        if self._active_state in ("thinking", "acting", "listening"):
            pulse = 0.55 + 0.45 * math.sin(now * 4.5)
            base_color = {
                "listening": QColor(34, 197, 94, int(90 * pulse)),
                "thinking": QColor(99, 102, 241, int(95 * pulse)),
                "acting": QColor(56, 189, 248, int(115 * pulse)),
            }[self._active_state]
            pen = QPen(base_color, 6)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(3, 3, w - 6, h - 6), 10, 10)

        # Draw active annotations
        for item in self._annotations:
            act = item.action
            age = now - item.created_at
            remaining = item.expires_at - now
            fade = min(1.0, age / 0.16) * min(1.0, max(0.0, remaining / 0.4))
            color = QColor(act.color)
            color.setAlphaF(fade)

            lx, ly = norm_to_logical(act.x, act.y, w, h)
            lx2, ly2 = norm_to_logical(act.x2, act.y2, w, h)

            if act.shape == "circle":
                self._draw_circle(painter, lx, ly, color, act.label, now, fade)
            elif act.shape == "pulse":
                self._draw_pulse(painter, lx, ly, color, act.label, now, fade)
            elif act.shape == "arrow":
                self._draw_arrow(painter, lx, ly, lx2, ly2, color, act.label, fade)
            elif act.shape == "box":
                self._draw_box(painter, lx, ly, color, act.label, fade)

        # Draw click ripples
        for rip in self._ripples:
            t = (now - rip.created_at) / rip.duration_s
            if 0.0 <= t <= 1.0:
                rx, ry = norm_to_logical(rip.nx, rip.ny, w, h)
                col = QColor(rip.color)
                col.setAlphaF(1.0 - t)
                radius = 12 + t * 54
                painter.setPen(QPen(col, max(1.5, 4.0 * (1.0 - t))))
                fill = QColor(rip.color)
                fill.setAlphaF(0.22 * (1.0 - t))
                painter.setBrush(fill)
                painter.drawEllipse(QPointF(rx, ry), radius, radius)

        # Draw top-center floating subtitle banner
        if self._subtitle:
            self._draw_subtitle(painter, w, self._subtitle, min(1.0, max(0.0, (self._subtitle_expires - now) / 0.5)))

        painter.end()

    def _draw_circle(self, painter: QPainter, x: float, y: float, color: QColor, label: str, now: float, fade: float) -> None:
        r = 34 + 5 * math.sin(now * 6.0)
        glow = QColor(color)
        glow.setAlphaF(0.28 * fade)
        painter.setPen(QPen(glow, 12))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(x, y), r, r)

        painter.setPen(QPen(color, 3.5))
        painter.drawEllipse(QPointF(x, y), r, r)
        if label:
            self._draw_label_pill(painter, x, y - r - 28, label, color, fade)

    def _draw_pulse(self, painter: QPainter, x: float, y: float, color: QColor, label: str, now: float, fade: float) -> None:
        phase = (now * 1.6) % 1.0
        r = 16 + phase * 42
        ring = QColor(color)
        ring.setAlphaF((1.0 - phase) * fade)
        painter.setPen(QPen(ring, 3.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(x, y), r, r)

        dot = QColor(color)
        dot.setAlphaF(fade)
        painter.setBrush(dot)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(x, y), 7, 7)
        if label:
            self._draw_label_pill(painter, x, y - 48, label, color, fade)

    def _draw_arrow(
        self,
        painter: QPainter,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        color: QColor,
        label: str,
        fade: float,
    ) -> None:
        glow = QColor(color)
        glow.setAlphaF(0.32 * fade)
        painter.setPen(QPen(glow, 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        painter.setPen(QPen(color, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        angle = math.atan2(y2 - y1, x2 - x1)
        head_len = 18
        p1 = QPointF(x2 - head_len * math.cos(angle - 0.45), y2 - head_len * math.sin(angle - 0.45))
        p2 = QPointF(x2 - head_len * math.cos(angle + 0.45), y2 - head_len * math.sin(angle + 0.45))
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([QPointF(x2, y2), p1, p2]))
        if label:
            self._draw_label_pill(painter, (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 24, label, color, fade)

    def _draw_box(self, painter: QPainter, x: float, y: float, color: QColor, label: str, fade: float) -> None:
        font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        txt = label or "Objetivo"
        tw = fm.horizontalAdvance(txt)
        bw = max(120, tw + 34)
        bh = 44
        rect = QRectF(x - bw / 2.0, y - bh / 2.0, bw, bh)

        bg = QColor(15, 23, 42, int(225 * fade))
        painter.setBrush(bg)
        painter.setPen(QPen(color, 2.5))
        painter.drawRoundedRect(rect, 12, 12)

        text_color = QColor(248, 250, 252, int(255 * fade))
        painter.setPen(text_color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)

    def _draw_label_pill(self, painter: QPainter, cx: float, cy: float, label: str, color: QColor, fade: float) -> None:
        font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(label)
        pw = tw + 22
        ph = 26
        x = max(12.0, min(self.width() - pw - 12.0, cx - pw / 2.0))
        y = max(12.0, min(self.height() - ph - 12.0, cy))
        rect = QRectF(x, y, pw, ph)
        bg = QColor(15, 23, 42, int(225 * fade))
        painter.setBrush(bg)
        painter.setPen(QPen(color, 1.5))
        painter.drawRoundedRect(rect, 13, 13)
        txt_col = QColor(248, 250, 252, int(255 * fade))
        painter.setPen(txt_col)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    def _draw_subtitle(self, painter: QPainter, w: int, text: str, fade: float) -> None:
        font = QFont("Segoe UI", 12, QFont.Weight.Medium)
        painter.setFont(font)
        fm = painter.fontMetrics()
        max_w = min(760, w - 80)
        elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, max_w - 40)
        tw = fm.horizontalAdvance(elided)
        pw = min(max_w, max(200, tw + 44))
        ph = 44
        rect = QRectF((w - pw) / 2.0, 26, pw, ph)

        path = QPainterPath()
        path.addRoundedRect(rect, 22, 22)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor(15, 23, 42, int(235 * fade)))
        grad.setColorAt(1.0, QColor(30, 41, 59, int(235 * fade)))
        painter.fillPath(path, grad)
        painter.setPen(QPen(QColor(56, 189, 248, int(190 * fade)), 1.5))
        painter.drawPath(path)

        painter.setPen(QColor(248, 250, 252, int(255 * fade)))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, elided)
