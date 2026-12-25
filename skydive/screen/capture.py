"""High-speed screen capture with Per-Monitor DPI Awareness V2 and frame diffing."""

from __future__ import annotations

import base64
import ctypes
import io
import sys
import threading
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image

try:
    import mss
except Exception:  # pragma: no cover - optional fallback in headless containers
    mss = None  # type: ignore[assignment]


_dpi_initialized = False


def enable_dpi_awareness() -> None:
    """Enable Windows Per-Monitor DPI Awareness V2 once at startup."""
    global _dpi_initialized
    if _dpi_initialized or sys.platform != "win32":
        _dpi_initialized = True
        return
    try:
        user32 = ctypes.windll.user32
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            _dpi_initialized = True
            return
    except Exception:
        pass
    try:
        shcore = ctypes.windll.shcore
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        if shcore.SetProcessDpiAwareness(2) == 0:
            _dpi_initialized = True
            return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
    _dpi_initialized = True


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    left: int
    top: int
    width: int
    height: int

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.left + self.width and self.top <= y < self.top + self.height


def norm_to_physical(nx: float, ny: float, monitor: MonitorInfo) -> tuple[int, int]:
    """Map normalized [0, 1000] coords to physical desktop pixel coords for a monitor."""
    cx = max(0.0, min(1000.0, float(nx)))
    cy = max(0.0, min(1000.0, float(ny)))
    px = monitor.left + int(round((cx / 1000.0) * max(1, monitor.width - 1)))
    py = monitor.top + int(round((cy / 1000.0) * max(1, monitor.height - 1)))
    return px, py


def norm_to_logical(nx: float, ny: float, widget_width: int, widget_height: int) -> tuple[float, float]:
    """Map normalized [0, 1000] coords to logical Qt widget coords (DPI-independent)."""
    cx = max(0.0, min(1000.0, float(nx)))
    cy = max(0.0, min(1000.0, float(ny)))
    lx = (cx / 1000.0) * max(1, widget_width - 1)
    ly = (cy / 1000.0) * max(1, widget_height - 1)
    return lx, ly


def frame_diff_score(prev_thumb: np.ndarray | None, curr_thumb: np.ndarray | None) -> float:
    """Compute fast grayscale mean absolute difference in [0.0, 255.0]."""
    if prev_thumb is None or curr_thumb is None or prev_thumb.shape != curr_thumb.shape:
        return 255.0
    diff = np.abs(prev_thumb.astype(np.int16) - curr_thumb.astype(np.int16))
    return float(diff.mean())


def _make_thumb(img: Image.Image) -> np.ndarray:
    gray = img.convert("L").resize((32, 18), Image.Resampling.BILINEAR)
    return np.asarray(gray, dtype=np.uint8)


def _encode_jpeg(img: Image.Image, max_size: tuple[int, int] = (1280, 720), quality: int = 75) -> bytes:
    rgb = img.convert("RGB")
    if rgb.width > max_size[0] or rgb.height > max_size[1]:
        rgb.thumbnail(max_size, Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


@dataclass
class ScreenFrame:
    jpeg_bytes: bytes
    jpeg_b64: str
    width: int
    height: int
    thumb: np.ndarray
    monitor: MonitorInfo
    timestamp: float


class ScreenCapturer:
    """Continuously buffers the latest desktop frame on a daemon thread using mss."""

    def __init__(self, monitor_index: int = 1, active_fps: float = 4.0, idle_fps: float = 0.5) -> None:
        self.monitor_index = max(1, monitor_index)
        self.active_fps = active_fps
        self.idle_fps = idle_fps
        self._lock = threading.Lock()
        self._latest: ScreenFrame | None = None
        self._active = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._monitor = MonitorInfo(index=1, left=0, top=0, width=1920, height=1080)
        self._synthetic_mode = False

    def list_monitors(self) -> list[MonitorInfo]:
        if mss is None:
            return [self._monitor]
        try:
            with mss.mss() as sct:
                mons = sct.monitors
                if len(mons) <= 1:
                    m = mons[0]
                    return [MonitorInfo(1, int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"]))]
                return [
                    MonitorInfo(idx, int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"]))
                    for idx, m in enumerate(mons[1:], start=1)
                ]
        except Exception:
            return [self._monitor]

    def get_monitor(self) -> MonitorInfo:
        mons = self.list_monitors()
        for m in mons:
            if m.index == self.monitor_index:
                self._monitor = m
                return m
        self._monitor = mons[0]
        return self._monitor

    def set_monitor(self, index: int) -> None:
        self.monitor_index = max(1, index)
        self.get_monitor()

    def set_active(self, active: bool) -> None:
        self._active = active

    @property
    def is_synthetic(self) -> bool:
        return self._synthetic_mode

    def capture_once(self) -> ScreenFrame:
        """Capture a single fresh frame immediately (falls back cleanly if display is unavailable)."""
        now = time.monotonic()
        if mss is not None and not self._synthetic_mode:
            try:
                with mss.mss() as sct:
                    mons = sct.monitors
                    idx = self.monitor_index if self.monitor_index < len(mons) else 1
                    if idx >= len(mons):
                        idx = 0
                    raw_mon = mons[idx]
                    mon = MonitorInfo(
                        index=max(1, idx),
                        left=int(raw_mon["left"]),
                        top=int(raw_mon["top"]),
                        width=int(raw_mon["width"]),
                        height=int(raw_mon["height"]),
                    )
                    shot = sct.grab(raw_mon)
                    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    jpeg = _encode_jpeg(img)
                    frame = ScreenFrame(
                        jpeg_bytes=jpeg,
                        jpeg_b64=base64.b64encode(jpeg).decode("ascii"),
                        width=mon.width,
                        height=mon.height,
                        thumb=_make_thumb(img),
                        monitor=mon,
                        timestamp=now,
                    )
                    with self._lock:
                        self._monitor = mon
                        self._latest = frame
                    return frame
            except Exception:
                self._synthetic_mode = True

        # Headless/fallback synthetic frame so self-tests and offline CI run cleanly
        mon = self._monitor
        img = Image.new("RGB", (1280, 720), (15, 23, 42))
        jpeg = _encode_jpeg(img)
        frame = ScreenFrame(
            jpeg_bytes=jpeg,
            jpeg_b64=base64.b64encode(jpeg).decode("ascii"),
            width=mon.width,
            height=mon.height,
            thumb=_make_thumb(img),
            monitor=mon,
            timestamp=now,
        )
        with self._lock:
            self._latest = frame
        return frame

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="skydive-capture", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            started = time.monotonic()
            self.capture_once()
            fps = self.active_fps if self._active else self.idle_fps
            interval = 1.0 / max(0.1, fps)
            elapsed = time.monotonic() - started
            sleep_s = max(0.02, interval - elapsed)
            self._stop_event.wait(sleep_s)

    def get_latest(self) -> ScreenFrame:
        with self._lock:
            if self._latest is not None:
                return self._latest
        return self.capture_once()

    def wait_for_screen_change(
        self,
        reference_thumb: np.ndarray | None,
        timeout_s: float = 1.2,
        threshold: float = 1.8,
        poll_s: float = 0.08,
    ) -> ScreenFrame:
        """Wait until the screen changes noticeably from reference_thumb, or until timeout."""
        deadline = time.monotonic() + timeout_s
        latest = self.capture_once()
        while time.monotonic() < deadline:
            if frame_diff_score(reference_thumb, latest.thumb) >= threshold:
                return latest
            time.sleep(poll_s)
            latest = self.capture_once()
        return latest
