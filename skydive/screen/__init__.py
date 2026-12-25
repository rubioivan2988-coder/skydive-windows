"""Screen capture and DPI coordinate mapping package."""

from .capture import (
    MonitorInfo,
    ScreenCapturer,
    ScreenFrame,
    enable_dpi_awareness,
    frame_diff_score,
    norm_to_logical,
    norm_to_physical,
)

__all__ = [
    "MonitorInfo",
    "ScreenCapturer",
    "ScreenFrame",
    "enable_dpi_awareness",
    "frame_diff_score",
    "norm_to_logical",
    "norm_to_physical",
]
